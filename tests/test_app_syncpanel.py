"""A sync problem's panel (R20.23, L40-attention-sync, L42-sync-panels): what each kind of listing
offers to choose from, as plain functions; a choice made in it, over a paired library's real files
and log; and the panel in the window.

Why: a panel that writes another value than the row says, or settles a problem it didn't write,
loses a change on every computer at once."""

import os
import types

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from test_app_problems import index, settled, shell  # noqa: F401  # fixtures
from test_app_syncrows import DESKTOP, LAPTOP, MANY, MEDIA, WHO, click, find, listing, missing
from test_sync_saves import MP3, SONG, lib, made, save_tags  # noqa: F401  # fixtures
from waits import WAIT

from musikata import layout, syncpanel, tour
from musikata.attention import AttentionModel
from musikata.syncpanel import (
    Choice,
    choices_of,
    described,
    heading_of,
    later_of,
    list_lines,
    note_of,
    opened_with,
    some,
    value_text,
)
from musikata_core import scanner, tags
from musikata_core.sync import listings
from musikata_core.sync import log as logs

LD = "LD/TT/01.flac"


def said(x, **more):
    """Each choice: its text, its line, its pills' names, and the pin (P) and the check (C)."""
    found = choices_of(x, WHO, {}, **more)
    checked = opened_with(x, found)
    return [(c.text, c.line, [n for n, _ in c.pills],
             "P" * c.pin + "C" * (i in checked)) for i, c in enumerate(found)]  # fmt: skip


# ---------- what each kind offers ----------


def test_a_conflicts_values_are_a_row_each_the_pin_first_then_the_one_held_then_the_latest():
    x = listing("year", (2021, [DESKTOP]), (2020, [MEDIA]), (2022, [LAPTOP]), (2019, []))
    assert said(x) == [("2022", "", ["Laptop"], "P"), ("2021", "", ["Desktop"], "C"),
                       ("2020", "", ["Media-PC"], "")]  # fmt: skip  # 2019 was before them: no row
    both = listing("year", (1, [DESKTOP, LAPTOP]), (2, [MEDIA]))
    assert said(both)[0] == ("1", "", ["Desktop", "Laptop"], "PC")


def test_an_ahead_listings_replaced_value_can_be_chosen():
    x = listing("year", (2030, [DESKTOP]), (2019, []), ahead=True)
    assert said(x) == [("2030", "", ["Desktop"], "C"), ("2019", "What it was before", [], "")]


def test_one_value_on_several_songs_is_one_row_naming_them():
    songs = tuple((f"LD/{i:02}.flac", "h") for i in range(12))
    x = listing("year", (2018, [LAPTOP]), (2019, [DESKTOP]), songs=songs)
    assert [c[1] for c in said(x)] == ["12 songs: 00, 01, 02 and 9 more"] * 2
    assert some(["A"]) == "A" and some(["A", "B"]) == "A and B"


@pytest.mark.parametrize(
    "x, rows",
    [
        (listing("rating", (3, [DESKTOP]), (None, [LAPTOP])),
         [("No stars", "", ["Laptop"], "P"), ("3 stars", "", ["Desktop"], "C")]),
        (listing("place", ("A/x.flac", [DESKTOP]), ("y.flac", [LAPTOP])),
         [("The music folder", "y.flac", ["Laptop"], "P"), ("A/", "x.flac", ["Desktop"], "C")]),
        (listing("files", ({"path": "A/x.flac"}, [DESKTOP]), ({"path": "A/x 2.flac"}, [LAPTOP])),
         [("x 2.flac", "", ["Laptop"], "PC"), ("x.flac", "", ["Desktop"], "C")]),
        (listing("trash", ("replace", [LAPTOP]), ("trash", [DESKTOP])),
         [("01.flac", "", ["Laptop"], "PC"), ("Moved to trash", "", ["Desktop"], "")]),
        (missing(1), [("Move to trash on every computer", "", [], ""),
                      ("Send back to Desktop", "", [], "")]),
        (listing("deletes", ("trash", [LAPTOP]), songs=MANY, key=LAPTOP),
         [("Move to trash", "Here too, as on Laptop", [], ""),
          ("Keep them", "Sends them back to every computer", [], "")]),
        (listing("alone", ("alone", [LAPTOP])),
         [("Send to every computer", "", [], ""), ("Move to trash", "Here only", [], "")]),
        (listing("apply", ({"reason": "in use"}, [])),
         [("Retry", "Tried again after each scan and at each start too", [], "")]),
    ],
)  # fmt: skip
def test_each_kind_offers_its_own_choices_and_checks_only_what_is_held(x, rows):
    assert said(x) == rows


def test_rename_everywhere_says_the_name_it_takes():
    x = listing("name", ("character", [LAPTOP]), key=LAPTOP)
    assert said(x, renamed={LD: "LD/Signal_ Fires.flac"})[0][1] == (
        "As “Signal_ Fires.flac”, on every computer"
    )
    assert said(x, renamed={"a": "b", "c": "d"})[0][1] == said(x)[0][1] == "On every computer"
    assert heading_of(x, WHO) == "Can't be named on Laptop: it holds a character not allowed there"
    assert heading_of(listing("name", ("new", [LAPTOP])), WHO) == "Can't be named on Laptop"


def test_couldnt_apply_says_why():
    for value, why in (({"reason": "read-only"}, ": the file is read-only here"),
                       ({"reason": "failed", "detail": "disk full"}, ": disk full"),
                       ({"reason": "failed"}, ""), ("odd", "")):  # fmt: skip
        assert heading_of(listing("apply", (value, [])), WHO) == (
            f"A change couldn't be applied{why}"
        )


def test_a_playlists_lists_are_told_apart_by_what_each_adds_or_leaves_out():
    a, b, c = (["A.flac", "h"], ["B.flac", "h"], ["C.flac", "h"])
    rows = listing("list", ([a, b, c], [DESKTOP]), ([a], [LAPTOP]), songs=(), key="P.m3u8").rows
    assert list_lines(rows, {"B.flac": "Bore"}) == ["Adds Bore and C", "Leaves out Bore and C"]
    rows = listing("list", ([a, b], [DESKTOP]), ([b, a], [LAPTOP]), (7, [MEDIA]), songs=()).rows
    assert list_lines(rows[:2], {}) == ["In another order"] * 2
    assert list_lines(rows, {})[2] == "Leaves out A and B"
    assert [c[0] for c in said(listing("list", ([a], [LAPTOP]), ([a, b], [DESKTOP]), songs=(),
                                       key="P.m3u8"))] == ["1 song", "2 songs"]  # fmt: skip


@pytest.mark.parametrize(
    "field, value, text",
    [
        ("genres", ["Ambient", "Drone"], "Ambient, Drone"), ("genres", [], "None"),
        ("compilation", True, "Yes"), ("setting", False, "Off"), ("setting", None, "Default"),
        ("setting", 30, "30"), ("lyrics", "One line\nand another", "One line"),
        ("excluded", True, "Skipped"), ("excluded", False, "Not skipped"),
        ("dismissed", True, "Ignored"), ("dismissed", False, "Not ignored"),
        ("colour", "teal", "Teal"), ("colour", None, "None"), ("mbids", {"a": "b"}, "1 value"),
        ("outside", ["s", "n"], "The file as it was left"), ("rule", None, "No rule"),
        ("rule", {"rating": 4}, "Rated 4 stars and up"),
    ],
)  # fmt: skip
def test_a_value_is_said_in_words(field, value, text):
    assert value_text(field, value).startswith(text)


def test_apply_waits_for_a_choice_and_files_for_one_kept():
    files, year = listing("files", ({"path": "a"}, [DESKTOP])), listing("year", (1, [DESKTOP]))
    assert later_of(year, ()) == "Choose one first" and later_of(year, {0}) == ""
    assert later_of(files, ()) == "Keep at least one file"
    assert "trash on every computer" in note_of(files) and note_of(year) == ""
    assert "compared" in note_of(listing("alone", ("alone", [LAPTOP])))


@pytest.mark.parametrize(
    "x, at, words",
    [
        (listing("year", (2018, [LAPTOP]), (2019, [DESKTOP])), 0, "Kept 2018 for Year of T"),
        (listing("rating", (5, [LAPTOP]), (1, [DESKTOP])), 0, "Kept 5 stars for Rating of T"),
        (listing("cover", ("ab", [LAPTOP]), (None, [DESKTOP])), 0, "Kept a cover for T"),
        (listing("cover", (None, [LAPTOP]), ("ab", [DESKTOP])), 0, "Kept no cover for T"),
        (listing("place", ("A/x", [LAPTOP]), ("B/x", [DESKTOP])), 0, "Kept T in A/"),
        (listing("files", ({"path": "a"}, [LAPTOP]), ({"path": "b"}, [DESKTOP])), 0,
         "Kept 2 files for T"),
        (listing("trash", ("tags", [LAPTOP]), ("trash", [DESKTOP])), 0, "Kept T"),
        (listing("trash", ("tags", [LAPTOP]), ("trash", [DESKTOP])), 1,
         "Moved T to the trash on every computer"),
        (missing(1), 0, "Moved T to the trash on every computer"),
        (missing(1), 1, "Sent T back to Desktop"),
        (listing("deletes", ("trash", [LAPTOP]), songs=MANY, key=LAPTOP), 0,
         "Moved 1,204 songs Laptop removed to the trash"),
        (listing("deletes", ("trash", [LAPTOP]), songs=MANY, key=LAPTOP), 1,
         "Kept 1,204 songs Laptop removed"),
        (listing("alone", ("alone", [LAPTOP])), 0, "Sent T to every computer"),
        (listing("alone", ("alone", [LAPTOP])), 1, "Moved T to the trash"),
        (listing("name", ("long", [LAPTOP]), key=LAPTOP), 0, "Renamed T for Laptop"),
    ],
)  # fmt: skip
def test_a_choice_is_told_in_change_history(x, at, words):
    assert described(x, choices_of(x, WHO)[at], 2, "T", WHO) == words


def test_a_choice_of_a_computer_not_known_is_told_all_the_same():
    x = missing(1)
    assert described(x, Choice(listings.SEND, "text", ""), 1, "", {}) == (
        "Sent 1 song back to another computer"
    )
    assert choices_of(x, {})[1].text == "Send back to that computer"


# ---------- a choice made, on real files ----------


class Other:
    """Another panel docked there."""

    def __init__(self):
        from PySide6.QtCore import QObject, Signal

        class Q(QObject):
            changed = Signal()

        self._q, self.open = Q(), False
        self.changed = self._q.changed

    def property(self, name):
        assert name == "opened"
        return self.open

    def hide(self):
        self.open = False

    def show(self):
        self.open = True
        self.changed.emit()


@pytest.fixture
def desk(lib, qapp, tmp_path):  # noqa: F811
    """The panel over `lib`, a paired library of two songs, on Laptop; its trash, a folder."""
    model = AttentionModel(lib.index.read)
    model.refresh()
    d = types.SimpleNamespace(lib=lib, model=model, words=[], went=[], retried=[], wrote=[],
                              moves=[], other=Other(), renamed=({}, {}), on=True,
                              out=False, settled=[])  # fmt: skip

    def trash(full):
        to = str(tmp_path / f"{len(d.went)}.gone")
        os.rename(full, to)
        d.went.append(os.path.basename(full))
        return to

    def holds(songs):
        import dataclasses

        wanted = {h for _, h in songs}
        return [dataclasses.replace(r, sha256=scanner.whole_hash(lib.full(p)))
                for p, r in lib.scanned().items() if r.ident in wanted]  # fmt: skip

    d.changes = types.SimpleNamespace(
        recording=lib.recording, journal_on=lambda: d.on, say=d.words.append,
        after_save=lambda out, text="": d.words.append(out.refused or text),
    )  # fmt: skip
    d.sync = types.SimpleNamespace(holds=holds, renames=lambda paths: d.renamed,
                                   retry=lambda paths: d.retried.extend(paths),
                                   left=lambda: d.out, settle_left=d.settled.append)  # fmt: skip
    d.panel = syncpanel.SyncPanel(
        lib.root, model, lib.index.read, d.sync, d.changes, save_tags, trash, others=[d.other],
        saved=d.wrote.extend, moved=lambda: d.moves.append(1),
    )  # fmt: skip
    d.hash = lib.look(SONG).hash
    yield d
    d.panel.close()


def show(d, *found):
    d.model.set_sync(list(found), WHO, True)
    d.model.choose("sync")
    d.model.click(next(i for i in range(d.model.rowCount())
                       if d.model.sync_at(i).id == found[0].id), False, False)  # fmt: skip


def of(d, field, *rows, lid="one", at=900, **more):
    return listing(field, *rows, songs=more.pop("songs", ((SONG, d.hash),)), lid=lid, at=at, **more)


def applied(d, qtbot, at=None):
    """Apply, with the row `at` checked first; what was logged."""
    before = d.lib.log.highest(d.lib.log.own)
    if at is not None:
        d.panel.check(at)
    assert d.panel.property("applyLater") == ""
    d.panel.apply()
    qtbot.waitUntil(lambda: d.panel.property("applyLater") != "A choice is being saved",
                    timeout=WAIT)  # fmt: skip
    return d.lib.entries(before)


def test_the_value_chosen_is_written_logged_and_the_next_problem_shown(desk, qtbot):
    year = of(desk, "year", (2021, [DESKTOP]), (2003, [LAPTOP]))
    genre = of(desk, "genres", (["Drone"], [DESKTOP]), (["Soul"], [LAPTOP]), lid="two", at=800)
    show(desk, year, genre)
    p = desk.panel
    assert p.property("opened") and p.property("title") == "Neap Tide"
    assert p.property("heading") == "Year changed on two computers"
    assert [(c["text"], c["pin"], c["checked"]) for c in p.property("choices")] == [
        ("2003", True, False), ("2021", False, True)]  # fmt: skip
    assert p.property("alsoLinks") == [{"id": "two", "text": "Genre changed on two computers"}]
    (e,) = [e for e in applied(desk, qtbot, 0) if e.kind == logs.SETTLE]
    assert e.obj["changes"][0]["value"] == 2003
    assert year_of(desk) == 2003 and len(desk.wrote) == 1
    assert desk.words == ["Kept 2003 for Year of Neap Tide"]
    assert p.property("heading") == "Genre changed on two computers"  # the next
    assert p.property("alsoLinks") == [] and desk.model.sync_selected() == "two"
    assert chip_label(desk) == "Sync (1)"
    applied(desk, qtbot)  # the value held, kept: no file written
    assert not p.property("opened") and chip_label(desk) == "Sync"


def year_of(d):
    return next(t for t in tags.read(d.lib.full(SONG)) if isinstance(t, tags.Tags)).year


def chip_label(d):
    return next(c["label"] for c in d.model.property("chips") if c["name"] == "sync")


def test_a_song_is_moved_or_trashed_as_chosen(desk, qtbot):
    place = of(desk, "place", (SONG, [DESKTOP]), ("LD/New/Tide.flac", [LAPTOP]))
    show(desk, place)
    assert applied(desk, qtbot, 0)[-1].kind == logs.SETTLE
    assert os.path.isfile(desk.lib.full("LD/New/Tide.flac")) and desk.moves == [1]
    other = ((MP3, desk.lib.look(MP3).hash),)
    show(desk, of(desk, "trash", ("tags", [LAPTOP]), ("trash", [DESKTOP]), songs=other, lid="t"))
    row = desk.panel.property("choices")[0]
    assert row["draws"] == "file" and row["song"] >= 0 and "MP3" in row["line"]
    applied(desk, qtbot, 1)
    assert desk.went == [os.path.basename(MP3)]


def test_files_at_one_path_are_kept_by_their_checkboxes_one_at_least(desk, qtbot):
    here = {"path": SONG, "hash": desk.hash, "sha256": "a" * 64, "size": 5}
    there = {"path": "LD/away.flac", "hash": "b" * 64, "sha256": "c" * 64, "size": 31_600_000}
    show(desk, of(desk, "files", (here, [DESKTOP]), (there, [LAPTOP]), songs=((SONG, None),)))
    p = desk.panel
    assert p.property("several") and [c["checked"] for c in p.property("choices")] == [True, True]
    assert p.property("choices")[0]["line"] == "31.6 MB"  # not on this computer: its size alone
    p.check(0)
    p.check(1)
    assert p.property("applyLater") == "Keep at least one file"
    p.apply()
    assert desk.words == []
    (e,) = applied(desk, qtbot, 0)
    assert [f["path"] for f in e.obj["changes"][0]["value"]] == ["LD/away.flac"]
    assert desk.went == [os.path.basename(SONG)]


def test_deletes_kept_a_song_sent_names_taken_and_a_retry(desk, qtbot):
    songs = ((SONG, desk.hash), ("LD/gone.flac", "d" * 64))
    show(desk, of(desk, "deletes", ("trash", [DESKTOP]), songs=songs, key=DESKTOP))
    p = desk.panel
    assert p.property("applyLater") == "Choose one first"
    assert p.property("songNames") == ["Neap Tide", "gone"]
    assert [e.kind for e in applied(desk, qtbot, 1)] == [logs.FILE, logs.SETTLE]
    show(desk, of(desk, "alone", ("alone", [LAPTOP]), lid="a"))
    assert [e.kind for e in applied(desk, qtbot, 0)] == [logs.FILE]
    desk.renamed = ({SONG: "LD/Neap_.flac"}, {SONG: desk.hash})
    show(desk, of(desk, "name", ("character", [MEDIA]), key=MEDIA, lid="n"))
    qtbot.waitUntil(lambda: "Neap_" in p.property("choices")[0]["line"], timeout=WAIT)
    assert [e.kind for e in applied(desk, qtbot, 0)] == [logs.MOVE]
    assert os.path.isfile(desk.lib.full("LD/Neap_.flac"))
    show(desk, of(desk, "apply", ({"reason": "in use"}, []), lid="f"))
    assert applied(desk, qtbot, 0) == [] and desk.retried == [SONG]
    assert desk.words[-1] == "Trying again" and chip_label(desk) == "Sync (1)"  # still to apply


def test_the_row_over_a_pairing_settles_all_that_differs_in_one_entry_undone_as_one(desk, qtbot):
    """R20.22: Desktop's or Laptop's for every song still listed, applied once."""
    from test_app_syncrows import apart

    from musikata.syncrows import listed
    from musikata_core import history
    from musikata_core.sync import choices, replica

    was = tags.read(desk.lib.full(SONG))
    other = (MP3, desk.lib.look(MP3).hash)
    found = [
        apart("title", "Theirs", "Mine", lid="a", songs=((SONG, desk.hash),)),
        apart("year", 2001, 2002, lid="b", songs=((SONG, desk.hash),)),
        apart("place", "LD/Moved.mp3", MP3, lid="c", songs=(other,)),
    ]
    rest = of(desk, "genres", (["X"], [DESKTOP]), (["Y"], [LAPTOP]), lid="z", at=1)
    desk.model.set_sync(listed(replica.Shown(kept=(*found, rest))), WHO, True)
    desk.model.choose("sync")
    desk.model.click(0, False, False)
    p = desk.panel
    assert p.property("heading") == "Desktop and Laptop differ · 2 songs"
    assert [(c["text"], c["checked"], c["pin"]) for c in p.property("choices")] == [
        ("Laptop's", False, True), ("Desktop's", False, False)]  # fmt: skip
    assert p.property("applyLater") == "Choose one first" and len(p.property("songNames")) == 2
    entries = applied(desk, qtbot, 1)
    settled_ = [c for e in entries if e.kind == logs.SETTLE for c in e.obj["changes"]]
    assert {c["listing"]: c["value"] for c in settled_} == {
        "a": "Theirs", "b": 2001, "c": "LD/Moved.mp3"}  # fmt: skip
    assert year_of(desk) == 2001 and os.path.isfile(desk.lib.full("LD/Moved.mp3"))
    assert desk.words == ["Kept Desktop's for 2 songs that differed"]
    assert (
        p.property("heading") == "Genre changed on two computers" and chip_label(desk) == "Sync (1)"
    )
    folder_ = history.folder_of(desk.lib.root)
    (name,) = [n for n in os.listdir(folder_) if n.endswith(".json")]
    entry = history.read(folder_, name)
    record = desk.lib.recording(name)
    assert choices.undoing(entry, desk.lib.journal, record)
    plan = history.plan(entry, desk.lib.root, history.finder(desk.lib.index.read()))
    assert len(plan.files) == 2 and was is not None
    undone = record._also()
    assert [w.kind for w in undone] == [logs.UNSETTLE] * 3
    again = choices.read_all(record._settle)
    assert [k.undo for k in again] == [True] * 3 and choices.read_all({"all": [{}]}) is None


def test_a_choice_refused_leaves_the_problem_and_says_why(desk, qtbot):
    record = desk.lib.recording()
    record._read_only = lambda: True
    desk.changes.recording = lambda: record
    show(desk, of(desk, "year", (2021, [DESKTOP]), (2003, [LAPTOP])))
    assert applied(desk, qtbot, 0) == []
    assert desk.panel.property("opened") and chip_label(desk) == "Sync (1)"
    assert desk.words and year_of(desk) != 2003
    desk.on = False  # this library's log isn't open
    assert desk.panel.property("applyLater") == "Sync isn't running here yet"


def test_a_cover_is_shown_by_its_picture_with_its_size(desk, qtbot):
    from musikata_core.tags.read import pictures

    data = pictures(desk.lib.full(SONG))[0].data
    import hashlib

    held, gone_ = hashlib.sha256(data).hexdigest(), "e" * 64
    show(desk, of(desk, "cover", (held, [DESKTOP]), (gone_, [LAPTOP])))
    qtbot.waitUntil(lambda: desk.panel.property("choices")[1]["cover"] != "", timeout=WAIT)
    away, here = desk.panel.property("choices")
    assert here["cover"].startswith("data:image/") and "×" in here["line"]
    assert away["cover"] == "" and away["line"] == "Its picture hasn't arrived yet"


def test_one_panel_shows_there_at_a_time_and_it_follows_the_grid(desk):
    a = of(desk, "year", (1, [DESKTOP]), (2, [LAPTOP]), lid="a")
    b = of(desk, "album", ("A", [DESKTOP]), ("B", [LAPTOP]), lid="b", at=800)
    desk.other.open = True
    show(desk, a, b)
    p = desk.panel
    assert p.property("opened") and not desk.other.open
    desk.model.press(int(Qt.Key.Key_Down), 0, 5)
    assert p.property("heading") == "Album changed on two computers"
    p.show("a")
    assert p.property("heading") == "Year changed on two computers"
    p.check(0)
    changed = of(desk, "year", (1, [DESKTOP]), (2, [LAPTOP]), (3, [MEDIA]), lid="a")
    desk.model.set_sync([changed, b], WHO, True)  # a third computer's value came
    assert len(p.property("choices")) == 3 and p.property("choices")[1]["checked"]  # the held
    desk.model.set_sync([b], WHO, True)  # settled on another computer
    assert not p.property("opened")
    show(desk, a)
    desk.other.show()
    assert not p.property("opened")
    assert desk.model.openSelected() and p.property("opened")  # Enter
    desk.model.clearSelection()
    p.hide()
    p.open("nothing")
    assert not p.property("opened")


def test_a_problem_settled_here_shows_again_if_it_is_still_listed_later(desk, monkeypatch):
    from musikata import attention as attention_app

    waits = []
    monkeypatch.setattr(attention_app.QTimer, "singleShot",
                        lambda ms, owner, then: waits.append((ms, then)))  # fmt: skip
    a = of(desk, "year", (1, [DESKTOP]), (2, [LAPTOP]), lid="a")
    show(desk, a)
    desk.model.settled("a")
    assert chip_label(desk) == "Sync" and desk.model.listing_of("a") is None
    ((ms, then),) = waits
    assert ms == attention_app.SETTLED_MS
    then()
    assert chip_label(desk) == "Sync (1)"


def test_settle_on_a_card_shows_that_problem_then_the_songs_next_and_closes(desk, qtbot):
    """R2.8.1: in whichever view is open, the grid's selection aside."""
    a = of(desk, "year", (1, [DESKTOP]), (2003, [LAPTOP]), lid="a")
    b = of(desk, "album", ("A", [DESKTOP]), ("B", [LAPTOP]), lid="b", at=800)
    c = of(desk, "year", (1, [DESKTOP]), (2, [LAPTOP]), lid="c", at=700,
           songs=((MP3, desk.lib.look(MP3).hash),))  # fmt: skip
    desk.model.set_sync([a, b, c], WHO, True)
    p = desk.panel
    p.settle("a")
    assert p.property("opened") and desk.model.sync_selected() == ""
    applied(desk, qtbot)
    assert p.property("heading") == "Album changed on two computers"
    applied(desk, qtbot)  # the last of this song's, though another song has one
    assert not p.property("opened") and chip_label(desk) == "Sync (1)"
    p.settle("c")
    desk.model.set_sync([], WHO, True)  # settled on another computer meanwhile
    assert not p.property("opened")


def test_out_of_sync_a_choice_changes_this_folder_alone_and_is_taken_off_the_list(desk, qtbot):
    """R20.12: the listings outlast leaving."""
    desk.out, desk.on = True, False
    desk.lib.journal.detach()
    show(desk, of(desk, "year", (2021, [DESKTOP]), (2003, [LAPTOP])))
    assert applied(desk, qtbot, 0) == []  # nothing logged
    assert year_of(desk) == 2003 and desk.settled == ["one"]


# ---------- the marks and the cards (R2.8.1, R2.8.2) ----------


def test_a_song_with_a_sync_problem_is_marked_with_its_folders_and_album_and_has_its_card():
    from musikata import problems, syncrows

    row = lambda i, text, title="T", songs=(7,), words=("T",): syncrows.Row(  # noqa: E731
        i, "changed", title, "", text, songs=songs, words=words)  # fmt: skip
    page = syncrows.Page(
        (row("a", "Year changed on two computers"),
         row("b", "Laptop removed 2 songs", "", (7, 8), ("T", "U"))),
        frozenset({7, 8}), {7: ("LD/TT/1.flac", 3), 8: ("LD/2.flac", None)},
    )  # fmt: skip
    marks = problems.Marks()
    marks.take_sync(page)
    assert marks.mark(7) == marks.mark(8) == "warn" and marks.mark(9) == marks.mark(None) == ""
    assert marks.tip(7) == "Year changed on two computers · Laptop removed 2 songs"
    assert marks.has(7) and not marks.has(9) and marks.revision == 1
    assert [marks.dot(f) for f in ("", "LD", "LD/TT", "MO")] == ["warn", "warn", "warn", ""]
    assert marks.dot_tip("LD") == "2 songs to settle in Sync"
    assert marks.dot_tip("LD/TT") == "1 song to settle in Sync" == marks.album_tip(3)
    assert marks.album_dot(3) == "warn" and marks.album_dot(4) == ""
    cards = [problems.sync_card(r, i) for i, r in enumerate(marks.sync_of(7))]
    assert [c["heading"] for c in cards] == [
        "Year changed on two computers", "Laptop removed 2 songs, this one among them"]  # fmt: skip
    assert all(not c["ignorable"] and [a["name"] for a in c["actions"]] == ["settle"]
               for c in cards)  # fmt: skip
    marks.take_sync(syncrows.Page())
    assert marks.mark(7) == ""


# ---------- in the window ----------


@pytest.mark.slow
def test_a_songs_mark_opens_its_card_whose_settle_opens_the_sync_panel(shell, qtbot, qtlog):  # noqa: F811
    from musikata import problems

    lib_, panel_ = shell.library, shell.sync_panel
    path = LD
    lib_.property("attention").set_sync(
        [listing("year", (1, [DESKTOP]), (2, [LAPTOP]), songs=((path, None),), lid="y")], WHO, True
    )
    lib_.show("songs")
    songs = lib_.property("songs")
    settled(shell, qtbot)
    row = next(i for i in range(songs.rowCount()) if songs.row(i)["path"] == path)
    assert "ear changed on two computers" in lib_.marks.tip(songs.song_at(row))
    cards = shell.engine.rootObjects()[0].property("problems")
    cards.openRow(songs, row)
    settled(shell, qtbot)
    (card,) = [c for c in cards.property("problems") if c["kind"] == problems.SYNC]
    assert cards.property("problems")[0] is not None and card["index"] == 0  # first
    (button,) = find(shell, "problemAction-settle")
    assert layout.faults(shell.window) == []
    click(shell, button)
    assert panel_.property("opened") and not cards.property("opened")
    assert card["listing"] == "y" and lib_.property("view") == "songs"
    settled(shell, qtbot)
    assert find(shell, "syncHeading")
    lib_.show("albums")
    assert not panel_.property("opened")
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_panel_in_the_window_opens_on_a_click_and_takes_one(shell, qtbot, qtlog):  # noqa: F811
    """L40 and L42 in the window, over the tour's listings: a row clicked opens the panel, a
    choice clicked is checked, a place is a link to its folder, × closes it."""
    page, panel_ = shell.library.property("attention"), shell.sync_panel
    toured, name, _ = tour.sync_shown("L42", shell.sync.now())
    shell.sync.go(toured, name)
    shell.library.show("attention")
    page.choose("sync")
    settled(shell, qtbot)
    click(shell, find(shell, "syncRow")[0])
    qtbot.waitUntil(lambda: panel_.property("opened"), timeout=WAIT)
    for row in [r for r in range(page.rowCount())]:
        page.click(row, False, False)
        settled(shell, qtbot)
        assert find(shell, "syncHeading")[0].property("text") == panel_.property("heading")
        assert layout.faults(shell.window) == []
    page.show_sync("Moved on", True)
    settled(shell, qtbot)
    rows = find(shell, "syncChoice")
    assert len(rows) == 2 and len(find(shell, "syncPin")) == 1
    click(shell, rows[0])
    assert panel_.property("choices")[0]["checked"]
    at = find(shell, "syncValue")[0].mapToScene(QPointF(5, 8)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
    qtbot.waitUntil(lambda: shell.library.property("view") == "folders", timeout=WAIT)
    assert not panel_.property("opened")
    shell.navigation.back()
    qtbot.waitUntil(lambda: shell.library.property("view") == "attention", timeout=WAIT)
    page.show_sync("Moved on", True)
    settled(shell, qtbot)
    click(shell, find(shell, "closeSync")[0])
    assert not panel_.property("opened")
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
