"""One menu look (#143, "Folders" item 5): every menu of MusiKata is a RaisedMenu of RaisedItems
and RaisedSeparators, the mini player's look (M02); the ⋮ menu's entries show their keys at their
right end (X07), the sheet's own, in words.

Why: menus drawn by Qt's default style, each its own size and colours, looked like another app's;
a menu written as a plain `Menu` slips back to that look unnoticed."""

import glob
import os
import re

import tree

from musikata import app, shortcuts

QML = os.path.dirname(app.QML)
# the menu components themselves, and what isn't theirs: Now Playing's picker and its menu (the
# full-size analyzer's work), and a text field's suggestion list (a list, not a menu)
OWN = {"RaisedMenu.qml", "RaisedItem.qml", "RaisedSeparator.qml"}
NOT_YET = {"NowPlayingView.qml", "TagField.qml"}


def test_every_menu_is_a_raised_menu():
    plain = re.compile(r"(?<![\w.])(Menu|MenuItem|MenuSeparator)\s*\{")
    found = []
    for path in sorted(glob.glob(os.path.join(QML, "*.qml"))):
        name = os.path.basename(path)
        if name in OWN | NOT_YET:
            continue
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if plain.search(line.split("//")[0]):
                    found.append(f"{name}:{n}: {line.strip()}")
    assert found == []


def test_the_more_menus_entries_show_their_keys():
    """X07: Rescan library F5, Mini-player mode F6, Settings… Ctrl+, Keyboard shortcuts F1, Quit
    MusiKata Ctrl+Q; Cmd on macOS; and a list's menu's Edit tags, Problems and Delete's entries.
    Read from the source: a menu's items aren't touched."""
    assert shortcuts.menu_keys(False) == {
        "rescan": "F5", "mini": "F6", "settings": "Ctrl+,", "shortcuts": "F1", "quit": "Ctrl+Q",
        "edit": "F2", "problems": "Ctrl+I", "remove": "Delete",
    }  # fmt: skip
    assert shortcuts.menu_keys(True)["remove"] == "Fn+Delete"
    assert shortcuts.menu_keys(True)["settings"] == "Cmd+," == "Cmd+" + ","
    assert shortcuts.menu_keys(True)["quit"] == "Cmd+Q"
    header = tree.qml("ViewHeader.qml")
    menu = header[header.index('objectName: "moreMenu"') :]
    keyed = [("rescan", "rescan"), ("miniPlayerItem", "mini"), ("settingsItem", "settings"),
             ("shortcutsItem", "shortcuts"), ("quitItem", "quit")]  # fmt: skip
    for item, key in keyed:
        assert f'note: header.keyOf("{key}")' in tree.qml_item(menu, item), item
    for item in ("changeHistory", "fullStayOnTop", "equalizerItem", "showAppLog", "aboutItem",
                 "checkForUpdates"):  # fmt: skip
        assert "note:" not in tree.qml_item(menu, item), item
    # a list's right-click menu: Edit tags F2, Remove from playlist Delete, Move to trash Delete
    # but in a playlist, where Delete removes
    songs = tree.qml("SongMenu.qml")
    assert "note: Theme.menuKeys.edit" in tree.qml_item(songs, "editTags")
    assert "note: Theme.menuKeys.remove" in tree.qml_item(songs, "removeFromPlaylist")
    assert 'note: menu.inPlaylist ? "" : Theme.menuKeys.remove' in tree.qml_item(songs, "trashRow")
    assert "value: win.shortcuts.menuKeys" in tree.qml("Main.qml")


def test_the_more_menu_is_in_x07s_order():
    header = tree.qml("ViewHeader.qml")
    menu = header[header.index('objectName: "moreMenu"') :]
    order = ["rescan", "changeHistory", "miniPlayerItem", "fullStayOnTop", "fullAllSpaces",
             "equalizerItem", "sleepItem", "settingsItem", "themeItem", "shortcutsItem",
             "showAppLog", "aboutItem", "checkForUpdates", "quitItem"]  # fmt: skip
    found = [menu.index(f'objectName: "{n}"') for n in order]
    assert found == sorted(found)
    # X07 draws a line only before On top and after All spaces, the pin's own section (#146)
    lines = [i for i in range(found[0], found[-1]) if menu.startswith("RaisedSeparator", i)]
    assert len(lines) == 2
    assert found[2] < lines[0] < found[3] and found[4] < lines[1] < found[5]
