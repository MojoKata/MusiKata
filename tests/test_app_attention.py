"""Needs attention in the running app (src/musikata/attention.py; R2.8, L09-needs-attention): the
page of problems, each a heading with its fixes and its songs, the chips, the selection and its
bar, the count in the sidebar, each heading's action (Edit tags, Album art, Merge, Show in folder)
and Ignore kept in the root's ignored.json, Restore; and the Merge of an artist's or an album's
names through the preview, the batch and the change history.

Why: the page is where MusiKata says what it can help fix and where it is fixed in bulk; its count
must be what is there now, a heading must list the songs its fix acts on, a selection must reach
the action that fits it, a dismissal must hold until the file changes (on every computer sharing
the root) and a restoral must undo it everywhere, and a merge must show the files it changes
before it writes them, as one entry Undo puts back."""

import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import tree
from fakes import FakeClock, FakeJournal, fill, wav
from PySide6.QtCore import QObject, QPoint, QPointF, Qt, Slot
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, bridges, layout, tour
from musikata import attention as attention_app
from musikata.attention import (
    Attention,
    AttentionModel,
    NameMerge,
    SongFacts,
    album_parts,
    bar_actions,
    chip_label,
    chips_of,
    count_text,
    covered_text,
    empty_text,
    heading_line,
    heading_row,
    heading_words,
    more_text,
    path_parts,
    play_note,
    reveal_command,
    rows_of,
    song_row,
    where_of,
    words_of,
)
from musikata.history import ChangeHistory
from musikata_core import attention, db, headings, misnamed, rootfiles, scanner, settings, tags
from musikata_core.attention import Entry
from musikata_core.clock import SystemClock
from musikata_core.headings import Heading
from musikata_core.problems import Spread

ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
NOW = datetime(2026, 11, 26, 21, 0, tzinfo=UTC)
H1 = "1" * 64


def history_of(music, index):
    return ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop",
                         settings.RootTags(), executor=ThreadPoolExecutor(1), watching=False,
                         message_ms=60_000)  # fmt: skip


# ---------- what a heading, a song and a chip say ----------


def names(actions):
    return [a["name"] for a in actions]


def test_each_heading_says_its_problem_and_how_many_and_has_the_cards_fixes_then_ignore():
    """Decision 7, L09: a heading's name and short line, its fixes the Problems panel's card has
    (L35), icons alone with their tooltips, Ignore last saying what it covers."""
    copies = Heading(Entry(attention.COPIES, "a/1.flac", "Signal Fires"), (1, 2, 3))
    row = heading_row(copies)
    assert (row["title"], row["line"], row["tone"], row["icon"]) == (
        "Same song more than once", "Signal Fires · 3 files", "warn", "attention")  # fmt: skip
    assert names(row["actions"]) == ["review", "ignore"]
    assert row["actions"][0]["icon"] == "wrench" and row["actions"][-1]["icon"] == "earOff"
    assert row["actions"][-1]["tip"] == "Ignore for these 0 copies until one of them changes"
    artist = Heading(Entry(attention.NAMES_ARTIST, "Lumen Drift", "Lumen Drift",
                           names=("Lumen Drift", "Lumen drift"), counts=(412, 3)),
                     tuple(range(415)), 2)  # fmt: skip
    spread = (Spread("artist", (("Lumen Drift", 412), ("Lumen drift", 3))),)
    row = heading_row(artist, spread)
    assert (row["title"], row["line"]) == ("Artist spelled 2 ways", "415 songs")
    assert names(row["actions"]) == ["merge", "ignore"]
    assert row["actions"][0]["tip"] == "Choose the spelling you want for all 415 songs"
    assert row["actions"][-1]["tip"] == "Ignore for all 415 songs with these spellings"
    path = heading_row(Heading(Entry(attention.PATH, "LD/TT", "TT", counts=(2, 9)), (4, 5)))
    assert (path["title"], path["line"], names(path["actions"])) == (
        "Tags differ from the path", "2 songs", ["infer", "ignore"])  # fmt: skip
    assert path["actions"][0]["tip"] == "Choose the tags to take from the path for 2 songs"
    broken = heading_row(Heading(Entry(attention.UNREADABLE, "a/03.mp3", "a/03.mp3"), (9,)))
    assert (broken["title"], broken["line"], broken["tone"]) == ("Couldn't be read", "1 file",
                                                                  "err")  # fmt: skip
    assert names(broken["actions"]) == ["retry", "ignore"]  # the rows' menus show and trash
    assert broken["actions"][0]["tip"] == "Read the file again"
    assert broken["actions"][1]["tip"] == "Ignore this problem until the file changes"
    assert broken["about"] == "a/03.mp3"
    differs = heading_row(Heading(Entry(attention.ALBUM_DIFFERS, "LD/TT", "Tide Tables", album=7,
                                        fields=("year",)), (1, 2)),
                          (Spread("year", (("2021", 8), ("2019", 1))),))  # fmt: skip
    # its album apart from the line, a link to its page (#155 item 8)
    assert (differs["title"], differs["line"], names(differs["actions"])) == (
        "Album's songs differ in year",
        "2 songs",
        ["edit", "lookup", "ignore"],
    )
    assert (differs["albumId"], differs["albumTitle"]) == (7, "Tide Tables")
    assert [a["tip"] for a in differs["actions"][:2]] == [
        "Edit the tags of 9 songs", "Choose the album's tags from those found online"]  # fmt: skip
    assert (path["albumId"], path["albumTitle"]) == (-1, "")
    # a suggestion: quieter, its fixes and no Ignore
    small = heading_row(Heading(Entry(attention.COVER_SMALL, "MO/K", "Kindling", width=300,
                                      height=300), (7, 8)))  # fmt: skip
    assert (small["title"], small["line"], small["tone"], small["icon"]) == (
        "Cover under 500 × 500", "Kindling · 300 × 300 · 2 songs", "", "image")  # fmt: skip
    assert names(small["actions"]) == ["art", "online"]
    assert [a["tip"] for a in small["actions"]] == [
        "Choose the album's cover", "Choose the album's cover from those found online"]  # fmt: skip
    one = heading_row(Heading(Entry(attention.ONE_FILE, "MO/Live.flac", "Live at the Lantern"),
                              (6,)))  # fmt: skip
    assert (one["line"], one["actions"]) == ("Live at the Lantern · 1 file", [])
    encoding = heading_line(Heading(Entry(attention.ENCODING, "a.mp3", "Маяк"), (1,)))
    assert encoding == "1 song"


def test_a_kinds_heading_says_how_many_and_its_fix_and_ignore_cover_all_of_them():
    """R2.8, the owner (Dec 4): "Couldn't be read · 50 files" with Retry and Ignore for all;
    "Wrong encoding · 12 songs" with Fix encoding…; "Tags and path say nothing · 7 files" with
    Identify…; under Ignored, Restore for all of them."""

    def kind(k, n, ignored=False):
        es = tuple(Entry(k, f"a/{i:02}.mp3", song=i) for i in range(n))
        return Heading(es[0], tuple(range(n)), 0, ignored, es)

    broken = heading_row(kind(attention.UNREADABLE, 50))
    assert (broken["title"], broken["line"], names(broken["actions"])) == (
        "Couldn't be read", "50 files", ["retry", "ignore"])  # fmt: skip
    assert [a["tip"] for a in broken["actions"]] == [
        "Read 50 files again", "Ignore all 50 files until they change"]  # fmt: skip
    wrong = heading_row(kind(attention.ENCODING, 12))
    assert (wrong["title"], wrong["line"], names(wrong["actions"])) == (
        "Wrong encoding", "12 songs", ["fix", "ignore"])  # fmt: skip
    assert wrong["actions"][0]["tip"] == "Choose the encoding of the tag's text for 12 songs"
    assert wrong["actions"][-1]["tip"] == "Ignore all 12 songs until they change"
    unnamed = heading_row(kind(attention.UNNAMED, 7))
    assert (unnamed["title"], unnamed["line"], names(unnamed["actions"])) == (
        "Tags and path say nothing", "7 files", ["identify", "ignore"])  # fmt: skip
    assert unnamed["actions"][0]["tip"] == "Choose the tags found by sound for 7 files"
    one = heading_row(kind(attention.UNNAMED, 1))
    assert one["actions"][0]["tip"] == "Choose the tags found by the file's sound"
    assert unnamed["actions"][-1]["tip"] == "Ignore all 7 files until they change"
    gone = heading_row(kind(attention.UNREADABLE, 3, ignored=True))
    assert [(a["name"], a["tip"]) for a in gone["actions"]] == [
        ("restore", "Show these 3 problems again")]  # fmt: skip
    assert heading_row(kind(attention.UNREADABLE, 1, ignored=True))["actions"] == [
        attention_app.RESTORE]  # fmt: skip
    # a search finds a kind's heading by any of its files
    assert "a/49.mp3" in heading_words(kind(attention.UNREADABLE, 50))


def test_a_dismissed_heading_has_restore_alone_the_apps_undo_arrow():
    """Decision 7: under Ignored, each problem with Restore, its tooltip what it does without its
    name (#155 item 5), "Show this problem again"."""
    row = heading_row(Heading(Entry(attention.PATH, "LD/TT", "TT"), (4,), ignored=True))
    assert row["actions"] == [{"name": "restore", "label": "Restore", "writes": False,
                               "tip": "Show this problem again", "later": "",
                               "icon": "undo"}]  # fmt: skip
    assert row["ignored"] is True


def test_a_songs_row_says_its_title_artist_and_album_or_folder():
    """L09: a checkbox, title, artist, then album or folder: the folder where it tells the songs
    apart (copies, files), and for a song on no album; a file's name for no title, — for no
    artist. Every folder shown is a link to its file (#155 item 1); an album isn't."""
    row = song_row(attention.NAMES_ARTIST, "LD/TT/01.flac", "Neap Tide", "Lumen Drift",
                   "Tide Tables")  # fmt: skip
    assert (row["type"], row["title"], row["artist"], row["where"], row["link"]) == (
        "song", "Neap Tide", "Lumen Drift", "Tide Tables", "")  # fmt: skip
    copy = song_row(attention.COPIES, "_Incoming/TT/04.flac", "Signal Fires", "LD", "TT")
    assert (copy["where"], copy["link"]) == ("_Incoming/TT", "_Incoming/TT/04.flac")
    broken = song_row(attention.UNREADABLE, "In/03 - Slack Water.mp3", None, None, None)
    assert (broken["title"], broken["artist"], broken["where"]) == ("03 - Slack Water.mp3", "—",
                                                                    "In")  # fmt: skip
    assert broken["link"] == "In/03 - Slack Water.mp3"
    lone = song_row(attention.NAMES_ARTIST, "top.flac", "Top", "X", None)  # on no album: its folder
    assert (lone["where"], lone["link"]) == ("Your music folder", "top.flac")
    assert where_of(attention.COPIES, "top.flac", "A") == "Your music folder"
    assert where_of(attention.ENCODING, "a/b.mp3", None) == "a"
    # given its values (an album's songs', the tag's and the path's), those in the album's place
    valued = song_row(attention.PATH, "a/b.mp3", "B", "X", "A", [{"text": "2012 → 2021"}])
    assert (valued["where"], valued["link"], valued["parts"]) == ("", "", [{"text": "2012 → 2021"}])
    assert more_text(413) == "…and 413 more" and more_text(1200) == "…and 1,200 more"


def test_the_chips_are_a_word_and_a_count_each_what_they_list_in_their_tooltips():
    """Decision 7, #155 items 4 and 6: All, Copies, Names, Paths, Encoding, Unreadable, Extensions,
    Unnamed, Albums; a gap; Suggestions and Ignored; each a word and its count, "All (14)", one at 0
    its word alone; its tooltip what it lists, without the count. The songs the chip covers: "212
    songs"."""
    chips = chips_of({"all": 14, "copies": 3, "names": 1, "suggestions": 2, "ignored": 1,
                      "albums": 1_200}, "names")  # fmt: skip
    assert [c["label"] for c in chips] == ["All (14)", "Copies (3)", "Names (1)", "Paths",
                                           "Encoding", "Unreadable", "Extensions", "Unnamed",
                                           "Albums (1,200)",
                                           "Suggestions (2)", "Ignored (1)"]  # fmt: skip
    assert [c["name"] for c in chips if c["chosen"]] == ["names"]
    assert [c["name"] for c in chips if c["gap"]] == ["suggestions"]
    tips = {c["name"]: c["tip"] for c in chips}
    assert tips["all"] == "Every problem"
    assert tips["names"] == "Names spelled more than one way"
    assert tips["paths"] == "Tags that differ from the path"
    assert tips["suggestions"] == "No cover, a small cover, an album in one file"
    assert tips["ignored"] == "Problems you ignored, each with Restore"
    assert all(len(c["label"].split(" (")[0].split()) == 1 for c in chips)  # a word each
    assert chip_label("copies", 0) == "Copies" and chip_label("all", 57) == "All (57)"
    assert covered_text(212) == "212 songs" and covered_text(1) == "1 song"
    assert covered_text(0) == ""
    # a kind's chip added to the names and their words is listed with the rest, data alone
    # (Sync's is there while the library is paired: tests/test_app_syncrows.py)
    assert [c["name"] for c in chips] == [n for n in attention_app.CHIP_NAMES if n != "sync"]


def test_the_badges_tooltip_says_problems_across_songs():
    """Decision 7, #155 item 4: "14 problems across 427 songs", the sidebar badge's tooltip."""
    assert count_text(14, 427) == "14 problems across 427 songs"
    assert count_text(1, 1) == "1 problem across 1 song"
    assert count_text(0, 0) == "No problems"
    assert empty_text("all") == "Nothing needs attention"
    assert empty_text("suggestions") == "No suggestions"
    assert empty_text("ignored") == "Nothing ignored"
    assert empty_text("paths") == "No problems under Paths"
    assert empty_text("all", "zebra") == "No problems match “zebra”"


def test_an_albums_songs_show_their_own_values_those_most_of_it_doesnt_share_off():
    """#155 item 8, L36: under "Album's songs differ in …", a song's own values for the fields the
    album differs in, in FIELDS' order, its cover first; one most of the album doesn't share off
    (amber), its tooltip what most of the album says."""
    spreads = (Spread("year", (("2022", 7), ("2019", 2))),
               Spread("genre", (("Electronic", 6), ("Ambient", 3))))  # fmt: skip
    parts = album_parts((("year", "2019"), ("genre", "Ambient")), spreads)
    assert [(p["text"], p["off"], p["tip"]) for p in parts] == [
        ("2019", True, "Most of the album says 2022"),
        ("Ambient", True, "Most of the album says Electronic")]  # fmt: skip
    plain = album_parts((("year", "2022"), ("genre", "Electronic")), spreads)
    assert [(p["text"], p["off"], p["tip"]) for p in plain] == [
        ("2022", False, ""),
        ("Electronic", False, ""),
    ]
    # in FIELDS' order whatever the spreads', a value none of it has said so
    spreads = (Spread("genre", (("Rock", 5),)), Spread("albumartist", (("", 4), ("VA", 1))),
               Spread("year", (("2021", 3), ("", 2))))  # fmt: skip
    parts = album_parts((("genre", "Rock"), ("albumartist", "VA"), ("year", "")), spreads)
    assert [p["text"] for p in parts] == ["VA", "No year", "Rock"]
    assert [p["joined"] for p in parts] == [False, True, True]  # " · " between them
    assert [p["tip"] for p in parts] == ["Most of the album has no album artist",
                                         "Most of the album says 2021", ""]  # fmt: skip
    # the cover: its thumbnail first, ringed when most of the album's is another or none
    spreads = (
        Spread("year", (("2019", 9), ("2018", 1))),
        Spread("cover", (("a" * 64, 9), ("b" * 64, 1))),
    )
    parts = album_parts((("year", "2018"), ("cover", "b" * 64)), spreads, "image://covers/x")
    assert [(p["pictured"], p["cover"], p["off"], p["joined"]) for p in parts] == [
        (True, "image://covers/x", True, False), (False, "", True, False)]  # fmt: skip
    assert parts[0]["tip"] == "Most of the album has another cover"
    none = album_parts((("cover", "a" * 64),), (Spread("cover", (("", 5), ("a" * 64, 1))),))
    assert none[0]["tip"] == "Most of the album has no cover" and none[0]["cover"] == ""
    assert album_parts((), ()) == []


def test_tags_that_differ_from_the_path_show_the_tags_value_then_the_paths():
    """#155 item 8, L36: "2012 → 2021", a part a field; — for a tag with none."""
    from musikata_core.patterns import Difference

    parts = path_parts([Difference("year", "differs", "2021", "2012"),
                        Difference("genres", "missing", "Ambient")])  # fmt: skip
    assert [p["text"] for p in parts] == ["2012 → 2021", "— → Ambient"]
    assert [p["joined"] for p in parts] == [False, True]
    assert not any(p["off"] for p in parts)
    assert [p["tip"] for p in parts] == ["The tag's year, then the path's",
                                         "The tag's genre, then the path's"]  # fmt: skip
    assert path_parts([]) == []


def test_each_heading_lists_its_first_few_then_and_n_more_unless_listed_whole():
    many = Heading(Entry(attention.NAMES_ARTIST, "A"), tuple(range(10, 425)), 2)
    copies = Heading(Entry(attention.COPIES, "b"), (1, 2, 3))
    assert rows_of([many, copies], ()) == [
        ("head", 0, -1), ("song", 0, 10), ("song", 0, 11), ("more", 0, 413),
        ("head", 1, -1), ("song", 1, 1), ("song", 1, 2), ("song", 1, 3),
    ]  # fmt: skip
    whole = rows_of([many], {many.key})
    assert len(whole) == 416 and ("more", 0, 413) not in whole
    assert rows_of([], ()) == []


def test_the_selection_bar_offers_the_actions_that_fit_the_songs_selected():
    """Decision 7: "N songs", then Play, Infer…, Edit tags, Album art…, Find covers…, Retry,
    Identify…, Fix encoding…, each where it fits."""

    def offered(*facts):
        return [a["action"] for a in bar_actions(facts)]

    plain = SongFacts(frozenset({attention.PATH}), 1)
    assert offered(plain, plain) == ["infer", "edit"]
    no_cover = SongFacts(frozenset({attention.COVER_NONE}), 2)
    assert offered(no_cover) == ["infer", "edit", "art", "covers"]
    assert offered(no_cover, plain) == ["infer", "edit", "covers"]  # two albums: no Album art…
    broken = SongFacts(frozenset({attention.UNREADABLE}), None, True)
    assert offered(broken) == ["retry"] and play_note([broken]) != ""
    assert offered(broken, plain) == ["infer", "edit", "retry"] and play_note([broken, plain]) == ""
    unnamed = SongFacts(frozenset({attention.UNNAMED}))
    wrong = SongFacts(frozenset({attention.ENCODING}), 3)
    assert offered(unnamed, wrong) == ["infer", "edit", "identify", "fix"]
    assert offered() == [] and play_note([]) == ""
    every = [no_cover, broken, SongFacts(frozenset({attention.UNNAMED}), 2),
             SongFacts(frozenset({attention.ENCODING}), 2)]  # fmt: skip
    for a in bar_actions(every):
        assert a["label"] and a["icon"] and a["tip"]  # an icon alone, its tooltip
        assert not a["tip"].startswith(str(a["label"]))  # what it does, not its name (#155)
    assert [a["label"] for a in bar_actions(every)] == [
        "Infer…", "Edit tags", "Album art…", "Find covers…", "Retry", "Identify…",
        "Fix encoding…"]  # fmt: skip
    # what each says, over those of the selection it acts on (#155 item 5)
    assert [a["tip"] for a in bar_actions(every)] == [
        "Choose the tags to take from the path for 3 songs", "Edit the tags of 3 songs",
        "Choose the album's cover", "Choose the album's cover from those found online",
        "Read the file again", "Choose the tags found by sound for 3 files",
        "Choose the encoding of the tag's text"]  # fmt: skip
    assert [a["key"] for a in bar_actions(every)][:2] == ["", "edit"]  # Edit tags (F2)
    other = SongFacts(frozenset({attention.COVER_SMALL}), 5)
    tips = {a["action"]: a["tip"] for a in bar_actions([no_cover, other, broken, broken])}
    assert tips["covers"] == "Choose covers found online for 2 albums"
    assert tips["retry"] == "Read 2 files again" and tips["edit"] == "Edit the tags of 2 songs"
    assert {a["action"]: a["tip"] for a in bar_actions([plain])}["edit"] == "Edit the song's tags"


def test_a_search_keeps_the_headings_whose_words_it_finds_case_and_accents_aside():
    h = Heading(Entry("names-artist", "Beyoncé", "Beyoncé", names=("Beyoncé", "beyoncé"),
                      counts=(1, 1)), (1, 2), 2)  # fmt: skip
    said = heading_words(h)
    assert all(w in said for w in words_of("BEYONCE spelled"))
    assert not all(w in said for w in words_of("beyonce jazz"))


def test_show_in_folder_asks_each_platforms_file_manager_to_select_the_file():
    """R2.8: Explorer's /select, Finder's reveal, the desktop's file manager over D-Bus; with none,
    the folder is opened."""
    assert reveal_command("C:\\M\\a.mp3", "win32", bool) == ["explorer", "/select,C:\\M\\a.mp3"]
    assert reveal_command("/M/a.mp3", "darwin", bool) == ["open", "-R", "/M/a.mp3"]
    linux = reveal_command("/M/a b.mp3", "linux", lambda name: name == "dbus-send")
    assert linux[0] == "dbus-send" and "array:string:file:///M/a b.mp3" in linux
    assert "org.freedesktop.FileManager1.ShowItems" in linux
    assert reveal_command("/M/a.mp3", "linux", lambda name: None) is None


def test_a_file_manager_that_fails_or_cant_start_is_logged_and_the_folder_opened_instead(
    monkeypatch, caplog
):
    """R2.8's Show in folder runs its command to the end: one that can't be started, or that says
    it failed, is logged and its folder is opened instead; Explorer says 1 when it worked."""
    ran = []

    def answering(code=0, error=None):
        def run(command, **_kw):
            ran.append(command)
            if error is not None:
                raise error
            return subprocess.CompletedProcess(command, code, b"", b"no FileManager1")

        return run

    monkeypatch.setattr(attention_app.subprocess, "run", answering(0))
    assert attention_app.run_file_manager(["dbus-send", "--session"]) is True
    monkeypatch.setattr(attention_app.subprocess, "run", answering(1))
    assert attention_app.run_file_manager(["explorer", "/select,a"]) is (
        sys.platform in ("win32", "darwin")
    )
    monkeypatch.setattr(attention_app.subprocess, "run", answering(error=OSError("not found")))
    assert attention_app.run_file_manager(["dbus-send"]) is False
    assert "couldn't show the file in its folder: not found" in caplog.text
    assert len(ran) == 3


# ---------- the page in the library ----------

SONGS = [
    {"path": "LD/GH/01.flac", "title": "Tidewater", "artist": "Lumen Drift",
     "album": "Glass Harbor", "albumartist": "Lumen Drift", "genres": ("Electronic",),
     "year": 2019},
    {"path": "LD/GH/02.flac", "title": "Glass", "artist": "lumen drift", "album": "Glass Harbor",
     "albumartist": "Lumen Drift", "genres": ("Electronic",), "year": 2020},
    {"path": "MO/K/01.flac", "title": "Kindling", "artist": "Mara Okafor", "album": "Kindling",
     "genres": ("Soul",)},
]  # fmt: skip


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    yield i
    i.close()


@pytest.fixture
def lib(index, tmp_path, qapp, qtbot):
    fill(index, SONGS)
    library = bridges.Library(str(tmp_path / "Music"), index, str(tmp_path), ThreadPoolExecutor)
    yield library
    library.close()


def shown(model):
    return [(model.row(i)["type"], model.row(i)["title"]) for i in range(model.rowCount())]


def test_needs_attention_opens_from_the_sidebar_with_its_count_and_chips(lib, qtbot):
    """R2.8, decision 7: the page and its badge, counting problems (the covers are suggestions),
    "2 problems across 2 songs" in its tooltip; the header the title alone (#155 item 4), the
    songs the chip chosen covers at the chips' end; each heading's songs."""
    model = lib.property("attention")
    assert lib.property("attentionCount") == "2"  # a name spelled 2 ways, Glass Harbor's year
    assert lib.property("attentionTip") == "2 problems across 2 songs"
    lib.show("attention")
    assert lib.property("title") == "Needs attention" and lib.property("section") == "attention"
    assert lib.property("viewCount") == ""
    assert model.property("coveredText") == "2 songs"
    assert [c["label"] for c in model.property("chips")][:3] == ["All (2)", "Copies", "Names (1)"]
    assert lib.property("searchHint") == "Search these" and lib.property("sorts") == []
    assert shown(model) == [("head", "Artist spelled 2 ways"), ("song", "Tidewater"),
                            ("song", "Glass"), ("head", "Album's songs differ in year"),
                            ("song", "Tidewater"), ("song", "Glass")]  # fmt: skip
    assert model.row(1)["where"] == "Glass Harbor" and model.row(2)["artist"] == "lumen drift"
    assert [model.row(i)["last"] for i in range(6)] == [False, False, True, False, False, True]
    assert model.row(0)["first"] and not model.row(1)["first"]
    model.choose("suggestions")
    assert [t for kind, t in shown(model) if kind == "head"] == ["No cover", "No cover"]
    assert model.property("coveredText") == "3 songs"  # Glass Harbor's two and Kindling
    model.choose("ignored")
    assert shown(model) == [] and lib.property("emptyText") == "Nothing ignored"
    assert model.property("coveredText") == ""
    roles = {bytes(v).decode(): k for k, v in model.roleNames().items()}
    model.choose("all")
    assert model.data(model.index(0), roles["title"]) == "Artist spelled 2 ways"
    assert model.data(model.index(99), roles["title"]) is None
    assert model.data(model.index(0), 0) is None
    assert model.data(model.index(0), roles["selected"]) is False
    assert model.entry_at(1).kind == "names-artist" and model.entry_at(99) is None
    assert model.song_at(0) is None and model.song_at(1) is not None
    with pytest.raises(ValueError, match="no such chip"):
        model.choose("dupes")
    # the badge's tooltip, and the songs covered at the chips' end, as the QML binds them
    assert 'badgeTip: modelData[0] === "attention" ? side.library.attentionTip' in tree.qml(
        "Sidebar.qml"
    )
    covered = tree.qml_item(tree.qml("AttentionView.qml"), "attentionCovered")
    assert "text: view.model.coveredText" in covered and "anchors.right: parent.right" in covered


def test_a_songs_row_links_its_folder_shows_its_values_and_plays_alone(lib, index):
    """#155 items 1, 7 and 8 on the page: under an album whose songs differ, each song's own year
    in the album's place, the one most of the album doesn't share off; the heading's album a link
    to its page; a folder shown a link to the file; ▶ plays the song alone, now; on a file that
    couldn't be read or has the wrong extension, it is faded, saying why (#156 item 6)."""
    model = lib.property("attention")
    head = model.row(3)
    assert (head["title"], head["line"], head["albumTitle"]) == (
        "Album's songs differ in year", "2 songs", "Glass Harbor")  # fmt: skip
    album = index.read().execute("SELECT id FROM album WHERE title = 'Glass Harbor'").fetchone()[0]
    assert head["albumId"] == album and model.row(0)["albumId"] == -1
    tidewater, glass = model.row(4), model.row(5)
    assert [(p["text"], p["off"]) for p in tidewater["parts"]] == [("2019", False)]
    assert [(p["text"], p["off"], p["tip"]) for p in glass["parts"]] == [
        ("2020", True, "Most of the album says 2019")]  # fmt: skip
    assert glass["where"] == "" and glass["link"] == ""
    # under the name, the album in its place, no link; a song on no album, its folder a link
    assert (model.row(1)["where"], model.row(1)["link"], model.row(1)["parts"]) == (
        "Glass Harbor", "", [])  # fmt: skip
    assert all(model.row(i)["playable"] for i in (1, 2, 4, 5)) and not model.row(0)["playable"]
    assert model.queue_from(4) == ([model.song_at(4)], "Needs attention")  # it alone, now
    assert model.queue_from(0) == ([], "Needs attention")
    fill(index, [{"path": "Loose/x.mp3", "title": "X", "artist": "lumen drift"},
                 {"path": "Loose/broken.mp3"}, {"path": "Loose/odd.mp3"}])  # fmt: skip
    broke = "UPDATE song SET error = 'not audio' WHERE path = 'Loose/broken.mp3'"
    index.write(lambda c: c.execute(broke)).result()
    odd = ("UPDATE song SET error = 'an M4A file', error_cause = ?, head_kind = 'm4a'"
           " WHERE path = 'Loose/odd.mp3'")  # fmt: skip
    index.write(lambda c: c.execute(odd, (misnamed.CAUSE,))).result()
    lib.reload()
    model.choose("all")
    rows = {model.row(i)["about"]: i for i in range(model.rowCount())
            if model.row(i)["type"] == "song"}  # fmt: skip
    loose = model.row(rows["Loose/x.mp3"])
    assert (loose["where"], loose["link"]) == ("Loose", "Loose/x.mp3")
    broken = model.row(rows["Loose/broken.mp3"])
    assert (broken["where"], broken["link"], broken["playable"]) == (
        "Loose", "Loose/broken.mp3", False)  # fmt: skip
    assert model.queue_from(rows["Loose/broken.mp3"]) == ([], "Needs attention")
    # a file that can't play: its ▶ faded, saying why (#156 item 6); one that plays says nothing
    assert broken["playNote"] == "Files that couldn't be read don't play"
    wrong = model.row(rows["Loose/odd.mp3"])
    assert not wrong["playable"]
    assert wrong["playNote"] == "Files with the wrong extension don't play until renamed"
    assert loose["playable"] and loose["playNote"] == ""
    # a song whose tags differ from its path: the tag's value, then the path's
    differs = """[["year", "differs", "2021", "2019"]]"""
    index.write(lambda c: c.execute("UPDATE song SET path_diff = ? WHERE path = 'LD/GH/01.flac'",
                                    (differs,))).result()  # fmt: skip
    lib.reload()
    model.choose("paths")
    (song,) = [model.row(i) for i in range(model.rowCount()) if model.row(i)["type"] == "song"]
    assert [p["text"] for p in song["parts"]] == ["2019 → 2021"] and song["where"] == ""
    # the QML: the folder a link drawn as Review…'s, the album's to its page, the ▶ and the
    # double click (read from the source: a test never reaches a tooltip)
    view = tree.qml("AttentionView.qml")
    link = view[view.index("id: where") : view.index("objectName: row.parts.length")]
    assert 'color: row.link !== "" ? Theme.accentHi : Theme.muted' in link
    assert "font.underline: whereHover.hovered" in link and "ToolTip.text: row.link" in link
    assert "view.library.showFile(row.link)" in link
    assert "gesturePolicy: TapHandler.ReleaseWithinBounds" in link  # the link's, not the row's
    album_link = tree.qml_item(view, "headingAlbum")
    assert "color: Theme.accentHi" in album_link and "underline: albumHover.hovered" in album_link
    assert 'ToolTip.text: qsTr("Go to this album")' in album_link
    assert "view.library.openAlbum(row.albumId)" in album_link
    # its ▶, a preview (R7.11): shown as the live ▶ is, and while its preview plays or is paused
    # partway; faded with its tooltip saying why on a file that can't play (PreviewButton.qml)
    play = tree.qml_item(view, "playAttentionSong")
    assert "visible: songHover.hovered || row.current || held" in play
    assert "playable: row.playable" in play and "note: row.playNote" in play
    assert "song: row.song" in play and 'key: "attention:" + row.index' in play
    button = tree.qml("PreviewButton.qml")
    assert "ToolTip.text: !button.playable ? button.note :" in button
    assert "opacity: button.playable ? 1 : 0.45" in button  # faded as a bar's action waiting
    assert "enabled: button.playable" in button
    assert 'Accessible.description: button.playable ? "" : button.note' in button
    assert "onDoubleTapped: if (view.problems !== null) view.problems.openRow(view.model," in view
    values = view[view.index('"attentionValues"') : view.index('objectName: "playAttentionSong"')]
    assert "color: modelData.off ? Theme.warn : Theme.cell" in values
    assert "border.color: modelData.off ? Theme.warn : Theme.border" in values


def test_a_search_keeps_the_headings_whose_words_it_finds(lib):
    """R2.7 on the page: the songs of the headings it keeps counted; one that finds none says
    so."""
    lib.show("attention")
    model = lib.property("attention")
    lib.setSearch("spelled")
    assert [t for kind, t in shown(model) if kind == "head"] == ["Artist spelled 2 ways"]
    assert model.property("coveredText") == "2 songs"
    lib.setSearch("zebra")
    assert lib.property("emptyText") == "No problems match “zebra”"
    assert model.property("coveredText") == ""
    lib.show("attention")  # anew: its search gone
    assert model.property("coveredText") == "2 songs"


def test_with_nothing_to_look_at_the_page_says_so_and_the_sidebar_shows_no_count(
    index, tmp_path, qapp
):
    fill(index, [{"path": "A/1.flac", "title": "One", "album": "A", "artist": "X",
                  "has_cover": True}])  # fmt: skip
    library = bridges.Library(str(tmp_path / "Music"), index, str(tmp_path), ThreadPoolExecutor)
    try:
        index.write(lambda c: c.execute("UPDATE album SET cover = 'A/1.flac'")).result()
        library.reload()
        library.show("attention")
        assert library.property("attentionCount") == "" and library.property("attentionTip") == ""
        assert library.property("emptyText") == "Nothing needs attention"
        assert library.property("viewCount") == ""
    finally:
        library.close()


def test_a_large_librarys_headings_come_from_the_search_thread(index, qapp, qtbot, monkeypatch):
    """A1.3: found off the GUI thread; until they come, the list shows what it had."""
    fill(index, SONGS)
    monkeypatch.setattr(attention_app, "SHORT", 1)
    model = AttentionModel(index.read)
    assert model.property("loading") and model.rowCount() == 0 and model.empty_text() == ""
    model.refresh()
    assert model.pending()
    qtbot.waitUntil(lambda: not model.pending(), timeout=WAIT)
    assert model.total() == 2 and not model.property("loading")
    model.refresh()
    model.refresh()  # the first's result, superseded, is passed by
    qtbot.waitUntil(lambda: not model.pending(), timeout=WAIT)
    assert model.total() == 2 and not model.filtered() and model.shown_search() == ""
    model.show_ratings({})
    model.wait()


def test_songs_are_selected_as_in_songs_and_a_song_under_two_headings_is_selected_in_both(lib):
    """Decision 7: a click, Ctrl-click, Shift-click and the checkbox, as in Songs; a song listed
    under two problems is selected under both; Ctrl+A every song of the headings shown."""
    model = lib.property("attention")
    changed = []
    model.selectionChanged.connect(lambda: changed.append(model.selected_songs()))
    tidewater, glass = model.song_at(1), model.song_at(2)
    model.click(1, False, False)
    assert [model.row(i)["type"] == "song" and model.data(model.index(i), role(model, "selected"))
            for i in range(6)] == [False, True, False, False, True, False]  # fmt: skip
    assert model.property("selectionText") == "1 song" and model.last_song() == tidewater
    model.click(5, False, True)  # Shift: the rows from the anchor to it
    assert model.selected_songs() == [tidewater, glass] and model.selected_count() == 2
    assert model.last_song() == glass
    model.click(4, True, False)  # Ctrl on Tidewater, selected: away under both headings
    assert model.selected_songs() == [glass]
    model.toggle(1)  # its checkbox: back
    assert model.selected_songs() == [tidewater, glass]
    model.click(0, False, False)  # a heading: nothing
    model.clearSelection()
    assert model.selected_songs() == [] and model.last_song() is None
    model.selectAll()
    assert model.selected_songs() == [tidewater, glass]
    model.choose("suggestions")  # another chip: a song it lists stays selected there
    assert model.selected_songs() == [tidewater, glass]  # Glass Harbor has no cover
    model.choose("ignored")
    assert model.selected_songs() == [] and changed[-1] == []
    assert model.queue_from_selection() == ([], "Needs attention")


def test_a_songs_row_answers_the_song_menu_as_a_song_lists_rows_do(lib):
    """R2.8, the owner (Dec 4): a song's row opens the right-click menu Songs' rows have (and the
    Menu key on the current row): its song, or the selection when it is in it, wherever it is
    listed; its path (Show in folder), its album (Album art…), whether the Problems panel has
    something to show of it (Problems), and the tools' own reading of a row (Edit tags, New
    playlist)."""
    from musikata.edittags import target_at
    from musikata.playlists import songs_of

    model = lib.property("attention")
    tidewater, glass = model.song_at(1), model.song_at(2)
    assert model.songs_at(1) == [tidewater] and not model.is_selected(1)
    assert model.songs_at(0) == [] and model.songs_at(99) == [] and not model.is_selected(0)
    assert model.path_at(1) == "LD/GH/01.flac" and model.path_at(0) is None
    assert model.problemsAt(2) and model.problemsAt(1) and not model.problemsAt(0)
    assert model.albumAt(1) == model.albumAt(2) >= 0 and model.albumAt(0) == -1
    assert model.currentRow() == -1
    model.click(1, False, False)
    model.click(2, True, False)
    assert model.currentRow() == 2
    assert model.songs_at(4) == [tidewater, glass] and model.is_selected(5)  # wherever listed
    assert target_at(model, 4) == ([tidewater, glass], "2 songs")
    assert songs_of(model, 5) == [tidewater, glass] and songs_of(model) == []
    model.clearSelection()
    assert target_at(model, 5) == ([glass], "1 song")


def test_the_pages_song_rows_open_the_song_menu_with_its_tools(lib):
    """R2.8: the page gives its rows the songs' right-click menu (SongMenu.qml), a right click or
    the Menu key opening it, with Problems, Edit tags, Infer…, Album art…, Organize…, Show in
    folder, Move to trash and the playlists; read from the source, as a test never reaches a
    menu."""
    view = tree.qml("AttentionView.qml")
    menu = view[view.index("SongMenu {") :]
    menu = menu[: menu.index("}")]
    for wired in ("problems: view.problems", "player: view.player", "edit: view.edit",
                  "infer: view.infer", "art: view.art", "organize: view.organize",
                  "reveal: view.attention", "removing: view.removing",
                  "playlists: view.playlists", "playlistList: view.library.playlists",
                  "writeNote: view.library.writeNote"):  # fmt: skip
        assert wired in menu, wired
    assert "acceptedButtons: Qt.RightButton" in view
    assert "songMenu.openFor(view.model, row.index)" in view
    assert "Theme.menuKey(event)" in view and "view.model.currentRow()" in view
    main = tree.qml("Main.qml")
    page = main[main.index("AttentionView {") :]
    page = page[: page.index("}")]
    for wired in ("problems: win.problems", "edit: win.edit", "infer: win.infer", "art: win.art",
                  "organize: win.organize", "playlists: win.playlists"):  # fmt: skip
        assert wired in page, wired


def role(model, name):
    return {bytes(v).decode(): k for k, v in model.roleNames().items()}[name]


def test_the_keys_move_and_select_the_songs_rows_and_ctrl_a_takes_every_song_listed(lib):
    """R6.9 on the page: ↓ the next song's row (headings passed by), Shift extends, Ctrl+A every
    song of the headings shown, the rest of a long one's too, Esc clears; another key isn't its."""
    model = lib.property("attention")
    down, esc = int(Qt.Key.Key_Down), int(Qt.Key.Key_Escape)
    ctrl, shift = (
        int(Qt.KeyboardModifier.ControlModifier.value),
        int(Qt.KeyboardModifier.ShiftModifier.value),
    )
    assert model.press(down, 0, 5) == 1 and model.selected_songs() == [model.song_at(1)]
    assert model.press(down, shift, 5) == 2 and len(model.selected_songs()) == 2
    assert model.press(down, 0, 5) == 4  # the next heading's first song
    assert model.data(model.index(4), role(model, "current"))
    assert model.press(esc, 0, 5) == -1 and model.selected_songs() == []
    assert model.press(int(Qt.Key.Key_A), ctrl, 5) == -1 and model.selected_count() == 2
    assert model.press(int(Qt.Key.Key_F5), 0, 5) == -2


def test_and_n_more_lists_the_rest_in_place_and_ctrl_a_takes_them_unseen(index, qapp):
    """Decision 7: a name spelled two ways on many songs shows one song a spelling, then "…and N
    more", which lists the rest in its place; Ctrl+A selects them before they are listed."""
    fill(index, [{"path": f"A/{n:02}.flac", "title": f"Song {n}", "album": "A",
                  "artist": "lumen drift" if n == 3 else "Lumen Drift"}
                 for n in range(9)])  # fmt: skip
    model = AttentionModel(index.read)
    model.refresh()
    model.choose("names")
    assert shown(model) == [("head", "Artist spelled 2 ways"), ("song", "Song 0"),
                            ("song", "Song 3"), ("more", "…and 7 more")]  # fmt: skip
    assert model.row(3)["last"] and not model.row(2)["last"]
    model.selectAll()
    assert model.selected_count() == 9  # every song of the heading, listed or not
    inserted = []
    model.rowsInserted.connect(lambda _p, first, last: inserted.append((first, last)))
    model.expand(3)
    assert inserted == [(3, 9)] and model.rowCount() == 10
    assert [model.row(i)["title"] for i in range(3, 10)] == [f"Song {n}" for n in
                                                             (1, 2, 4, 5, 6, 7, 8)]  # fmt: skip
    assert model.row(9)["last"] and not model.row(2)["last"]
    assert all(model.data(model.index(i), role(model, "selected")) for i in range(1, 10))
    model.expand(0)  # not a "more" row: nothing
    model.refresh()  # found again: still listed whole
    assert model.rowCount() == 10


@pytest.mark.speed
def test_a_heading_over_thousands_of_songs_reads_only_the_rows_it_shows(index, qapp, qtbot):
    """The page lists thousands of songs under a big name problem without slowing: a song's title,
    artist and album are read as its row is shown, a page of rows at a time, never the
    heading's every song."""
    fill(index, [{"path": f"A/{n:05}.flac", "title": f"Song {n}", "album": f"Album {n // 12}",
                  "artist": "lumen drift" if n % 3 else "Lumen Drift"}
                 for n in range(3000)])  # fmt: skip
    model = AttentionModel(index.read)
    model.refresh()
    qtbot.waitUntil(lambda: not model.pending(), timeout=WAIT)  # found on the search thread
    model.choose("names")
    start = time.perf_counter()
    model.expand(3)
    assert model.rowCount() == 3001
    model.row(2000)
    took = time.perf_counter() - start
    assert len(model._songs) <= attention_app.PAGE
    assert model.row(2000)["title"] == "Song " + str(model.song_at(2000) - 1)
    assert took < 0.1, took


# ---------- the actions ----------


class Tools(QObject):
    """The Edit tags panel, Album art, the genres' merge, the names' merge, Infer…, Identify…,
    Fix encoding… and Find covers…, as the actions call them: what each was asked, in order."""

    def __init__(self):
        super().__init__()
        self.asked = []

    @Slot(int, QObject)
    def editAlbum(self, album, model):  # noqa: N802
        self.asked.append(("edit", album, model))

    def edit_songs(self, ids):
        self.asked.append(("edit songs", list(ids)))

    @Slot(int)
    def openAlbum(self, album):  # noqa: N802
        self.asked.append(("art", album))

    def openSongs(self, ids, title):  # noqa: N802
        self.asked.append(("art songs", list(ids), title))

    def merge_names(self, names):
        self.asked.append(("genres", names))

    def open(self, entry):
        if isinstance(entry, list):
            self.asked.append(("covers", [e.title for e in entry]))
        else:
            self.asked.append(("names", entry.names))

    def open_songs(self, ids):
        self.asked.append(("songs", list(ids)))

    def open_entries(self, entries):
        self.asked.append(("identify", [e.about for e in entries]))


@pytest.fixture
def root(tmp_path, index):
    """A root with a song that couldn't be read and one album with no cover, scanned."""
    music = tmp_path / "Music"
    (music / ".musikata").mkdir(parents=True)
    (music / "MO").mkdir()
    (music / "MO" / "broken.mp3").write_bytes(b"not an mp3")
    wav(music / "MO" / "K" / "01.wav", 1, "Kindling")
    with ThreadPoolExecutor(1) as pool:
        scanner.scan(str(music), index, pool, hold=False)
    fill(index, SONGS[:2])
    return str(music)


def make(root, index, clock=None, **kw):
    model = AttentionModel(index.read)
    tools = Tools()
    runs, folders = [], []
    defaults = dict(edit=tools, art=tools, genres=tools, names=tools, watching=False,
                    executor=ThreadPoolExecutor(1), reveal=lambda p: ["show", p],
                    run=lambda c: runs.append(c) or c[1].endswith(".mp3"),
                    open_folder=folders.append)  # fmt: skip
    needs = Attention(root, index, model, clock or FakeClock(NOW), **{**defaults, **kw})
    needs.tools_, needs.runs_, needs.folders_ = tools, runs, folders
    model.refresh()
    return needs, model


def row_of(model, kind):
    """The row of the first heading of `kind`, its chip chosen."""
    model.choose(headings.chip_of(kind))
    return next(i for i in range(model.rowCount())
                if model.row(i)["type"] == "head" and model.entry_at(i).kind == kind)  # fmt: skip


def test_show_in_file_manager_on_a_folders_row_shows_its_folder_or_file(root, index, qtbot):
    """R2.9.6: the right-click menu of a folder or file in Folders, with Show in folder."""

    class Rows(QObject):
        def path_at(self, row):
            return ["MO/K", "MO/K/01.wav"][row] if row < 2 else None

    needs, _model = make(root, index)
    try:
        needs.showRow(Rows(), 0)
        needs.showRow(Rows(), 1)
        needs.showRow(Rows(), 5)  # no such row: nothing
        qtbot.waitUntil(lambda: len(needs.runs_) == 2, timeout=WAIT)
        assert needs.runs_ == [["show", os.path.join(root, "MO", "K")],
                               ["show", os.path.join(root, "MO", "K", "01.wav")]]  # fmt: skip
    finally:
        needs.close()


def test_show_in_folder_on_a_songs_row_of_the_page_shows_its_file(root, index, qtbot):
    """R2.8: a song's row's right-click menu's Show in folder (SongMenu's reveal, Needs
    attention's own bridge) shows that song's file; a heading's row has none."""
    needs, model = make(root, index)
    try:
        row = row_of(model, "unreadable") + 1
        needs.showRow(model, row)
        needs.showRow(model, row - 1)  # the heading: nothing
        qtbot.waitUntil(lambda: needs.runs_ != [], timeout=WAIT)
        assert needs.runs_ == [["show", os.path.join(root, "MO", "broken.mp3")]]
    finally:
        needs.close()


def test_each_action_reaches_the_tool_that_fixes_its_entry(root, index, qtbot):
    """R2.8: Edit tags and Album art on the album, Merge on the genres' or the names' merge, Show
    in folder through the file manager, its folder opened when that fails."""
    needs, model = make(root, index)
    try:
        differs = row_of(model, "album-differs")
        album = model.entry_at(differs).album
        needs.act(differs, "edit")
        needs.act(differs, "art")
        needs.act(row_of(model, "names-artist"), "merge")
        needs.act(row_of(model, "unreadable"), "folder")
        needs.act(row_of(model, "unreadable"), "retry")  # none given: nothing
        needs.act(-1, "edit")  # no heading there: nothing
        assert needs.tools_.asked == [("edit", album, None), ("art", album),
                                      ("names", ("Lumen Drift", "lumen drift"))]  # fmt: skip
        qtbot.waitUntil(lambda: needs.runs_ != [], timeout=WAIT)
        assert needs.runs_ == [["show", os.path.join(root, "MO", "broken.mp3")]]
        needs.show_in_folder(os.path.join(root, "MO", "K", "01.wav"))  # the run fails: its folder
        qtbot.waitUntil(lambda: needs.folders_ != [], timeout=WAIT)
        assert needs.folders_ == [os.path.join(root, "MO", "K")]
        with pytest.raises(ValueError, match="no such action"):
            needs.act(differs, "trash")  # the page's QML asks Move to trash itself
        fill(index, [{"path": "X/1.flac", "title": "x", "genres": ("soul",)},
                     {"path": "X/2.flac", "title": "y", "genres": ("Soul",)},
                     {"path": "X/3.flac", "title": "z", "genres": ("Soul",)}])  # fmt: skip
        model.refresh()
        needs.act(row_of(model, "names-genre"), "merge")
        assert needs.tools_.asked[-1] == ("genres", ["Soul", "soul"])
    finally:
        needs.close()


def test_find_covers_for_a_selection_opens_on_its_albums_lacking_a_cover(root, index, qtbot):
    """Decision 7: "Find covers online for all" is now Suggestions, Ctrl+A, Find covers…; an
    album's own, from its heading or the Problems panel (R2.8.1), on it alone."""
    tools = Tools()
    needs, model = make(root, index, online=tools)
    try:
        model.choose("suggestions")
        model.selectAll()
        assert "covers" in [a["action"] for a in model.property("barActions")]
        needs.actSelection("covers")
        listed = [e.title for e in model.entries_of(attention.COVER_NONE, attention.COVER_SMALL)]
        assert tools.asked == [("covers", listed)] and listed == ["Glass Harbor"]
        needs.act(row_of(model, "cover-none"), "online")  # a heading's own: its album alone
        assert len(tools.asked[1][1]) == 1
    finally:
        needs.close()


def test_the_selection_bars_actions_reach_their_tools_on_the_songs_selected(root, index, qtbot):
    """Decision 7: Infer…, Edit tags, Album art… on the songs that can be read; Retry on the
    files that couldn't be; Play on those that can, from the first; an action not its, refused."""
    retried = []
    tools = Tools()
    needs, model = make(root, index, infer=tools, retry=retried.append)
    try:
        model.choose("all")
        model.selectAll()
        songs = model.selected_songs()
        broken = next(s for s in songs if s in model._page.unreadable)
        readable = [s for s in songs if s != broken]
        assert [a["action"] for a in model.property("barActions")] == [
            "infer", "edit", "art", "covers", "retry"]  # fmt: skip
        assert model.property("playNote") == "" and model.queue_from_selection()[0] == readable
        for action in ("infer", "edit", "art", "retry", "fix"):
            needs.actSelection(action)
        assert tools.asked == [("songs", readable)]
        assert needs.tools_.asked == [("edit songs", readable), ("art songs", readable, "")]
        assert retried == ["MO/broken.mp3"]
        with pytest.raises(ValueError, match="no such action"):
            needs.actSelection("dance")
        model.clearSelection()
        model.click(row_of(model, "unreadable") + 1, False, False)
        assert model.property("playNote") == "Files that couldn't be read don't play"
        assert needs.paths_of([]) == []
    finally:
        needs.close()


def test_an_album_headings_look_up_opens_on_its_album(root, index, qtbot):
    """R2.8, R16.5: an album whose songs differ has Look up…, which writes nothing itself, so a
    read-only root leaves it be."""

    class Lookup:
        def __init__(self):
            self.opened = []

        def open(self, entry):
            self.opened.append(entry.album)

    lookup = Lookup()
    needs, model = make(root, index, lookup=lookup)
    try:
        row = row_of(model, "album-differs")
        action = next(a for a in model.row(row)["actions"] if a["name"] == "lookup")
        assert (action["label"], action["writes"]) == ("Look up…", False)
        needs.act(row, "lookup")
        assert lookup.opened == [model.entry_at(row).album]
    finally:
        needs.close()
    bare, _model = make(root, index)  # without the dialog: nothing, never an error
    try:
        bare.act(row_of(_model, "album-differs"), "lookup")
    finally:
        bare.close()


def test_identify_by_sound_opens_on_a_headings_file_or_a_selection_and_waits_for_the_key(
    root, index, qtbot, monkeypatch
):
    """R2.8, R16.6: a file whose tags and path say nothing has Identify…, as a selection of them
    has, which writes nothing itself; faded and doing nothing in a build whose AcoustID key is
    emptied (A7.3)."""
    from musikata_core.online import acoustid, identify

    own = acoustid.APPLICATION_KEY
    assert own  # MusiKata's
    monkeypatch.setattr(acoustid, "APPLICATION_KEY", "")
    fill(index, [{"path": "In/track01.flac"}, {"path": "In/Track 02.flac", "title": "Track 2"},
                 {"path": "In/03.flac", "artist": "Unknown Artist"}])  # fmt: skip
    found = Tools()
    needs, model = make(root, index, identify=found)
    try:
        row = row_of(model, attention.UNNAMED)
        action = model.row(row)["actions"][0]
        assert (action["name"], action["writes"], action["later"]) == (
            "identify", False, identify.NO_KEY)  # fmt: skip
        needs.act(row, "identify")  # faded: nothing
        model.selectAll()
        bar = [a for a in model.property("barActions") if a["action"] == "identify"]
        assert bar[0]["later"] == identify.NO_KEY
        needs.actSelection("identify")
        assert found.asked == []
        monkeypatch.setattr(acoustid, "APPLICATION_KEY", own)
        model.refresh()
        row = row_of(model, attention.UNNAMED)
        assert model.row(row)["actions"][0]["later"] == ""
        needs.act(row, "identify")
        # the kind's heading: every file whose tags and path say nothing (headings.SINGLES)
        assert found.asked == [("identify", [e.about for e in model.heading_at(row).every])]
        assert len(found.asked[0][1]) == 3
        model.selectAll()
        needs.actSelection("identify")
        assert found.asked[-1] == ("songs", model.selected_songs()) and len(found.asked[-1][1]) == 3
    finally:
        needs.close()


def test_ignore_keeps_the_entry_dismissed_in_ignored_json_until_its_file_changes(
    root, index, qtbot
):
    """R2.8, A2.8: the dismissal is written into the root's ignored.json and the index; the
    heading goes to Ignored; a change to the file brings it back."""
    needs, model = make(root, index)
    try:
        before = model.total()
        row = row_of(model, "unreadable")
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(row, "ignore")
        assert model.total() == before - 1
        assert not any(model.entry_at(i) and model.entry_at(i).kind == "unreadable"
                       for i in range(model.rowCount()))  # fmt: skip
        model.choose("ignored")
        assert model.row(0)["title"] == "Couldn't be read" and model.row(0)["ignored"]
        with open(rootfiles.ignored_of(root), encoding="utf-8") as f:
            doc = json.load(f)
        assert [(e["kind"], e["about"], e["changed"]) for e in doc["entries"]] == [
            ("unreadable", "MO/broken.mp3", "2026-11-26T21:00:00Z")
        ]
        # the file changed (a scan reads its new modification time): the entry comes back
        index.write(lambda c: c.execute(
            "UPDATE song SET mtime_ns = mtime_ns + 1000000000 WHERE path = 'MO/broken.mp3'"
        )).result()  # fmt: skip
        model.refresh()
        assert model.total() == before
    finally:
        needs.close()


def test_restore_brings_an_ignored_problem_and_its_marks_back_everywhere(root, index, qtbot):
    """Decision 7: Restore on an ignored problem shows it again, its marks too: a newer dismissal
    that dismisses nothing, written into ignored.json, so every computer sharing the root sees it
    back."""
    later = FakeClock(NOW)
    needs, model = make(root, index, clock=later)
    surveys = []
    model.surveyed.connect(surveys.append)
    try:
        before = model.total()
        row = row_of(model, "names-artist")
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(row, "ignore")
        assert model.total() == before - 1
        model.choose("ignored")
        assert [a["name"] for a in model.row(0)["actions"]] == ["restore"]
        later.advance(seconds=60)
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(0, "restore")
        assert model.total() == before and model.rowCount() == 0
        song = model.entries_of(attention.NAMES_ARTIST)[0]
        assert surveys[-1].entries.count(song) == 1  # the marks' survey has it again
        with open(rootfiles.ignored_of(root), encoding="utf-8") as f:
            doc = json.load(f)
        assert [(e["kind"], e["modified"], e["changed"]) for e in doc["entries"]] == [
            ("names-artist", 0.0, "2026-11-26T21:01:00Z")
        ]
    finally:
        needs.close()


def test_a_dismissal_where_musikata_cant_be_written_is_kept_in_the_index(root, index, qtbot):
    """R1.5.2: the index only, the log says so."""
    shutil.rmtree(os.path.join(root, ".musikata"))
    needs, model = make(root, index)
    try:
        before = model.total()
        row = row_of(model, "album-differs")
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(row, "ignore")
        assert model.total() == before - 1 and rootfiles.dismissals(index.read())
    finally:
        needs.close()


def test_a_dismissal_that_cant_be_kept_says_why(root, index, qtbot):
    """A2.10: a newer MusiKata's ignored.json is never written: the entry stays, and why shows."""
    with open(rootfiles.ignored_of(root), "w", encoding="utf-8") as f:
        json.dump({"format": 2, "entries": []}, f)
    h = history_of(root, index)
    needs, model = make(root, index, history=h)
    try:
        before = model.total()
        row = row_of(model, "album-differs")
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            needs.act(row, "ignore")
        assert h.property("message")["text"].startswith("It wasn't ignored: the music folder's")
        assert model.total() == before
    finally:
        needs.close()
        h.close()


@pytest.mark.slow
def test_ignored_json_is_read_at_start_and_again_when_another_computer_changes_it(
    root, index, qtbot
):
    """A2.8: another computer's dismissals are read into the index at start, and again once the
    watcher sees the file change."""

    def another(entries):
        with open(rootfiles.ignored_of(root), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "entries": entries}, f)

    another([{"kind": "album-differs", "about": "LD/GH", "changed": "2026-11-26T10:00:00Z"}])
    needs, model = make(root, index, watching=True, clock=SystemClock())
    try:
        before = model.total()
        needs.start()
        qtbot.waitUntil(lambda: model.total() == before - 1, timeout=WAIT)
        qtbot.waitUntil(lambda: "" in needs._watcher.known(), timeout=WAIT)
        another([{"kind": "album-differs", "about": "LD/GH", "changed": "2026-11-26T10:00:00Z"},
                 {"kind": "unreadable", "about": "MO/broken.mp3", "changed": T2}])  # fmt: skip
        qtbot.waitUntil(lambda: model.total() == before - 2, timeout=WAIT)
    finally:
        needs.close()


T2 = "2026-11-26T11:00:00Z"


def test_the_tour_chooses_a_chip_and_selects_songs(root, index):
    needs, model = make(root, index)
    rows = []
    model.revealRow.connect(rows.append)
    try:
        needs.go({"view": "attention", "attention": "names", "pick": ["LD/GH/02.flac", "x"]})
        assert model.property("chip") == "names"
        assert [model.row(i)["title"] for i in range(model.rowCount())
                if model.data(model.index(i), role(model, "selected"))] == ["Glass"]  # fmt: skip
        assert rows == [2]
        assert model.data(model.index(2), role(model, "current"))  # its ▶ shown, as L09 draws it
        needs.go({"view": "albums"})
        assert model.property("chip") == "names"
        model.select_songs([])
        assert rows[-1] == -1
    finally:
        needs.close()


# ---------- Merge for an artist's or an album's names ----------


@pytest.fixture
def named(tmp_path):
    """Three WAVs of Glass Harbor, one with its artist and album spelled in lower case, scanned:
    (root, index, paths)."""
    import mutagen.id3
    import mutagen.wave

    music = tmp_path / "Music"
    (music / ".musikata").mkdir(parents=True)
    paths = []
    for n, (artist, album) in enumerate((("Lumen Drift", "Glass Harbor"),
                                         ("lumen drift", "glass harbor"),
                                         ("Lumen Drift", "Glass Harbor")), 1):  # fmt: skip
        path = music / "LD" / f"{n:02d}.wav"
        wav(path, n, f"Song {n}")
        f = mutagen.wave.WAVE(str(path))
        f.tags.add(mutagen.id3.TPE1(encoding=3, text=artist))
        f.tags.add(mutagen.id3.TALB(encoding=3, text=album))
        f.save()
        paths.append(str(path))
    index = db.Index(str(tmp_path / "musikata.db"))
    with ThreadPoolExecutor(1) as pool:
        scanner.scan(str(music), index, pool, hold=False)
    yield str(music), index, paths
    index.close()


def merger(music, index, write=None, available=lambda: True):
    h = history_of(music, index)

    def save_rows(written):
        index.write(lambda c: scanner.wrote(c, music, list(written))).result()

    def write_file(job):
        return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)

    m = NameMerge(music, index.read, write or write_file, h, saved=save_rows,
                  executor=ThreadPoolExecutor(1), available=available)  # fmt: skip
    m.history_ = h
    return m


def entry(index, kind):
    return next(e for e in attention.find(index.read()) if e.kind == kind)


def read_artists(paths):
    return [tags.read(p)[0].artist for p in paths]


def test_merge_shows_the_names_preview_saves_it_as_one_entry_and_undo_puts_back(named, qtbot):
    """R2.8's Merge for an artist's names: the most used chosen, the files that change previewed,
    saved through the batch, one entry in the change history, Undo putting them back (R4.9)."""
    music, index, paths = named
    m = merger(music, index)
    try:
        m.open(entry(index, "names-artist"))
        qtbot.waitUntil(lambda: m.property("footer") != "Reading the songs…", timeout=WAIT)
        assert m.property("opened") and m.property("tool") == "merge"
        assert m.property("title") == "Merge into one artist"
        assert "artist and album artist is Lumen Drift or lumen drift" in m.property("about")
        assert [(f["name"], f["chosen"]) for f in m.property("options")["fields"]] == [
            ("Lumen Drift", True), ("lumen drift", False)
        ]  # fmt: skip
        assert m.property("count") == 3 and m.property("saveLabel") == "Save 1 file"
        assert m.property("saveLater") == "" and m.property("problem") == ""
        h = m.history_
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            m.save()
        assert not m.property("opened")
        assert read_artists(paths) == ["Lumen Drift"] * 3
        sql = "SELECT action, description FROM change"
        qtbot.waitUntil(lambda: index.read().execute(sql).fetchall() != [], timeout=WAIT)
        assert index.read().execute(sql).fetchall() == [
            ("names", "Artist lumen drift merged into Lumen Drift on 1 song")
        ]
        assert not any(e.kind == "names-artist" for e in attention.find(index.read()))
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoMessage()
        qtbot.waitUntil(lambda: read_artists(paths)[1] == "lumen drift", timeout=WAIT)
    finally:
        m.shut()
        m.history_.close()


def test_the_name_kept_can_be_another_spelling_and_an_album_merges_as_an_album(named, qtbot):
    music, index, paths = named
    m = merger(music, index)
    try:
        album = entry(index, "names-album")
        m.open(album)
        qtbot.waitUntil(lambda: m.property("footer") != "Reading the songs…", timeout=WAIT)
        assert m.property("title") == "Merge into one album"
        m.toggleField("glass harbor")
        m.setOption("into", "Not one of them")  # only a spelling of the entry's
        assert [f["chosen"] for f in m.property("options")["fields"]] == [False, True]
        assert m.property("saveLabel") == "Save 2 files"
        assert m.description_of(2) == "Album Glass Harbor merged into glass harbor on 2 songs"
        with pytest.raises(ValueError, match="no such option"):
            m.setOption("field", "x")
        m.close()
        assert not m.property("opened") and m.property("options") == {}
        assert m.property("title") == "" and m.property("about") == ""
        m.open(Entry("names-genre", "x"))
        assert not m.property("opened")  # a genre's names are the genres' merge
    finally:
        m.shut()
        m.history_.close()


def test_files_that_fail_are_named_with_why_and_retry_saves_them(named, qtbot):
    music, index, paths = named
    failing = {"on": True}

    def write(job):
        if failing["on"]:
            raise tags.WriteError(job.path, "it's read-only")
        return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)

    m = merger(music, index, write=write)
    try:
        m.open(entry(index, "names-artist"))
        qtbot.waitUntil(lambda: m.property("footer") != "Reading the songs…", timeout=WAIT)
        with qtbot.waitSignal(m.changed, timeout=WAIT, check_params_cb=lambda: not m.property(
                "saving")):  # fmt: skip
            m.save()
        qtbot.waitUntil(lambda: m.property("problem") != "", timeout=WAIT)
        assert m.property("problem") == "1 file wasn't saved: 02.wav it's read-only"
        assert m.property("saveLabel") == "Retry 1 file" and m.property("saveLater") == ""
        failing["on"] = False
        m.save()
        qtbot.waitUntil(lambda: not m.property("opened"), timeout=WAIT)
        assert read_artists(paths) == ["Lumen Drift"] * 3
    finally:
        m.shut()
        m.history_.close()


def test_a_save_shows_its_progress_and_waits_for_the_root(named, qtbot):
    music, index, _paths = named
    there = {"on": False}
    m = merger(music, index, available=lambda: there["on"])
    try:
        m.open(entry(index, "names-artist"))
        qtbot.waitUntil(lambda: m.property("footer") != "Reading the songs…", timeout=WAIT)
        m.save()  # the root isn't there: nothing starts
        assert not m.property("saving")
        m._on_progress(1, 3, "")
        assert "Saving" not in m.property("footer")  # no save going on: what it would save
        there["on"] = True
        m.save()
        assert m.property("saving") and m.property("saveLater") == "A save is going on"
        assert m.property("footer").startswith("Saving")
        m.close()  # while saving: the save stops before its next file
        qtbot.waitUntil(lambda: not m.property("saving"), timeout=WAIT)
    finally:
        m.shut()
        m.history_.close()


# ---------- in the window ----------


@pytest.fixture
def shell(named, tmp_path, qapp, qtbot):
    """MusiKata over the three songs and a file that can't be read, scanned."""
    music, index, _paths = named
    index.close()
    (tmp_path / "Music" / "broken.mp3").write_bytes(b"not an mp3")
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(music, env, FakeClock(datetime.now(UTC) - timedelta(minutes=1)),
                 lambda: ThreadPoolExecutor(1))  # fmt: skip
    s.library.rescan()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT * 3)
    s.window.show()
    yield s
    s.close()


def find(shell, name):
    return tree.named(shell.window.contentItem(), name, visible=True)


def click(shell, item):
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


def settled(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)
    shell.window.grabWindow()


@pytest.mark.slow
def test_needs_attention_loads_from_the_sidebar_and_its_merge_opens_with_no_qml_warning(
    shell, qtbot, qtlog
):
    """L09 in the window: the sidebar's Needs attention with its count, the chips, the headings
    with their icon buttons and songs, a song selected and the selection bar over it, a heading's
    Merge… opening the preview over the window; every text in its box."""
    lib = shell.library
    qtbot.waitUntil(lambda: lib.property("attentionCount") != "", timeout=WAIT)
    side = find(shell, "side-attention")
    assert len(side) == 1 and find(shell, "sideBadge")
    click(shell, side[0])
    assert lib.property("view") == "attention"
    shell.attention.go({"view": "attention", "attention": "names"})
    settled(shell, qtbot)
    assert find(shell, "attentionChip-names") and find(shell, "headingAction-merge")
    assert find(shell, "headingAction-ignore") and find(shell, "attentionSong")
    click(shell, find(shell, "attentionSong")[0])
    qtbot.waitUntil(lambda: bool(find(shell, "attentionSelectionBar")), timeout=WAIT)
    settled(shell, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []
    click(shell, find(shell, "headingAction-merge")[0])
    qtbot.waitUntil(lambda: bool(find(shell, "toolDialog")), timeout=WAIT)
    qtbot.waitUntil(lambda: shell.names.property("saveLater") == "", timeout=WAIT)
    settled(shell, qtbot)
    assert layout.faults(shell.window) == []
    shell.names.close()
    shell.attention.go({"view": "attention", "attention": "unreadable"})
    settled(shell, qtbot)
    assert find(shell, "headingAction-retry") and find(shell, "headingAction-ignore")
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []


@pytest.mark.slow
def test_the_chips_stay_on_one_line_scrolled_across_the_songs_count_outside_at_the_end(
    shell, qtbot, qtlog
):
    """R2.8, #156 item 3: at 200 % the chips don't fit; they stay on one line, a Flickable across
    as Albums' genre chips are, clipped, the sideways wheel scrolling them to Ignored, while the
    songs count stays at the bar's right end, outside what scrolls; no text drawn wrongly."""
    shell.zoom.set_text_size(200)
    qtbot.waitUntil(lambda: shell.window.contentItem().width() == pytest.approx(1280 / 2),
                    timeout=WAIT)  # fmt: skip
    shell.library.show("attention")
    shell.attention.go({"view": "attention", "attention": "all"})
    settled(shell, qtbot)
    (chips,) = tree.named(shell.window.contentItem(), "attentionChips")
    (covered,) = find(shell, "attentionCovered")
    assert chips.property("clip") and chips.property("contentWidth") > chips.width()
    each = [i for i in tree.walk(chips) if i.objectName().startswith("attentionChip-")]
    assert len(each) == len(shell.library.property("attention").property("chips"))
    assert len({round(c.mapToScene(QPointF(0, 0)).y()) for c in each}) == 1  # one line
    end = chips.mapToScene(QPointF(chips.width(), 0)).x()
    covered_x = covered.mapToScene(QPointF(0, 0)).x()
    assert covered_x >= end and covered.parentItem() is chips.parentItem()  # outside the scroll
    at = chips.mapToScene(QPointF(chips.width() / 2, chips.height() / 2))
    most = chips.property("contentWidth") - chips.width()
    for n in range(40):  # a touchpad's sideways scroll, a notch at a time, to the end
        before = chips.property("contentX")
        if before == pytest.approx(most):
            break
        event = QWheelEvent(at, shell.window.mapToGlobal(at), QPoint(0, 0), QPoint(-120, 0),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)  # fmt: skip
        event.setTimestamp(1000 * (n + 1))  # apart, so each notch is its own
        QGuiApplication.sendEvent(shell.window, event)
        qtbot.waitUntil(lambda b=before: chips.property("contentX") > b, timeout=WAIT)
        qtbot.waitUntil(lambda: not chips.property("moving"), timeout=WAIT)
    assert chips.property("contentX") == pytest.approx(most)
    assert covered.mapToScene(QPointF(0, 0)).x() == pytest.approx(covered_x)  # it stays put
    settled(shell, qtbot)
    assert layout.faults(shell.window) == []  # what is scrolled out of view isn't a fault

    def shown(name):  # the chips laid out, and the chip `name` whole in their view
        (c,) = [i for i in tree.walk(chips) if i.objectName() == f"attentionChip-{name}"]
        (last,) = [i for i in tree.walk(chips) if i.objectName() == "attentionChip-ignored"]
        if last.mapToItem(chips.property("contentItem"), QPointF(0, 0)).x() <= 0:
            return False  # made anew as a chip is chosen, not laid out yet
        left = c.mapToItem(chips, QPointF(0, 0)).x()
        return left >= -0.5 and left + c.width() <= chips.width() + 0.5

    # a chip chosen elsewhere (Back, a link, the tour) is scrolled into view
    assert not shown("all")
    shell.attention.go({"view": "attention", "attention": "copies"})
    qtbot.waitUntil(lambda: shown("copies"), timeout=WAIT)
    shell.attention.go({"view": "attention", "attention": "ignored"})
    qtbot.waitUntil(lambda: shown("ignored"), timeout=WAIT)  # the last: scrolled to the end
    assert chips.property("contentX") == pytest.approx(
        chips.property("contentWidth") - chips.width())  # fmt: skip
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_thousands_of_songs_under_one_heading_make_only_the_rows_in_view(
    named, tmp_path, qapp, qtbot
):
    """The page with a name spelled two ways on 5,000 songs, listed whole: the ListView makes a
    row only as it scrolls into view, so the window holds a screenful of songs' rows, not 5,000,
    and the page has read a page of their titles, not 5,000."""
    music, index, _paths = named
    index.close()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(music, env, FakeClock(datetime.now(UTC) - timedelta(minutes=1)),
                 lambda: ThreadPoolExecutor(1))  # fmt: skip
    try:
        s.window.show()
        lib = s.library
        lib.rescan()
        qtbot.waitUntil(lambda: not lib.scanning, timeout=WAIT * 3)
        fill(s.index, [{"path": f"Many/{n:05}.flac", "title": f"Song {n}", "album": "Many",
                        "artist": "lumen drift" if n % 2 else "Lumen Drift"}
                       for n in range(5000)])  # fmt: skip
        lib.reload()
        lib.show("attention")
        s.attention.go({"view": "attention", "attention": "names"})
        model = lib.property("attention")
        qtbot.waitUntil(lambda: not model.pending() and model.rowCount() > 0, timeout=WAIT)
        more = next(i for i in range(model.rowCount()) if model.row(i)["type"] == "more")
        model.expand(more)
        assert model.rowCount() > 5000
        settled(s, qtbot)
        made = tree.named(s.window.contentItem(), "attentionSong", visible=True)
        assert 0 < len(made) < 60, len(made)
        assert len(model._songs) <= 2 * attention_app.PAGE
    finally:
        s.close()


def test_a_kinds_heading_retries_ignores_and_restores_every_file_under_it(root, index, qtbot):
    """R2.8, the owner (Dec 4): two files that couldn't be read are one heading, one problem; its
    Retry reads both again, its Ignore dismisses both at once (each in ignored.json), and Ignored
    lists them under one heading whose Restore brings both back."""
    with open(os.path.join(root, "MO", "broken2.mp3"), "wb") as f:
        f.write(b"not an mp3 either")
    with ThreadPoolExecutor(1) as pool:
        scanner.scan(root, index, pool, hold=False)
    asked = []
    later = FakeClock(NOW)
    needs, model = make(root, index, clock=later, retry=asked.append)
    try:
        row = row_of(model, "unreadable")
        assert model.row(row)["line"] == "2 files"
        assert [h.entry.kind for h in model._page.headings].count("unreadable") == 1
        before = model.total()
        needs.act(row, "retry")
        assert asked == ["MO/broken.mp3", "MO/broken2.mp3"]
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(row, "ignore")
        assert model.total() == before - 1
        with open(rootfiles.ignored_of(root), encoding="utf-8") as f:
            doc = json.load(f)
        assert sorted(e["about"] for e in doc["entries"]) == ["MO/broken.mp3", "MO/broken2.mp3"]
        model.choose("ignored")
        assert model.row(0)["line"] == "2 files" and model.rowCount() == 3  # and its 2 songs
        later.advance(seconds=60)
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(0, "restore")
        assert model.total() == before and model.rowCount() == 0
    finally:
        needs.close()


def test_a_songs_own_ignore_from_the_panel_covers_that_file_alone(root, index, qtbot):
    """R2.8, R2.8.1: the Problems panel's card for one file of a kind's heading (its Ignore,
    attention.Attention.act_on) dismisses that file only; the heading keeps the other."""
    with open(os.path.join(root, "MO", "broken2.mp3"), "wb") as f:
        f.write(b"not an mp3 either")
    with ThreadPoolExecutor(1) as pool:
        scanner.scan(root, index, pool, hold=False)
    needs, model = make(root, index)
    try:
        before = model.total()
        first = model.heading_at(row_of(model, "unreadable")).every[0]
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act_on(first, "ignore")
        assert model.total() == before
        left = model.heading_at(row_of(model, "unreadable"))
        assert [e.about for e in left.every] == ["MO/broken2.mp3"]
    finally:
        needs.close()


def test_retry_reads_the_file_again_and_copy_puts_its_exact_error_on_the_clipboard(
    root, index, qapp
):
    """R2.8: Retry hands the file to the library to read again now (Library.read_again); Copy
    puts the exact error on the clipboard."""
    from PySide6.QtGui import QGuiApplication

    asked = []
    needs, model = make(root, index, retry=asked.append)
    try:
        row = row_of(model, "unreadable")
        needs.act(row, "retry")
        assert asked == ["MO/broken.mp3"]
        QGuiApplication.clipboard().setText("")
        needs.copyError(row)
        assert QGuiApplication.clipboard().text() == model.entry_at(row).error != ""
        needs.copyError(-1)  # no entry there: nothing
        assert QGuiApplication.clipboard().text() == model.entry_at(row).error
    finally:
        needs.close()


def test_a_dismissal_and_its_restoral_are_logged_for_sync_by_their_key(root, index, qtbot, caplog):
    """R20.24, A8.10: in a paired library ignored.json travels as `dismiss` and `restore` entries
    of the entry's key (A8.11), never as the file; none while the library isn't paired, and one
    that can't be logged leaves the dismissal kept."""
    later = FakeClock(NOW)
    needs, model = make(root, index, clock=later)
    needs.journal = journal = FakeJournal()
    try:
        row = row_of(model, "names-artist")
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(row, "ignore")
        model.choose("ignored")
        later.advance(seconds=60)
        with qtbot.waitSignal(model.countChanged, timeout=WAIT):
            needs.act(0, "restore")
        assert journal.kinds() == ["dismiss", "restore"]
        dismissed, restored = (w.change["key"] for w in journal.logged)
        assert dismissed == restored and dismissed.startswith("names-artist:")
    finally:
        needs.close()
    off = FakeJournal(logging=False)
    attention_app.logged(root, index, rootfiles.dismissals(index.read()), off)
    assert off.logged == []

    class Broken(FakeJournal):
        def log(self, wrote):
            raise RuntimeError("the disk went away")

    attention_app.logged(root, index, rootfiles.dismissals(index.read()), Broken())
    assert "couldn't be logged" in caplog.text


def test_what_another_computer_ignored_is_ignored_here_once_and_restored_as_it_restores(
    root, index, qtbot
):
    """R20.24: every kind on the page, by the key its Ignore logs, taken as another copy's: kept in
    ignored.json and not logged again; one whose song isn't here waits; taken once, a change of
    the file brings the problem back for good; its restoral brings back the rest."""
    needs, model = make(root, index)
    told = []
    needs.took.connect(told.append)
    try:
        index.write(lambda c: c.execute(  # a real file's time, not 1970's
            "UPDATE song SET mtime_ns = 1700000000000000000 WHERE path LIKE 'LD/%'"
        )).result()  # fmt: skip
        model.refresh()
        entries = list(model.every_entry()[0])
        assert {e.kind for e in entries} >= {"album-differs", "names-artist", "unreadable"}
        tags_of = attention_app._tags_of(index)
        keys = {attention_app.sync_journal.key_of(root, e.kind, e.about, e.hash, tags_of): True
                for e in entries}  # fmt: skip
        away = f"{attention.ENCODING}:{'f' * 64}:t:c"
        needs.journal = journal = FakeJournal()
        needs.take_dismissals({**keys, away: True})
        qtbot.waitUntil(lambda: told == [keys] and model.total() == 0, timeout=WAIT)
        assert journal.logged == [] and needs._dismissing == {away: True}
        assert len(rootfiles.read_ignored(rootfiles.ignored_of(root)).entries) == len(entries)
        index.write(lambda c: c.execute(
            "UPDATE song SET mtime_ns = mtime_ns + 1000000000 WHERE path = 'MO/broken.mp3'"
        )).result()  # fmt: skip
        model.refresh()
        assert model.total() == 1  # what waits is tried again, what was taken isn't
        qtbot.wait(50)
        assert model.total() == 1 and len(told) == 1
        needs._clock.advance(seconds=60)
        needs.take_dismissals(dict.fromkeys(keys, False))
        qtbot.waitUntil(lambda: len(told) == 2 and not model.every_entry()[1], timeout=WAIT)
        assert told[1] == dict.fromkeys(keys, False)
    finally:
        needs.close()


def test_other_computers_dismissals_wait_while_ignored_json_cant_be_written(
    root, index, qtbot, caplog
):
    needs, model = make(root, index)
    told = []
    needs.took.connect(told.append)
    try:
        with open(rootfiles.ignored_of(root), "w", encoding="utf-8") as f:
            f.write('{"format": 99, "entries": []}')
        name = next(e for e in model.every_entry()[0] if e.kind == attention.NAMES_ARTIST)
        needs.take_dismissals({f"{name.kind}:{name.about}": True})
        qtbot.waitUntil(lambda: "dismissals wait" in caplog.text, timeout=WAIT)
        assert told == [] and needs._dismissing
    finally:
        needs.close()
