"""Brief labels, and tooltips that carry the rest (R6.12, #148 items 1 and 5): an icon alone says
in its tooltip what a click does, with its key in words where it has one ("Next (Ctrl+Right)", Cmd
on macOS); a button's or a menu entry's label is a word or two, three at most, and what more is
worth knowing (what it acts on, its scope, its key) is in its tooltip; a labeled control whose
words say it all has none. Read from the QML source, as the menus' look is (test_app_menus.py): an
item's tooltip is a popup, which a test doesn't reach (tests/tree.py).

Why: full size's four-button view-mode switch had none, and an icon alone doesn't say what a click
does; labels of four and five words ("Move 2 to the trash", "Show in file manager") crowded the
bars and menus; a control or label added otherwise slips in unnoticed unless a test walks them
all."""

import glob
import inspect
import itertools
import os
import re
from types import SimpleNamespace

import tree
from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine

from musikata import (
    attention,
    bridges,
    bulktools,
    coversonline,
    duplicates,
    edittags,
    equalizer,
    folders,
    history,
    lyricsonline,
    miniplayer,
    models,
    nowplayingview,
    organize,
    playlists,
    preferences,
    preview,
    problems,
    shortcuts,
    sleeptimer,
)
from musikata_core import art
from musikata_core.headings import Heading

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
    # a backdrop, exempt: the window dimmed behind a dialog or sheet, a click there closing it; the
    # views around the Up next popup, a click there closing it (#161); or a list's empty space, a
    # click there clearing the selection; not a control
    "backdrop": {
        "AlbumsView.qml:albumRows",
        "AlbumsView.qml:albums",
        "ArtistsView.qml:artists",
        "Main.qml:upNextPlace",
        "PointerStop.qml:stop",  # every dialog's scrim, Now Playing, Up next (#163)
        "FoldersView.qml:folderRows",
        "GenresView.qml:genreTiles",
    },
    # a row, a tile or a card of a list, exempt, its words naming what it holds: a click selects
    # it, a double click or Enter opens or plays it, as in every list (R2.6), and a tooltip over
    # every row would cover the rows under it
    "row": {
        "AlbumRow.qml:row",
        "AlbumTile.qml:tile",
        "ArtistTile.qml:tile",
        "AttentionView.qml:attentionSong",  # a song under a problem's heading (L09)
        "AttentionView.qml:syncRow",  # a problem of Sync's (L40)
        "SyncPanel.qml:syncChoice",  # a choice of its panel, a radio or a checkbox row (L42)
        "GenreTile.qml:tile",
        "PlaylistRow.qml:row",
        "TagField.qml:item",  # a suggestion of a list under a text box
        "UpNext.qml:body",
    },
    # a choice drawn with its words beside it or in it, exempt: a checkbox, a radio button, a
    # switch, a tab, a segment; a click chooses it. A row's checkbox (Check) selects its row.
    "choice": {
        "AlbumArtDialog.qml:option/Text",
        "AlbumArtDialog.qml:artCard",
        "AlbumArtDialog.qml:artCandidate",
        "AlbumLyricsDialog.qml:albumLyricsCheck",
        "Check.qml:check",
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
        "SettingsDialog.qml:group_",
        "SmartRuleDialog.qml:label",
    },
    # a slider or a handle, exempt, dragged; its value shown beside it or said by a screen reader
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
    # a labeled button or link whose word or two say all a click does ("Stop", "Choose file…",
    # "More fields", "12 more files"), with no key of its own
    "words": {
        "AlbumArtDialog.qml:stopFinding",
        "AlbumArtDialog.qml:chooseFile",
        "ChangeHistoryPanel.qml:moreFiles",
        "EditTagsPanel.qml:moreFields",
        "EqualizerPanel.qml:button",
    },
}

# components whose look is an icon alone unless they are given words: each use gives either its
# words or its tooltip
USES = {
    "Btn": ("label", "tip", "later"),
    "MiniPlayer.qml:Button": ("tip",),
    "SelectionBar.qml:BarAction": ("tip",),  # the compact bar's actions, each an icon alone
    "UpNext.qml:IconButton": ("tip",),  # Now Playing's queue's Save as playlist and Clear (#161)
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


def test_the_problems_panels_icon_buttons_say_what_a_click_does():
    """R2.8.1, the owner's decisions (Dec 4), #155 item 5: every button of the Problems panel is an
    icon alone, its tooltip what it does without its name, the problem's numbers in it ("Choose
    the spelling you want for all 415 songs"), its name what a screen reader says; Show in folder,
    Move to trash, Ignore (what it covers) and Copy ("Copy the error") too; each icon in the
    app's set."""
    from musikata import problems
    from musikata_core import attention as core_attention
    from musikata_core.attention import Entry
    from musikata_core.duplicates import Copy
    from musikata_core.problems import Hit, Survey

    panel = tree.qml("ProblemsPanel.qml")
    action = tree.qml_item(panel, "problemAction-")
    assert 'label: ""' in action and "icon: modelData.icon" in action
    assert "tip: modelData.tip" in action and "Accessible.name: modelData.label" in action
    ignore = tree.qml_item(panel, "problemIgnore")
    assert "icon: box.card.ignoreIcon" in ignore and "tip: box.card.ignoreTip" in ignore
    assert 'Accessible.name: qsTr("Ignore")' in ignore
    assert "visible: box.card.ignorable === true" in ignore  # a suggestion has none (L35)
    copy = tree.qml_item(panel, "copyError")
    assert 'name: "copy"' in copy and 'ToolTip.text: qsTr("Copy the error")' in copy
    fixes = [problems.fix(name, n) for name in problems.FIXES for n in (1, 3)]
    icons = {a["name"]: a["icon"] for a in fixes}
    assert icons == {"infer": "wand", "art": "image", "lookup": "globe", "merge": "merge",
                     "review": "wrench", "fix": "hammer", "edit": "tag",
                     "online": "findCovers", "identify": "fingerprint",
                     "retry": "refresh", "rename": "wand"}  # fmt: skip
    for a in fixes:  # what it does, never its name (Rename's own words are the owner's, #155)
        if a["name"] == "rename":
            continue
        assert a["label"] not in a["tip"] and a["label"].rstrip("…") not in a["tip"].split()[0]
        assert len(a["tip"].split()) >= 3
    # the owner's table (#155): several, then one
    assert problems.fix_tip("merge", 415) == "Choose the spelling you want for all 415 songs"
    assert problems.fix_tip("review", 3) == "Choose which of the 3 copies to keep"  # always several
    said = {name: (problems.fix_tip(name, n), problems.fix_tip(name)) for name, n in (
        ("infer", 9), ("fix", 4), ("identify", 3), ("lookup", 2),
        ("art", 2), ("online", 6), ("edit", 12), ("retry", 50))}  # fmt: skip
    assert said == {
        "infer": ("Choose the tags to take from the path for 9 songs",
                  "Choose the tags to take from the file's path"),
        "fix": ("Choose the encoding of the tag's text for 4 songs",
                "Choose the encoding of the tag's text"),
        "identify": ("Choose the tags found by sound for 3 files",
                     "Choose the tags found by the file's sound"),
        "lookup": ("Choose the album's tags from those found online",) * 2,
        "art": ("Choose the album's cover",) * 2,
        "online": ("Choose covers found online for 6 albums",
                   "Choose the album's cover from those found online"),
        "edit": ("Edit the tags of 12 songs", "Edit the song's tags"),
        "retry": ("Read 50 files again", "Read the file again"),
    }  # fmt: skip
    assert problems.fix_tip("rename", 12) == (
        "Rename 12 files to the correct extension for their format")  # fmt: skip
    assert problems.fix_tip("rename", 1, "Signal Fires.m4a") == "Rename to Signal Fires.m4a"
    assert problems.fix_tip("rename") == "Rename the file to the correct extension for its format"
    s = Survey((Entry(core_attention.UNREADABLE, "a.mp3", song=1, error="e"),
                Entry(core_attention.COPIES, "a.mp3", copies=(Copy(1, "a.mp3"), Copy(2, "b.mp3")))),
               {1: (Hit(0), Hit(1))})  # fmt: skip
    broken, copies = problems.cards_of(s, 1)
    assert [(a["icon"], a["tip"]) for a in broken["actions"]] == [
        ("refresh", "Read the file again"), ("folder", "Show the file in its folder"),
        ("trash", "Move the file to the trash")]  # fmt: skip
    assert broken["ignoreIcon"] == "earOff"
    assert broken["ignoreTip"] == "Ignore this problem until the file changes"
    assert [(a["icon"], a["label"]) for a in copies["actions"]] == [("wrench", "Review…")]
    js = tree.qml("Icons.js")
    for name in [*icons.values(), "refresh", "folder", "trash", "earOff", "copy", "findCovers"]:
        assert re.search(rf"\n    {name}:", js), name


def test_every_cards_row_of_buttons_sits_at_its_right_edge_ignore_last():
    """The owner's decision (Dec 4): in every problem card, the Problems panel's and Needs
    attention's headings (L09), the row of icon buttons is aligned to the card's right edge,
    Ignore rightmost (attention.heading_row puts it after the fixes)."""
    from musikata import attention as attention_app
    from musikata_core.attention import Entry
    from musikata_core.headings import Heading

    panel = tree.qml("ProblemsPanel.qml")
    row = tree.qml_item(panel, "problemActions")
    assert "anchors.right: parent.right" in row
    assert panel.index('objectName: "problemAction-"') < panel.index('objectName: "problemIgnore"')
    view = tree.qml("AttentionView.qml")
    assert "anchors.right: parent.right" in tree.qml_item(view, "headingActions")
    e = Entry("unreadable", "a.mp3", song=1, error="e")
    assert attention_app.heading_row(Heading(e, (1,)))["actions"][-1]["name"] == "ignore"


def test_full_sizes_view_mode_switch_says_each_mode():
    """#148 item 5: each of the switch's buttons, an icon alone, says its mode (Large images,
    Small images, Cards, List; Grid and List in Albums)."""
    header = tree.qml("ViewHeader.qml")
    mode = tree.qml_item(header, "modes")
    assert "ToolTip.visible: modeHover.hovered" in mode
    assert "ToolTip.text: modelData.label" in mode


# ---------- labels: a word or two, three at most (R6.12, #148 item 1) ----------

MOST_WORDS = 3
# what draws a button's or a menu entry's label, by the binding that holds it; a choice drawn with
# its words (Chip, Radio, Check, ArtOption, a switch) is exempt, as R6.12 says, and so is a link
# or a text a click acts on only when it isn't one of these (a crumb, a row's name)
LABELED = {
    "Btn": "label",
    "Button": "label",  # a file's own button (EqualizerPanel's, SettingsDialog's)
    "BarAction": "label",  # the selection bar's
    "TopButton": "label",
    "RaisedItem": "text",
    "RaisedMenu": "title",  # a submenu, drawn as a row of its menu
    "MenuItem": "text",
}
# labels kept longer than MOST_WORDS, each with why: none since #148's sweep
LONG: dict[str, str] = {}


def words(label):
    """Its words: what a space parts that holds a letter or a digit ("Check for updates…" is
    three, "Normal · 3 s" three, "Save 1,234 files" three)."""
    return [w for w in label.split() if re.search(r"[^\W_]", w)]


def binding(own, name):
    """The text of each binding of `name` in an object's own text: to the next ; outside a
    string, or to the line's end, with the lines after it a ? or a : goes on with."""
    out = []
    for m in re.finditer(rf"(?:^|[;{{])\s*{re.escape(name)}\s*:", own, re.M):
        i, quote, text = m.end(), "", []
        while i < len(own):
            c = own[i]
            if quote:
                quote = "" if c == quote else quote
            elif c in "\"'":
                quote = c
            elif c == ";" or (c == "\n" and not re.match(r"\s*[?:]", own[i + 1 :])):
                break  # its end: a ; or a line that doesn't go on
            text.append(c)
            i += 1
        out.append("".join(text))
    return out


def qml_labels():
    """(`File.qml:line`, label) of each label written in the QML of a button or a menu entry."""
    for file, found in files():
        for obj in found:
            name = LABELED.get(obj.type)
            if name is None or obj.component:
                continue
            for text in binding(obj.own, name):
                for label in re.findall(r'qsTr\("([^"]*)"\)', text):
                    yield f"{file}:{obj.line}", label


def python_labels():
    """(where, label) of each label made in Python for a button or a menu entry: those its
    modules write as a button's `label` or a question's answers, an entry's actions, and what
    each label's function makes of the largest count it says."""
    source = {m.__name__: inspect.getsource(m) for m in (
        attention, bridges, bulktools, duplicates, edittags, equalizer, folders, history,
        miniplayer, models, playlists, preferences, problems, sleeptimer)}  # fmt: skip
    for module, text in source.items():
        for key, label in re.findall(r'"(label|yes|keep|remove|first)":\s*"([^"]*)"', text):
            yield f"{module} {key}", label
    for module in ("musikata.attention", "musikata.problems"):
        for label in re.findall(r'_action\((?:\w+|"\w+"), "([^"]*)"', source[module]):
            yield f"{module} _action", label
    for pairs in re.findall(r"actions=_options\(\[(.*?)\]\)", source["musikata.preferences"]):
        for label in re.findall(r'\("\w+", "([^"]*)"\)', pairs):
            yield "musikata.preferences actions", label
    many = 1_234_567
    made = {
        "edittags.save_label": edittags.save_label(many),
        "preview.save_text": preview.save_text(many),
        "coversonline.save_label": coversonline.save_label(many),
        "lyricsonline.save_label": lyricsonline.save_label(many),
        "art.save_label": art.save_label(SimpleNamespace(jobs=range(many))),
        "duplicates.MOVE": duplicates.MOVE,
        "history.SKIP": history.SKIP,
        "bulktools.ENCODING_LABEL": bulktools.ENCODING_LABEL,
        "bulktools.LOOKUP_LABEL": bulktools.LOOKUP_LABEL,
        "bulktools.IDENTIFY_LABEL": bulktools.IDENTIFY_LABEL,
    }
    yield from made.items()
    for adding, way in itertools.product((False, True), (organize.COPY, organize.MOVE)):
        yield "organize.action_label", organize.action_label(many, adding, way)
    for flags in itertools.product((False, True), repeat=2):
        yield from (("equalizer.actions", a["label"]) for a in equalizer.actions(*flags))
    yield from (("bulktools.TOOLS", label) for _, label, _ in bulktools.TOOLS)
    yield from (("sleeptimer.CHOICES", label) for _, label in sleeptimer.CHOICES)
    yield from (("miniplayer.LAYOUTS", lay.title) for lay in miniplayer.LAYOUTS)
    yield from (("nowplayingview.MODES", name) for name, _ in nowplayingview.MODES.values())
    yield from (("preferences.THEMES", label) for _, label in preferences.THEMES)


def test_no_button_or_menu_label_runs_past_three_words():
    """R6.12: a button's or a menu entry's label says a word or two, three at most, written in
    the QML or made in Python; what more there is to know is its tooltip's."""
    found = [*qml_labels(), *python_labels()]
    assert len(found) > 200  # the reading finds them
    long = [f"{at}: {label}" for at, label in found if len(words(label)) > MOST_WORDS]
    assert [x for x in long if x.split(": ", 1)[1] not in LONG] == []
    assert set(LONG) <= {label for _, label in found}  # a label kept long that's gone


def test_reading_a_binding_stops_at_its_end():
    own = (
        'label: qsTr("Use built-in"); tip: qsTr("Save the built-in genre list")\n'
        'text: busy ? qsTr("Cancel")\n     : qsTr("Close")\nheight: 3\n'
        'title: "a; b"\n'
    )
    assert binding(own, "label") == [' qsTr("Use built-in")']
    assert binding(own, "text") == [' busy ? qsTr("Cancel")\n     : qsTr("Close")']
    assert binding(own, "title") == [' "a; b"']
    assert words("Check for updates…") == ["Check", "for", "updates…"]
    assert len(words("Normal · 3 s")) == 3 and len(words("Save 1,234 files")) == 3


# the labels #148's sweep cut, each with where its tooltip is given and what it says
CUT = {
    ("SongMenu.qml", "newFromSelection"): ("New playlist", "Make a playlist of the songs selected"),
    ("SongMenu.qml", "showInFileManager"): ("Show in folder", "Show it in the file manager"),
    ("FoldersView.qml", "revealFolder"): ("Show in folder", "the first song selected"),
    ("AlbumPage.qml", "saveCoverToFolder"): ("Save cover", "beside the album's songs"),
    ("SettingsDialog.qml", "genresBuiltIn"): ("Use built-in", "the built-in genre list"),
}


def test_a_cut_labels_detail_is_in_its_tooltip():
    """R6.12: a label cut to a word or two keeps what it said in its tooltip: the menus' and the
    buttons' written in the QML, and those made in Python (Move to trash, Undo the rest)."""
    for (file, name), (label, tip) in CUT.items():
        item = tree.qml_item(tree.qml(file), name)
        assert f'qsTr("{label}")' in item, (file, name)
        assert re.search(rf'tip: qsTr\("[^"]*{re.escape(tip)}', item), (file, name)
    raised = tree.qml("RaisedItem.qml")
    assert "ToolTip.text: item.later || item.tip" in raised  # why it waits, else its tooltip
    assert "tip: panel.question.skipTip" in tree.qml("ChangeHistoryPanel.qml")
    assert duplicates.move_tip(3) == "Move the 3 copies checked to the trash"
    assert duplicates.move_tip(3, 1) == "Clean up the 3 copies checked"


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
    assert (linux["playSelection"], mac["playSelection"]) == ("Enter", "Return")
    assert (linux["edit"], mac["edit"], linux["remove"], mac["remove"]) == (
        "F2", "F2", "Delete", "Fn+Delete")  # fmt: skip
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


# ---------- the compact selection bar (R2.9.6, R6.12) ----------


def test_the_selection_bars_actions_are_icons_alone_each_with_its_tooltip():
    """Each action of every selection bar is drawn as its icon alone, its name said to a screen
    reader, its tooltip what it does, then its key, never its name (R6.12, #155 item 5): "Edit
    the tags of the songs selected (F2)", Play's "Play the songs selected, from the first
    (Enter)"."""
    bar = tree.qml("SelectionBar.qml")
    action = bar[bar.index("component BarAction") : bar.index("function tipOf")]
    assert "Text {" not in action and "Icon {" in action and "Accessible.name: label" in action
    assert "ToolTip.visible: actionHover.hovered\n" in action
    assert "tip: bar.tipOf(modelData.label, modelData.key, modelData.tip)" in bar
    assert "tip: bar.tipOf(bar.playLabel, bar.playKey, bar.playTip)" in bar
    tip_of = bar[bar.index("function tipOf") :]
    assert 'return Theme.keyed(what || label, key || "")' in tip_of[: tip_of.index("}")]
    every = [*models.SONG_LATER, *folders.LATER, folders.ART, *playlists.ACTIONS]
    for a in every:
        assert a["icon"] and a["label"] and a["tip"] and "selected" not in a["label"]
        assert not a["tip"].startswith(a["label"])  # what it does, not its name
    edit = next(a for a in every if a["action"] == "edit")
    assert (edit["label"], edit["tip"], edit["key"]) == (
        "Edit tags", "Edit the tags of the songs selected", "edit")  # fmt: skip
    infer = next(a for a in every if a["action"] == "infer")
    assert (infer["label"], infer["tip"]) == (
        "Infer…", "Choose the tags to take from the paths of the songs selected")  # fmt: skip
    assert {a["key"] for a in every if a["key"]} <= set(shortcuts.TIP_ROWS)
    # every view's Play says what it plays
    plays = {f: re.findall(r'playTip: qsTr\("([^"]*)"\)', tree.qml(f)) for f in (
        "FoldersView.qml", "AttentionView.qml", "SongsView.qml", "PlaylistPage.qml")}  # fmt: skip
    assert plays == {
        "FoldersView.qml": ["Play the songs selected, from the first"],
        "AttentionView.qml": ["Play the songs selected, from the first"],
        "SongsView.qml": ["Play the songs selected after the song playing"],
        "PlaylistPage.qml": ["Play the songs selected after the song playing"],
    }


def test_play_next_has_its_own_icon_in_the_compact_bar():
    """#152: Play next is a short list with a small ▶ on its top line, Play the plain ▶; every
    bar whose first action is Play next gives it that icon, and its tooltip still names it."""
    bar = tree.qml("SelectionBar.qml")
    assert 'property string playIcon: "play"' in bar and "icon: bar.playIcon" in bar
    for file in ("SongsView.qml", "PlaylistPage.qml"):
        text = tree.qml(file)
        assert text.count('playLabel: qsTr("Play next")') == 1, file
        assert text.count('playIcon: "playNext"') == 1, file
    with open(os.path.join(tree.QML, "Icons.js"), encoding="utf-8") as f:
        icons = f.read()
    stroke, fill = icons.index("const STROKE"), icons.index("const FILL")
    assert stroke < icons.index("    playNext:", stroke) < fill  # its list's lines
    assert icons.index("    playNext:", fill) > fill  # and its ▶, filled
    assert "    queue:" in icons[stroke:fill] and "    fire:" in icons[stroke:fill]


# ---------- what a label says (R6.12.1) ----------

# the labels that end in "…" for the next step's choices or typing, and those that don't for a
# yes or no, or none: `File.qml:objectName` and the label it has
SAID = {
    "AlbumPage.qml:albumArt": "Album art…",
    "AlbumPage.qml:inferAlbum": "Infer…",
    "AlbumPage.qml:lookUpAlbum": "Look up…",
    "AlbumPage.qml:organizeAlbum": "Organize…",
    "AlbumPage.qml:findAlbumLyrics": "Find lyrics…",
    "AlbumPage.qml:trashAlbum": "Move to trash",  # asks yes or no
    "FoldersView.qml:inferFolder": "Infer…",
    "FoldersView.qml:folderArt": "Album art…",
    "FoldersView.qml:organizeFolder": "Organize…",
    "SongMenu.qml:inferRow": "Infer…",
    "SongMenu.qml:organizeRow": "Organize…",
    "SongMenu.qml:albumArtRow": "Album art…",
    "SongMenu.qml:ignoreFolderRow": "Exclude",
    "SongMenu.qml:newFromSelection": "New playlist",  # made, its name selected in the sidebar
    "ViewHeader.qml:organizeView": "Organize…",
    "ViewHeader.qml:ignoreFolder": "Exclude this folder",
    "Sidebar.qml:deletePlaylist": "Delete",  # asks yes or no
    "AddToPlaylistMenu.qml:addToNew": "New playlist",
    "PlaylistPage.qml:editRule": "Edit rule…",
    "UpNext.qml:saveQueue": "Save as playlist",  # made, its name selected
}


def test_a_label_ends_in_an_ellipsis_only_when_more_questions_follow():
    """R6.12.1: "…" when the next step asks for choices or typing (a dialog with options, a
    preview to tick, a name to type), none for a yes or no or a change made at once; written in
    the QML and made in Python alike."""
    for at, label in SAID.items():
        file, name = at.split(":")
        item = tree.qml_item(tree.qml(file), name)
        assert re.search(rf'(?:text|label|name): qsTr\("{re.escape(label)}"\)', item), at
    tools = {name: label for name, label, _ in bulktools.TOOLS}
    assert tools == {"number": "Number tracks…", "replace": "Replace in field…",
                     "tidy": "Tidy case…", "copy": "Copy from…", "infer": "Infer…"}  # fmt: skip
    assert (bulktools.LOOKUP_LABEL, bulktools.IDENTIFY_LABEL) == ("Look up…", "Identify…")
    assert bulktools.NAME["tidy"] == "Tidy case"  # its dialog's title, and the history's
    rows = [attention.heading_row(Heading(attention.Entry(kind, "a/b"), (1,))) for kind in (
        "path-differs", "cover-none", "says-nothing", "album-differs")]  # fmt: skip
    said = {a["label"] for r in rows for a in r["actions"]}
    assert {"Infer…", "Album art…", "Identify…", "Look up…", "Find covers…"} <= said
    bar = attention.bar_actions([attention.SongFacts(frozenset(
        {"cover-none", "says-nothing", "wrong-encoding"}), 1)])  # fmt: skip
    assert [a["label"] for a in bar] == ["Infer…", "Edit tags", "Album art…", "Find covers…",
                                         "Identify…", "Fix encoding…"]  # fmt: skip


# what a right-click menu may name: where something goes, never what it was opened on
WHERE = {"Add to playlist", "New playlist", "Remove from playlist", "Move to trash",
         "Show in folder", "Add to queue"}  # fmt: skip
TOOLS = {"Album art…", "Select its songs"}  # a tool's name, and what a genre's entry selects
SUBJECTS = re.compile(r"\b(songs?|folders?|playlists?|albums?|genres?|files?|artists?)\b", re.I)


def test_a_right_click_menu_doesnt_name_the_item_it_was_opened_on():
    """R6.12.1: Delete, not Delete playlist…; Exclude, not Ignore this folder; Select its songs
    names what it selects. The header's ⋮ gathers the window's actions and keeps the subject."""
    menus = {
        "SongMenu.qml": tree.qml("SongMenu.qml"),
        "AddToPlaylistMenu.qml": tree.qml("AddToPlaylistMenu.qml"),
        "GenreMenu.qml": tree.qml("GenreMenu.qml"),
        "Sidebar.qml": tree.qml_item(tree.qml("Sidebar.qml"), "renamePlaylist"),
    }
    named = []
    for file, text in menus.items():
        for label in re.findall(r'text: qsTr\("([^"]*)"\)', text):
            if label not in WHERE | TOOLS and SUBJECTS.search(label):
                named.append(f"{file}: {label}")
    assert named == []


def test_needs_attentions_retry_show_in_folder_and_ignore_are_icons_with_tooltips():
    """R2.8, the owner's decisions (Dec 4): every button of a heading is an icon alone, its
    tooltip what it does (#155: never its name), its name what a screen reader says; Retry a
    circular arrow, Show in folder a folder, Ignore an ear with a slash, Restore the undo
    arrow."""
    from musikata_core.attention import Entry

    broken = attention.heading_row(Heading(Entry("unreadable", "a.mp3"), (1,)))
    assert [(a["name"], a["icon"]) for a in broken["actions"]] == [
        ("retry", "refresh"),
        ("ignore", "earOff"),
    ]
    for action in [*broken["actions"], attention.RESTORE]:
        assert action["icon"] and action["tip"] and action["label"]
        assert action["name"] == "ignore" or action["label"] not in action["tip"]  # Ignore's: kept
    view = tree.qml("AttentionView.qml")
    at = view.index('objectName: "headingAction-"')
    button = view[at : view.index("onClicked", at)]
    assert 'label: ""' in button and "icon: modelData.icon" in button
    assert "tip: modelData.tip" in button and "Accessible.name: modelData.label" in button
    with open(os.path.join(tree.QML, "Icons.js"), encoding="utf-8") as f:
        icons = f.read()
    assert "    earOff:" in icons and "    undo:" in icons
