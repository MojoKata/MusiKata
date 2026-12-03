"""A tooltip on every control a click acts on (R6.12, #148 item 5): what a click does, with its
key in words where it has one ("Next (Ctrl+Right)", Cmd on macOS), unless the control's own words
already say it all. Read from the QML source, as the menus' look is (test_app_menus.py): an item's
tooltip is a popup, which a test doesn't reach (tests/tree.py).

Why: full size's four-button view-mode switch had none, and an icon alone doesn't say what a click
does; a control added without one slips in unnoticed unless a test walks them all."""

import glob
import os
import re

import tree
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine

from musikata import shortcuts

# what makes an object a control a click acts on: a TapHandler, a MouseArea or a Ring (the keys'
# press) among its children, with something to do (not a right click alone: its menu; nor a
# TapHandler with nothing to do, which keeps a click from what lies under it)
ACTS = re.compile(
    r"(?:^|[;{])\s*on(Tapped|DoubleTapped|LongPressed|SingleTapped|Clicked|Pressed|DoubleClicked"
    r"|PressAndHold|Activated)\s*:",
    re.M,
)

# the controls with no tooltip of their own, each for its reason (R6.12): `File.qml:name`, the
# name its objectName, else its id, else the component it is the root of, else its type after
# its nearest named parent's
NO_TIP = {
    # a backdrop: the window dimmed behind a dialog or sheet, a click there closing it, or a
    # list's empty space, a click there clearing the selection; not a control
    "backdrop": {
        "AboutDialog.qml:dialog/Rectangle",
        "EqualizerPanel.qml:equalizerScrim",
        "FoldersView.qml:folderRows",
        "SettingsDialog.qml:dialog/Rectangle",
        "ShortcutsSheet.qml:dialog/Rectangle",
    },
    # a row, a tile or a card of a list, its words naming what it holds: a click selects it, a
    # double click or Enter opens or plays it, as in every list (R2.6), and a tooltip over every
    # row would cover the rows under it
    "row": {
        "AlbumRow.qml:row",
        "AlbumTile.qml:tile",
        "ArtistTile.qml:tile",
        "AttentionView.qml:row/Item",  # a group's heading: a click folds it, its chevron says so
        "AttentionView.qml:row/Rectangle",  # and unfolds it; its buttons are under it
        "FileRow.qml:row",
        "FolderCard.qml:card",
        "FolderListRow.qml:row",
        "FolderTile.qml:tile",
        "GenreTile.qml:tile",
        "PlaylistRow.qml:row",
        "SongRow.qml:row",
        "TagField.qml:item",  # a suggestion of a list under a text box
        "TrackRow.qml:row",
        "UpNext.qml:body",
    },
    # a choice drawn with its words beside it or in it: a checkbox, a radio button, a switch, a
    # tab, a segment; a click chooses it. A row's checkbox (Check) selects its row.
    "choice": {
        "AlbumArtDialog.qml:option/Text",
        "AlbumArtDialog.qml:artCard",
        "AlbumArtDialog.qml:artCandidate",
        "AlbumLyricsDialog.qml:albumLyricsCheck",
        "Check.qml:check",
        "CopyRow.qml:keepCopy",
        "EqualizerPanel.qml:kind_",
        "EqualizerPanel.qml:type_",
        "ExportDialog.qml:exportMode-",
        "FindCoversDialog.qml:findCoversCheck",
        "FindLyricsDialog.qml:findLyricsVersion",
        "FixEncodingDialog.qml:fixReading",
        "FixEncodingDialog.qml:whole/Row/Text",
        "LookUpTagsDialog.qml:lookUpRelease",
        "OrganizeDialog.qml:radio",
        "Radio.qml:radio",
        "SettingsDialog.qml:sw",
        "SettingsDialog.qml:group_",
        "SettingsDialog.qml:choice_",
        "SmartRuleDialog.qml:label",
    },
    # a slider or a handle, dragged; its value shown beside it or said by a screen reader
    "slider": {
        "EqualizerPanel.qml:track",
        "EqualizerPanel.qml:handle",
        "EqualizerPanel.qml:vsKnob",
        "MiniPlayer.qml:miniSeek",
        "MiniPlayer.qml:miniDiscLayout/Item",  # Disc's ring
        "NowPlayingBar.qml:seekBar",
        "NowPlayingView.qml:nowSeek",
    },
    # the mini player's own body: its edges resize it and its strip moves it, its right click
    # opens its menu (R15.4)
    "window": {
        "MiniPlayer.qml:miniPlayer",
        "MiniPlayer.qml:miniCard",
    },
    # a button or link whose words say what a click does ("Stop", "Choose file…", "More fields",
    # "and 12 more files"), with no key of its own
    "words": {
        "AlbumArtDialog.qml:stopFinding",
        "AlbumArtDialog.qml:chooseFile",
        "ChangeHistoryPanel.qml:moreFiles",
        "EditTagsPanel.qml:moreFields",
        "EqualizerPanel.qml:button",
        "SettingsDialog.qml:button",
    },
}

# components whose look is an icon alone unless they are given words: each use gives either its
# words or its tooltip
USES = {
    "Btn": ("label", "tip", "later"),
    "MiniPlayer.qml:Button": ("tip",),
}


def name_of(obj):
    """Its objectName's first words (`"head-" + …`: head-), else its id, else the component it
    is the root of."""
    found = re.search(r'objectName:\s*(?:[\w.]+\s*\?\s*"[^"]*"\s*:\s*)?"([^"]*)"', obj.own)
    found = found or re.search(r"(?:^|[;{])\s*id:\s*(\w+)", obj.own, re.M)
    return found.group(1) if found else obj.component


def key(file, obj):
    """`File.qml:name`, the types after its nearest named parent's where it has no name."""
    parts = []
    while obj is not None:
        name = name_of(obj)
        parts.append(name or obj.type)
        if name:
            break
        obj = obj.parent
    return f"{file}:{'/'.join(reversed(parts))}"


def acts(obj):
    """Whether a click or the keys' press acts on it."""
    for child in obj.children:
        right = re.search(r"acceptedButtons:\s*Qt\.RightButton\s*$", child.own, re.M)
        if (
            child.type in ("TapHandler", "MouseArea", "Ring")
            and ACTS.search(child.own)
            and not right
        ):
            return True
    return False


def tipped(obj):
    # Tip: the mini player's ToolTip, placed on the window's screen (MiniPlayer.qml, #148)
    return obj.bound("ToolTip.text") or any(
        c.type in ("ToolTip", "Tip") and not c.component for c in obj.children
    )


def files():
    for path in sorted(glob.glob(os.path.join(tree.QML, "*.qml"))):
        name = os.path.basename(path)
        yield name, tree.objects(tree.qml(name))


def test_reading_the_qml_finds_its_objects_their_parts_and_what_they_bind():
    found = tree.objects(
        "Item {\n"
        "    id: top  // a { in a comment\n"
        '    property string s: "a { in a string"\n'
        '    component Knob: Rectangle { objectName: "knob"; width: 3 }\n'
        "    font { pixelSize: 12 }\n"
        "    Keys.onPressed: (event) => { if (event.key) { top.x = 1 } }\n"
        '    Text { text: "x"; ToolTip.text: "y" }\n'
        "}\n"
    )
    assert [(o.type, o.line, o.component) for o in found] == [
        ("Item", 1, ""), ("Rectangle", 4, "Knob"), ("Text", 7, ""),
    ]  # fmt: skip
    top, knob, text = found
    assert top.children == [knob, text] and knob.parent is top
    assert "id: top" in top.own and "pixelSize" in top.own and "top.x = 1" in top.own
    assert "objectName" not in top.own and "ToolTip" not in top.own
    assert knob.bound("width") and text.bound("ToolTip.text") and not top.bound("ToolTip.text")
    assert name_of(knob) == "knob" and key("F.qml", text) == "F.qml:top/Text"


def test_every_control_a_click_acts_on_has_a_tooltip():
    """Each object a click (or Enter and Space, by its Ring) acts on binds a tooltip, or is named
    in NO_TIP with its reason; and every name there is still such a control without one."""
    missing, kept = [], set()
    exempt = set().union(*NO_TIP.values())
    for file, found in files():
        for obj in found:
            if not acts(obj) or tipped(obj):
                continue
            name = key(file, obj)
            kept.add(name)
            if name not in exempt:
                missing.append(f"{name} (line {obj.line})")
    assert missing == []
    assert exempt - kept == set()  # a control since given its tooltip, or gone


def test_an_icon_alone_has_its_tooltip_given_where_it_is_used():
    """A Btn without a label, and each of the mini player's buttons, is given its tooltip."""
    missing = []
    for file, found in files():
        for obj in found:
            given = USES.get(f"{file}:{obj.type}") or USES.get(obj.type)
            if given is not None and not obj.component and not any(obj.bound(p) for p in given):
                missing.append(f"{file}:{obj.line} {obj.type}")
    assert missing == []


def test_full_sizes_view_mode_switch_says_each_mode():
    """#148 item 5: each of the switch's buttons, an icon alone, says its mode (Large images,
    Small images, Cards, List; Grid and List in Albums)."""
    header = tree.qml("ViewHeader.qml")
    mode = tree.qml_item(header, "modes")
    assert "ToolTip.visible: modeHover.hovered" in mode
    assert "ToolTip.text: modelData.label" in mode


def test_the_tooltips_keys_are_the_sheets_in_the_platforms_words():
    """The key a tooltip names is its row's on the sheet (R6.9), its first or the one its place
    says ("Next song / previous song": Ctrl+Left for Previous), Cmd on macOS."""
    linux, mac = shortcuts.tip_keys(False), shortcuts.tip_keys(True)
    assert linux["play"] == mac["play"] == "Space"
    assert (linux["next"], linux["previous"]) == ("Ctrl+Right", "Ctrl+Left")
    assert (mac["next"], mac["previous"]) == ("Cmd+Right", "Cmd+Left")
    assert (linux["search"], linux["close"], linux["mini"]) == ("/", "Esc", "F6")
    assert (linux["quit"], mac["quit"]) == ("Ctrl+Q", "Cmd+Q")
    assert (linux["newPlaylist"], mac["newPlaylist"]) == ("Ctrl+N", "Cmd+N")
    assert set(linux) == set(mac) == set(shortcuts.TIP_ROWS)
    assert shortcuts.Sheet(mac=True).property("tipKeys") == mac


KEYED = """
import QtQuick
import "%s"
Item {
    Binding { target: Theme; property: "tipKeys"; value: keys }
    property string next: Theme.keyed("Next", "next")
    property string none: Theme.keyed("More", "more")
}
"""


def test_a_tooltip_gives_the_key_after_what_a_click_does(qapp):
    """Theme.keyed: "Next (Ctrl+Right)"; the words alone for a control with no key."""
    engine = QQmlEngine()
    engine.rootContext().setContextProperty("keys", shortcuts.tip_keys(False))
    c = QQmlComponent(engine)
    c.setData((KEYED % QUrl.fromLocalFile(tree.QML).toString()).encode(), QUrl())
    item = c.create()
    assert item is not None, c.errorString()
    assert item.property("next") == "Next (Ctrl+Right)"
    assert item.property("none") == "More"
    item.deleteLater()
    engine.deleteLater()
