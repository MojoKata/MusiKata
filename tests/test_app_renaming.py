"""Wrong extension's Rename in the running app (src/musikata/renaming.py, and where it is offered:
Needs attention's heading, a file's row and the selection bar, musikata/attention.py, and the
Problems panel's card, musikata/problems.py; R2.8, #155 item 6): what the buttons and rows say, and
the rename made as one entry of the change history whose Undo puts it back, the song keeping its
plays and playlists and joining the library.

Why: Rename changes the user's files; one renamed over another file, a song that loses its plays,
or an Undo that leaves the index reading the file as the other kind, would lose music or history
unasked."""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
import tree
from fakes import FakeClock, played, wav
from PySide6.QtCore import QObject, Signal
from waits import WAIT

from musikata import attention as app_attention
from musikata import problems as panel
from musikata.history import ChangeHistory
from musikata.renaming import Renamer, description_of, done_text, taken_on_disk
from musikata_core import (
    attention,
    db,
    headings,
    misnamed,
    organize,
    playlists,
    problems,
    scanner,
    settings,
)
from musikata_core.attention import Entry
from musikata_core.headings import Heading
from musikata_core.organize import Followed
from musikata_core.tags import Failed, Job, Outcome

ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
NOW = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)


def _entry(path, kind="m4a", taken="", song=1):
    return Entry(attention.MISNAMED, path, path.rpartition("/")[2], song=song, key=kind,
                 cause=misnamed.CAUSE, taken=taken)  # fmt: skip


# ---------- what it says ----------


def test_rename_is_an_icon_whose_tooltip_names_the_file_it_makes_or_why_it_waits():
    """Infer…'s wand (#156), no "…" (it asks nothing), its tooltip what it does with no name in
    front (#155 item 5), which tells it from Infer…;
    a name taken fades it, saying why; it changes the root's files, so it waits while the root is
    read-only (`writes`)."""
    e = _entry("_Incoming/Singles/Signal Fires.mp3")
    (fix,) = panel.fixes_of(e)
    assert (fix["name"], fix["label"], fix["icon"]) == ("rename", "Rename", "wand")  # Infer…'s
    assert fix["tip"] == "Rename to Signal Fires.m4a" and fix["later"] == "" and fix["writes"]
    taken = panel.rename_action(_entry("a/Signal Fires.mp3", taken="Signal Fires.m4a"))
    assert taken["later"] == "Signal Fires.m4a already exists"
    assert panel.heading_of(e) == "Wrong extension"
    assert panel.kind_words(attention.MISNAMED) == "wrong extension"
    assert panel.misnamed_line(e) == "An M4A file named .mp3"
    assert panel.misnamed_line(_entry("a/b.mp3", taken="b.m4a")) == (
        "An M4A file named .mp3; b.m4a already exists"
    )
    assert panel.dot_tip({attention.MISNAMED: 2}) == "2 songs with the wrong extension"
    assert re.search(r"\n    wand:", tree.qml("Icons.js"))  # in the app's set of icons
    assert not re.search(r"\n    rename:", tree.qml("Icons.js"))  # its own icon is gone (#156)
    assert fix["tip"] != panel.fix("infer")["tip"]  # the tooltips tell the two wands apart


def test_its_card_says_what_the_file_is_and_is_named_with_rename_then_ignore():
    e = _entry("_Incoming/Singles/Signal Fires.mp3")
    s = problems.Survey((e,), {1: (problems.Hit(0),)})
    (card,) = panel.cards_of(s, 1)
    assert (card["heading"], card["line"], card["tone"]) == (
        "Wrong extension", "An M4A file named .mp3", "warn"
    )  # fmt: skip
    assert [a["tip"] for a in card["actions"]] == ["Rename to Signal Fires.m4a"]
    assert card["ignorable"] and card["ignoreTip"] == "Ignore this problem until the file changes"
    assert panel.mark_tip(s, 1) == "Wrong extension" and s.mark(1) == problems.WARN


def test_the_kinds_heading_renames_every_file_under_it_whose_new_name_is_free():
    """L37: "Wrong extension · 12 files", Rename (its tooltip counting the files it renames) and
    Ignore last; each file's row its name, what it is and is named, and its folder; one whose new
    name is taken saying so, amber."""
    every = tuple(_entry(f"A/{n}.mp3", song=n) for n in range(11)) + (
        _entry("Old rips/Signal Fires.mp3", taken="Signal Fires.m4a", song=11),
    )
    h = Heading(every[0], tuple(range(12)), entries=every)
    row = app_attention.heading_row(h)
    assert (row["title"], row["line"], row["tone"]) == ("Wrong extension", "12 files", "warn")
    rename, ignore = row["actions"]
    assert rename["tip"] == "Rename 11 files to the correct extension for their format"
    assert rename["later"] == "" and rename["icon"] == "wand"
    assert ignore["name"] == "ignore" and ignore["tip"] == "Ignore all 12 files until they change"
    one = app_attention.rename_all(every[:1] + every[11:])  # the one whose name is free
    assert one["tip"] == "Rename to 0.m4a" and one["later"] == ""
    none = app_attention.rename_all(every[11:] * 2)
    assert none["later"] == "Their new names are taken already"
    assert app_attention.rename_all(every[11:])["later"] == "Signal Fires.m4a already exists"
    alone = app_attention.kind_actions(Heading(every[0], (0,), entries=every[:1]))
    assert alone[0]["tip"] == "Rename to 0.m4a"
    path = "_Incoming/Singles/Signal Fires.mp3"
    song = app_attention.song_row(attention.MISNAMED, path, None, None, None, entry=_entry(path))
    assert (song["title"], song["artist"], song["where"], song["tone"]) == (
        "Signal Fires.mp3", "An M4A file named .mp3", "_Incoming/Singles", ""
    )  # fmt: skip
    left = app_attention.song_row(attention.MISNAMED, "Old rips/Signal Fires.mp3", None, None,
                                  None, entry=every[11])  # fmt: skip
    assert (left["artist"], left["tone"]) == ("Signal Fires.m4a already exists", "warn")


def test_the_chip_and_the_selection_bar_offer_rename_and_retry_only_where_it_fits():
    chips = {c["name"]: c for c in app_attention.chips_of({"extensions": 1}, "extensions")}
    assert chips["extensions"]["label"] == "Extensions (1)" and chips["extensions"]["chosen"]
    assert chips["extensions"]["tip"] == "Files whose extension isn't their format's"
    assert headings.chip_of(attention.MISNAMED) == "extensions"
    facts = app_attention.SongFacts
    wrong = facts(frozenset({attention.MISNAMED}), None, True)
    broken = facts(frozenset({attention.UNREADABLE}), None, True)
    (rename,) = app_attention.bar_actions([wrong])
    assert (rename["action"], rename["icon"], rename["writes"]) == ("rename", "wand", True)
    assert rename["tip"] == "Rename the file to the correct extension for its format"
    retry, rename = app_attention.bar_actions([wrong, wrong, broken])
    assert (retry["tip"], rename["tip"]) == (
        "Read the file again",
        "Rename 2 files to the correct extension for their format",
    )
    # Play waits, saying why: renamed, they play
    assert app_attention.play_note([wrong]) == (
        "Files with the wrong extension don't play until renamed"
    )
    assert app_attention.play_note([wrong, broken]) == "Files that couldn't be read don't play"


def test_the_message_says_what_was_renamed_what_wasnt_and_why():
    one = misnamed.Rename(1, "A/Signal Fires.mp3", "A/Signal Fires.m4a")
    two = misnamed.Rename(2, "A/b.mp3", "A/b.m4a")
    assert description_of([one]) == "Renamed Signal Fires.mp3 to Signal Fires.m4a"
    assert description_of([one, two]) == "Renamed 2 files to their format's extension"
    job = Job("/m/A/b.mp3", {})
    left = [misnamed.Rename(3, "B/x.mp3", "B/x.m4a", "x.m4a")]
    assert done_text(Outcome(saved=[1, 2]), [], Followed()) == "Renamed 2 files"
    assert done_text(Outcome(saved=[1]), left, Followed(playlists=["Road"])) == (
        "Renamed 1 file; x.m4a already exists · 1 playlist updated"
    )
    assert done_text(Outcome(saved=[1]), left * 3, Followed()) == (
        "Renamed 1 file; x.m4a already exists, and 2 more names are taken"
    )
    assert done_text(Outcome(saved=[1]), left * 2, Followed()) == (
        "Renamed 1 file; x.m4a already exists, and 1 more name is taken"
    )
    failed = Outcome(saved=[1], failed=[Failed(job, "a file is at b.m4a already")])
    assert done_text(failed, [], Followed(failed=["the library"])) == (
        "Renamed 1 of 2 files: b.mp3 a file is at b.m4a already; the library will follow at the"
        " next scan"
    )
    assert done_text(Outcome(saved=[1], canceled=True, left=[job]), [], Followed()) == (
        "Renamed 1 of 2 files"
    )


# ---------- the rename ----------


class Lib(QObject):
    def __init__(self):
        super().__init__()
        self.reloads = 0

    def reload(self):
        self.reloads += 1


@pytest.fixture
def root(tmp_path):
    """Two WAVs named .mp3, one of whose new name another file has; a playlist naming the
    other; its plays counted. (music, index)."""
    music = tmp_path / "Music"
    wav(music / "A" / "Signal Fires.mp3", 1, "Signal Fires")
    wav(music / "A" / "Low Orbit.mp3", 2)
    wav(music / "A" / "Low Orbit.wav", 3, "Low Orbit")
    (music / "Playlists").mkdir()
    (music / "Playlists" / "Road Trip.m3u8").write_text("#EXTM3U\n../A/Signal Fires.mp3\n")
    index = db.Index(str(tmp_path / "musikata.db"))
    with ThreadPoolExecutor(1) as pool:
        scanner.scan(str(music), index, pool, hold=False)
    played(index, {"A/Signal Fires.mp3": 2})
    yield str(music), index
    index.close()


def make(music, index, available=True):
    h = ChangeHistory(
        music, index, FakeClock(NOW), lambda: ME, ME, "Laptop", settings.RootTags(),
        executor=ThreadPoolExecutor(1), watching=False, message_ms=60_000,
    )  # fmt: skip
    store = playlists.Store(music, index, "Playlists", "cp1252")

    def write(fn):
        return index.write(fn).result()

    h.follow = organize.Follower(music, write, store.repoint)
    lib = Lib()
    r = Renamer(music, h, h.follow, lib.reload, available=lambda: available,
                executor=ThreadPoolExecutor(1))  # fmt: skip
    return r, h, lib


def _wrong(index):
    return [e for e in attention.found(index.read()) if e.kind == attention.MISNAMED]


def test_rename_renames_in_one_entry_the_song_keeps_its_plays_and_playlist_and_undo_puts_back(
    root, qtbot
):
    music, index = root
    r, h, lib = make(music, index)
    try:
        entries = _wrong(index)
        assert [(e.about, e.taken) for e in entries] == [
            ("A/Low Orbit.mp3", "Low Orbit.wav"), ("A/Signal Fires.mp3", "")]  # fmt: skip
        song = entries[1].song
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            r(entries)  # the one whose name is taken left alone, and said
        assert h.property("message")["text"] == (
            "Renamed 1 file; Low Orbit.wav already exists · 1 playlist updated"
        )
        assert sorted(os.listdir(os.path.join(music, "A"))) == [
            "Low Orbit.mp3", "Low Orbit.wav", "Signal Fires.wav"]  # fmt: skip
        c = index.read()
        row = c.execute("SELECT id, title, error, kind FROM song WHERE path = ?",
                        ("A/Signal Fires.wav",)).fetchone()  # fmt: skip
        assert row == (song, "Signal Fires", None, "wav")  # read again: a song like any other
        assert c.execute("SELECT song_id, path, count FROM play").fetchall() == [
            (song, "A/Signal Fires.wav", 2)]  # fmt: skip
        road = (Path(music) / "Playlists" / "Road Trip.m3u8").read_text(encoding="utf-8")
        assert "../A/Signal Fires.wav" in road and lib.reloads == 1
        assert [e.about for e in _wrong(index)] == ["A/Low Orbit.mp3"]
        qtbot.waitUntil(lambda: c.execute("SELECT COUNT(*) FROM change").fetchone()[0] == 1,
                        timeout=WAIT)  # fmt: skip
        assert c.execute("SELECT action, description FROM change").fetchone() == (
            "rename", "Renamed Signal Fires.mp3 to Signal Fires.wav")  # fmt: skip
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoMessage()
        qtbot.waitUntil(lambda: "Undone" in h.property("message").get("text", ""), timeout=WAIT)
        assert os.path.exists(os.path.join(music, "A", "Signal Fires.mp3"))
        row = index.read().execute("SELECT id, error_cause FROM song WHERE path = ?",
                                   ("A/Signal Fires.mp3",)).fetchone()  # fmt: skip
        assert row == (song, misnamed.CAUSE)  # a file to rename again, as it was
        road = (Path(music) / "Playlists" / "Road Trip.m3u8").read_text(encoding="utf-8")
        assert "../A/Signal Fires.mp3" in road
    finally:
        r.close()
        h.close()


def test_nothing_is_renamed_while_the_root_isnt_there_or_every_name_is_taken(root, qtbot):
    music, index = root
    r, h, _lib = make(music, index, available=False)
    try:
        entries = _wrong(index)
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            r.rename(entries)
        assert h.property("message")["text"] == (
            "Files can't be renamed while the music folder isn't available"
        )
        r._available = lambda: True
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            r.rename(entries[:1])
        assert h.property("message")["text"] == "Nothing renamed: Low Orbit.wav already exists"
        r.rename([])  # nothing asked: nothing said
        assert sorted(os.listdir(os.path.join(music, "A")))[0] == "Low Orbit.mp3"
        assert taken_on_disk(music)("A/Low Orbit.wav") == "Low Orbit.wav"
        assert taken_on_disk(music)("A/Nothing.wav") == ""
    finally:
        r.close()
        h.close()


def test_a_read_only_root_refuses_the_rename_and_moves_nothing(root, qtbot):
    music, index = root
    r, h, _lib = make(music, index)
    h.read_only = lambda: True
    try:
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            r(_wrong(index))
        assert h.property("message")["text"]  # why nothing was renamed
        assert os.path.exists(os.path.join(music, "A", "Signal Fires.mp3"))
    finally:
        r.close()
        h.close()


# ---------- Needs attention's actions reach it ----------


class Model(QObject):
    """Needs attention's list as the actions ask it."""

    surveyed = Signal(object)

    def __init__(self, entries, songs=()):
        super().__init__()
        self.entries, self.songs = entries, list(songs)

    def selected_songs(self):
        return self.songs

    def readable(self):
        return []

    def facts(self, songs):
        return [app_attention.SongFacts(frozenset({attention.MISNAMED}), None, True)
                for _ in songs]  # fmt: skip

    def entries_for(self, kind, songs):
        return [e for e in self.entries if e.kind == kind and e.song in set(songs)]

    def heading_at(self, row):
        return Heading(self.entries[0], (), entries=tuple(self.entries))


def test_the_heading_a_card_and_the_selection_bar_rename_the_files_whose_name_is_free(tmp_path):
    entries = [_entry("A/a.mp3", song=1), _entry("A/b.mp3", taken="b.m4a", song=2),
               _entry("A/c.mp3", song=3)]  # fmt: skip
    asked = []
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        needs = app_attention.Attention(
            str(tmp_path), index, Model(entries, [1, 2]), FakeClock(NOW), watching=False,
            rename=lambda es: asked.append([e.about for e in es]),
        )  # fmt: skip
        needs.act(0, "rename")  # the kind's heading: every file whose new name is free
        needs.act_on(entries[0], "rename")  # a card
        needs.act_on(entries[1], "rename")  # a name taken: nothing
        needs.actSelection("rename")  # the selection: those whose new name is free
        assert asked == [["A/a.mp3", "A/c.mp3"], ["A/a.mp3"], ["A/a.mp3"]]
        needs.close()
        assert needs.rename is None
    finally:
        index.close()
