"""The change history in the running app (src/musikata/history.py, ChangeHistoryPanel.qml,
MessageBar.qml, app.keep_history; R4.9, R4.9.1, R6.7): the root's entries read into the index at
start, old ones removed, another computer's read when the watcher sees them; ⋮ › Change history
listing them by day with their files and computers; Ctrl+Z, the message's Undo and the panel's
undoing an entry or one file, asking first when a file changed since.

Entries are made by the batch every save goes through (history.Recording), on generated files;
nothing saves through the UI until the Edit tags panel (5.4). Tests wait on the signal or state
that says the work is done.

Why: the history is shown and undone from the GUI thread while the reading and writing happen on
a thread of their own; a message that offers an Undo that does nothing, a question that never
comes, or a list that never shows another computer's save leaves the user without their way back."""

import hashlib
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone

import pytest
import tree
from fakes import FakeClock, FakeJournal, fill, root_json
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, tour
from musikata import history as history_bridge
from musikata.history import (
    ChangeHistory,
    clock_text,
    computer_text,
    day_text,
    lost_text,
    question_of,
    saved_text,
    undone_text,
    value_text,
    view_rows,
)
from musikata_core import art, db, history, scanner, settings, tags
from musikata_core.history import Entry, FileChange, FileUndo, Lost, Plan, Recording, Row
from musikata_core.tags import Batch, Failed, Job, Outcome

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
OTHER = "6f1c0a5e-2b7d-4c1e-9a43-0f2d8e5b7c11"
NOW = datetime(2026, 11, 25, 21, 0, tzinfo=UTC)


# ---------- what the panel, the question and the message say ----------


def row(name, when, computer=ME, action="edit-tags", description="Genre on 2 songs",
        files=(("LD/GH/01.flac", ("genres",)),), count=None, undoes=None):  # fmt: skip
    return Row(name, when, computer, action, description, undoes, files, count or len(files))


def test_days_are_today_yesterday_or_the_date_and_times_are_the_clocks():
    today = datetime(2026, 11, 25, 9, tzinfo=UTC)
    assert day_text(today, today) == "Today"
    assert day_text(today - timedelta(days=1), today) == "Yesterday"
    assert day_text(today - timedelta(days=2), today) == "Monday, November 23, 2026"
    assert clock_text(datetime(2026, 1, 1, 0, 5)) == "12:05 AM"
    assert clock_text(datetime(2026, 1, 1, 12, 0)) == "12:00 PM"
    assert clock_text(datetime(2026, 1, 1, 20, 45)) == "8:45 PM"


def test_each_entry_names_the_computer_that_saved_it():
    """R4.9: each with the computer that saved it, by name where its play file gives one."""
    names = {OTHER: "Studio-PC"}
    assert computer_text(ME, ME, "Laptop", names) == "Laptop"
    assert computer_text(OTHER, ME, "Laptop", names) == "Studio-PC"
    assert computer_text("0123456789", ME, "Laptop", names) == "another computer (01234567)"


def test_the_list_is_by_day_newest_first_with_each_entrys_files_and_computer():
    """R4.9: lists the entries by day, each with the files it touched and its computer."""
    rows = [
        row("c", NOW - timedelta(minutes=15), action="undo", description="", undoes="b"),
        row("b", NOW - timedelta(hours=2), OTHER, files=(("LD/GH/01.flac", ("year", "cover")),
                                                         ("LD/GH/02.flac", ("year",))), count=7),
        row("a", NOW - timedelta(days=1), description=""),
    ]  # fmt: skip
    found = view_rows(rows, {"b"}, NOW, ME, "Laptop", {OTHER: "Studio-PC"}, UTC)
    assert [(r["kind"], r.get("text")) for r in found] == [
        ("day", "Today"), ("entry", "Undo"), ("file", "01.flac"),
        ("entry", "Genre on 2 songs"), ("file", "01.flac"), ("file", "02.flac"),
        ("more", "5 more files"),
        ("day", "Yesterday"), ("entry", "Edited tags"), ("file", "01.flac"),
    ]  # fmt: skip
    assert found[1]["line"] == "8:45 PM · Laptop · 1 file" and found[1]["isUndo"]
    assert found[3]["line"] == "7:00 PM · Studio-PC · 7 files" and found[3]["undone"]
    assert (found[4]["folder"], found[4]["fields"], found[4]["position"]) == (
        "LD/GH",
        "Year, Cover",
        0,
    )
    # in another zone the day turns at its own midnight
    evening = [row("d", NOW - timedelta(hours=3))]
    assert view_rows(evening, set(), NOW, ME, "L", {}, UTC)[0]["text"] == "Today"
    east = view_rows(evening, set(), NOW, ME, "L", {}, timezone(timedelta(hours=5)))
    assert east[0]["text"] == "Yesterday" and east[1]["line"].startswith("11:00 PM")


def test_what_undoing_would_lose_is_said_field_by_field_file_by_file():
    """R4.9.1: shows what would be lost."""
    assert lost_text(Lost("title", "Spring Tide (edit)", "Neap Tide")) == (
        "Title: Spring Tide (edit) → Neap Tide"
    )
    assert lost_text(Lost("genres", ["Ambient", "Dub"], [])) == "Genre: Ambient; Dub → —"
    assert lost_text(Lost("cover", "a" * 64, None)) == "Cover: a cover → no cover"
    assert value_text("rating", 1) == "1 star" and value_text("rating", 4) == "4 stars"
    assert value_text("compilation", True) == "Yes" and value_text("year", None) == "—"
    assert lost_text(Lost("others", ("a" * 64, "b" * 64), ("c" * 64,))) == (
        "Other pictures: 2 other pictures → 1 other picture"
    )
    assert value_text("others", ()) == "no other pictures"
    # R17.5: lyrics, their text or an .lrc's hash, too long to show
    assert lost_text(Lost("lyrics", "[00:01.00]words", None)) == "Lyrics: lyrics → no lyrics"
    e = Entry("n", NOW, ME, "edit-tags", "", (
        FileChange("LD/a.flac", None, {"title": "A"}),
        FileChange("LD/b.flac", None, {"title": "B"}),
    ))  # fmt: skip
    changed = FileUndo(e.files[0], "Moved/a.flac", (Lost("title", "X", "A"),))
    q = question_of(Plan(e, (changed, FileUndo(e.files[1], "LD/b.flac"))))
    assert q["title"] == "1 file has changed since this save" and q["skip"]
    assert q["lines"] == [{"file": "a.flac", "lost": "Title: X → A"}]
    assert q["skipText"] == "Undo the rest"
    assert q["skipTip"] == "Undo the other 1 file, leaving these as they are"
    two = question_of(Plan(e, (changed, FileUndo(e.files[1], "LD/b.flac", changed.lost))))
    assert two["title"] == "2 files changed since this save" and not two["skip"]


def test_a_moves_undo_asks_about_a_file_moved_since_and_says_which_stay_where_they_are():
    """R4.9.1, R12.4: undoing Organize files' moves asks first when a file moved again since (what
    undoing would lose is where it is now), and says which can't go back because another file is
    where they were: those stay, never written over, so only the others are offered."""
    e = Entry("n", NOW, ME, "organize", "Organize files: 2 files", (
        FileChange("New/a.flac", None, {}, moved_from="Old/a.flac"),
        FileChange("New/b.flac", None, {}, moved_from="Old/b.flac"),
        FileChange("New/c.flac", None, {}, moved_from="Old/c.flac"),
    ))  # fmt: skip
    assert lost_text(Lost("path", "Else/a.flac", "Old/a.flac")) == (
        "Place: Else/a.flac → Old/a.flac"
    )
    taken = FileUndo(e.files[1], "New/b.flac", why="its old place, Old/b.flac, holds another file"
                     " now", taken=True)  # fmt: skip
    q = question_of(Plan(e, (taken, FileUndo(e.files[2], "New/c.flac"))))
    assert q["title"] == "1 file can't go back" and not q["anyway"] and q["skip"]
    assert q["lines"] == [{"file": "b.flac", "lost": "Stays where it is: its old place,"
                           " Old/b.flac, holds another file now"}]  # fmt: skip
    moved = FileUndo(e.files[0], "Else/a.flac", (Lost("path", "Else/a.flac", "Old/a.flac"),))
    both = question_of(Plan(e, (moved, taken, taken)))
    assert both["title"] == "1 file has changed since this save" and both["anyway"]
    assert len(both["lines"]) == 3 and not both["skip"]
    assert question_of(Plan(e, (taken, taken)))["title"] == "2 files can't go back"


def test_the_message_says_what_was_saved_or_undone_and_what_wasnt():
    """R6.7: finished actions are shown in a short-lived message."""
    ok = Outcome(saved=[1, 2, 3, 4])
    assert saved_text(ok) == "Saved 4 files"
    failed = Outcome(
        saved=[1],
        failed=[
            Failed(Job("/m/LD/a.flac", {}), "it is read-only"),
            Failed(Job("/m/b.flac", {}), "it isn't there"),
        ],
    )
    assert saved_text(failed) == "Saved 1 of 3 files: a.flac it is read-only, and 1 more"
    assert undone_text(ok, "Genre on 4 songs") == "Undone: Genre on 4 songs"
    assert undone_text(failed, "x") == "Undid 1 of 3 files: a.flac it is read-only, and 1 more"
    assert undone_text(ok, "x", 1) == "Undone: x (1 file changed since left as it is)"
    assert undone_text(ok, "x", 2).endswith("(2 files changed since left as they are)")


# ---------- the bridge, over real files ----------


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    d = tmp_path_factory.mktemp("made")
    out = []
    for tone in (440, 550):
        path = str(d / f"{tone}.flac")
        demo.encode(path, "flac", 0.2, tone)
        demo.tag(path, demo.Song(path, "flac", {"title": "Neap Tide", "genre": ["Electronica"]}))
        out.append(path)
    return out


@pytest.fixture
def root(made, tmp_path):
    """A root of two songs with an index that has them: (root, index, their paths)."""
    music = tmp_path / "Music"
    (music / "LD").mkdir(parents=True)
    (music / ".musikata").mkdir()
    paths = []
    for n, src in enumerate(made, 1):
        paths.append(str(music / "LD" / f"0{n}.flac"))
        shutil.copyfile(src, paths[-1])
    index = db.Index(str(tmp_path / "musikata.db"))
    fill(index, [{"path": f"LD/0{n}.flac"} for n in (1, 2)])
    yield str(music), index, paths
    index.close()


def save(music, clock, paths, changes, description="Genre on 2 songs", computer=ME):
    rec = Recording(music, lambda: computer, clock)
    write = lambda job: tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)  # noqa: E731
    out = Batch([Job(p, changes) for p in paths], write, record=rec, description=description).run()
    clock.advance(seconds=1)
    return out


@pytest.fixture
def changes(root, qapp, qtbot):
    music, index, paths = root
    clock = FakeClock(NOW)
    saved = []
    h = ChangeHistory(music, index, clock, lambda: ME, ME, "Laptop", settings.RootTags(),
                      saved=saved.append, executor=ThreadPoolExecutor(1), zone=UTC,
                      message_ms=60_000)  # fmt: skip
    h.clock_, h.saved_ = clock, saved
    yield h
    h.close()


def started(h, qtbot):
    with qtbot.waitSignal(h.changed, timeout=WAIT):
        h.start()
    qtbot.waitUntil(lambda: not h.property("loading"), timeout=WAIT)


def entries(h):
    return [(r["text"], r["undone"]) for r in h.property("rows") if r["kind"] == "entry"]


@pytest.mark.slow
def test_at_start_the_entries_are_listed_other_computers_by_name_and_new_ones_when_seen(
    root, changes, qtbot
):
    """R4.9: a save made on one computer can be undone on another; the watcher reads new entries."""
    music, index, paths = root
    h = changes
    os.makedirs(os.path.join(music, ".musikata", OTHER))
    with open(os.path.join(music, ".musikata", OTHER, "plays.json"), "w") as f:
        json.dump({"format": 1, "computer": {"id": OTHER, "name": "Studio-PC"}, "songs": []}, f)
    save(music, h.clock_, paths[:1], {"title": "Spring Tide"}, "Title on 1 song", OTHER)
    started(h, qtbot)
    assert entries(h) == [("Title on 1 song", False)]
    assert "Studio-PC" in h.property("rows")[1]["line"]
    assert h.property("countText") == "1 save"
    save(music, h.clock_, paths, {"genres": ["Ambient"]})  # another save lands: the watch sees it
    # the watch gathers for a second (A2.4) of the clock it is given, moved on as the test waits
    qtbot.waitUntil(lambda: h.clock_.advance(seconds=1) or len(entries(h)) == 2, timeout=WAIT)
    assert entries(h)[0] == ("Genre on 2 songs", False)


def test_ctrl_z_undoes_the_most_recent_save_and_the_messages_undo_redoes_it(root, changes, qtbot):
    """R4.9: Ctrl+Z puts back the most recent entry; Undo in the message that follows does too."""
    music, index, paths = root
    h = changes
    save(music, h.clock_, paths, {"genres": ["Ambient"]})
    started(h, qtbot)
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        h.undoLast()
    assert all(tags.read(p)[0].genres == ("Electronica",) for p in paths)
    assert h.property("message")["text"] == "Undone: Genre on 2 songs"
    assert [os.path.basename(w.path) for w in h.saved_[0]] == ["01.flac", "02.flac"]
    assert entries(h) == [("Undo: Genre on 2 songs", False), ("Genre on 2 songs", True)]
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT, check_params_cb=lambda: True):
        h.undoMessage()  # the undo undone: a redo
    qtbot.waitUntil(lambda: h.property("message").get("text", "").startswith("Undone: Undo"),
                    timeout=WAIT)  # fmt: skip
    assert all(tags.read(p)[0].genres == ("Ambient",) for p in paths)
    h.dismiss()
    assert h.property("message") == {}
    h.undoLast()  # the save is in effect again: Ctrl+Z goes back to it
    qtbot.waitUntil(lambda: tags.read(paths[0])[0].genres == ("Electronica",), timeout=WAIT)


def test_an_entrys_files_past_the_first_are_counted_until_it_is_opened_whole(
    root, changes, qtbot, monkeypatch
):
    """R4.9's Change history: an entry lists its first files and how many more; opened, all of
    them. A tour's step opens the panel and the next closes it."""
    monkeypatch.setattr(history_bridge, "FILES", 1)
    music, index, paths = root
    h = changes
    save(music, h.clock_, paths, {"genres": ["Ambient"]})
    started(h, qtbot)

    def listed():
        return [(r["kind"], r["text"]) for r in h.property("rows") if r["kind"] in ("file", "more")]

    assert listed() == [("file", "01.flac"), ("more", "1 more file")]
    (name,) = [r["name"] for r in h.property("rows") if r["kind"] == "more"]
    h.expand(name)
    assert listed() == [("file", "01.flac"), ("file", "02.flac")]
    h.go({"history": True})
    assert h.property("opened")
    h.go({"view": "albums"})
    assert not h.property("opened")


def test_nothing_to_undo_says_so(changes, qtbot):
    started(changes, qtbot)
    changes.undoLast()
    assert changes.property("message")["text"] == "Nothing to undo"
    changes.undoMessage()  # no entry: nothing happens
    assert not changes.property("busy")


def test_a_message_can_offer_an_undo_of_its_own_which_undo_and_ctrl_z_do_while_it_shows(
    changes, qtbot
):
    """R8.5, R6.7: a playlist's songs added say so with Undo, which is the playlist's own (its
    change isn't a save of the history, R4.9); Ctrl+Z does it while the message shows; once the
    message has gone, or another has taken its place, it is the history's again."""
    started(changes, qtbot)
    done = []
    changes.offer("Added 3 songs to Road Trip", lambda: done.append("taken back"))
    assert changes.property("message") == {"text": "Added 3 songs to Road Trip", "undo": "offered"}
    changes.undoMessage()
    assert done == ["taken back"] and changes.property("message") == {}
    changes.offer("Added 1 song to Road Trip", lambda: done.append("by Ctrl+Z"))
    changes.undoLast()
    assert done == ["taken back", "by Ctrl+Z"]
    changes.offer("Added 1 song to Road Trip", lambda: done.append("never"))
    changes.say("Something else")
    changes.undoMessage()
    changes.offer("Added 1 song to Road Trip", lambda: done.append("never"))
    changes.dismiss()
    changes.undoLast()  # the history's: nothing in it
    assert done == ["taken back", "by Ctrl+Z"]
    assert changes.property("message")["text"] == "Nothing to undo"


def test_while_the_root_isnt_there_undo_changes_no_file_and_says_why(root, qapp, qtbot):
    """R2.10: while the root can't be reached, every change to files is unavailable, saying why:
    Undo too, from Ctrl+Z, the panel or a file's own undo."""
    music, index, paths = root
    clock = FakeClock(NOW)
    there = [True]
    h = ChangeHistory(music, index, clock, lambda: ME, ME, "Laptop", settings.RootTags(),
                      executor=ThreadPoolExecutor(1), zone=UTC, message_ms=60_000,
                      available=lambda: there[0])  # fmt: skip
    try:
        name = save(music, clock, paths, {"genres": ["Ambient"]}).entry
        started(h, qtbot)
        there[0] = False
        for undo in (h.undoLast, lambda: h.undo(name), lambda: h.undoFile(name, 0)):
            h.dismiss()
            undo()
            assert h.property("message")["text"] == history_bridge.NOT_THERE
            assert not h.property("busy")
        assert all(tags.read(p)[0].genres == ("Ambient",) for p in paths)
    finally:
        h.close()


def test_a_file_changed_since_asks_first_and_the_answer_decides(root, changes, qtbot):
    """R4.9.1: undoing a file that has changed since asks first, and shows what would be lost."""
    music, index, paths = root
    h = changes
    out = save(music, h.clock_, paths, {"title": "Spring Tide"})
    tags.save(paths[1], {"title": "Slack Water"}, audio_hash=scanner.audio_hash)
    started(h, qtbot)

    def ask():
        with qtbot.waitSignal(h.questionChanged, timeout=WAIT):
            h.undo(out.entry)
        return h.property("question")

    q = ask()
    assert q["lines"] == [{"file": "02.flac", "lost": "Title: Slack Water → Neap Tide"}]
    assert h.property("opened") and h.property("busy")
    h.answer("cancel")
    assert not h.property("busy") and h.property("question") == {}
    assert tags.read(paths[0])[0].title == "Spring Tide"
    ask()
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        h.answer("skip")
    assert [tags.read(p)[0].title for p in paths] == ["Neap Tide", "Slack Water"]
    assert "1 file changed since left as it is" in h.property("message")["text"]
    ask()
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        h.answer("overwrite")
    assert [tags.read(p)[0].title for p in paths] == ["Neap Tide", "Neap Tide"]
    h.answer("overwrite")  # no question open: nothing


def test_one_file_of_an_entry_is_undone_alone(root, changes, qtbot):
    """R4.9: undoes any entry file by file."""
    music, index, paths = root
    h = changes
    out = save(music, h.clock_, paths, {"title": "Spring Tide"})
    started(h, qtbot)
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        h.undoFile(out.entry, 1)
    assert [tags.read(p)[0].title for p in paths] == ["Spring Tide", "Neap Tide"]
    assert entries(h)[0][0] == "Undo: Genre on 2 songs (1 of 2 files)"
    h.undo(out.entry)
    h.undo(out.entry)  # one undo at a time: the second waits for another try
    qtbot.waitUntil(lambda: not h.property("busy"), timeout=WAIT)


def test_an_entry_that_cant_be_read_says_so(root, changes, qtbot):
    music, index, paths = root
    started(changes, qtbot)
    with qtbot.waitSignal(changes.messageChanged, timeout=WAIT):
        changes.undo(f"20261125T204512000Z-{ME}.json")
    assert changes.property("message")["text"].startswith("This change can't be undone")


def test_with_the_history_off_saves_record_nothing_and_the_panel_says_so(root, qtbot, qapp):
    """R13.3: Keep a history of tag changes, off."""
    music, index, paths = root
    off = settings.RootTags(history=False)
    h = ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop", off,
                      executor=ThreadPoolExecutor(1), watching=False)  # fmt: skip
    try:
        gate = h.recording()  # keeps nothing, but refuses while the root is read-only (R1.5.2)
        assert not gate.keeps and gate.keep("edit-tags", "") is None
        assert not os.path.exists(history.folder_of(music))
        started(h, qtbot)
        assert h.property("emptyText") == "The history of tag changes is off for this music folder"
        assert isinstance(ChangeHistory(music, index, FakeClock(), lambda: ME, ME, "L",
                                        settings.RootTags()).recording(), Recording)  # fmt: skip
    finally:
        h.close()


def test_a_saves_message_offers_undo_when_it_made_an_entry_and_goes_on_its_own(root, qtbot, qapp):
    """R6.7: a short-lived message; one about a save carries Undo (R4.9)."""
    music, index, paths = root
    h = ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop",
                      settings.RootTags(), executor=ThreadPoolExecutor(1), watching=False,
                      message_ms=10)  # fmt: skip
    try:
        h.after_save(Outcome(saved=[1, 2], entry="n.json"))
        assert h.property("message") == {"text": "Saved 2 files", "undo": "n.json"}
        qtbot.waitUntil(lambda: h.property("message") == {}, timeout=WAIT)
        h.after_save(Outcome(saved=[1]))
        assert h.property("message")["undo"] == ""
    finally:
        h.close()


# ---------- the window ----------


@pytest.fixture
def shell(made, tmp_path, qapp):
    """MusiKata over a root of two songs with two saves in its history, one another computer's."""
    music = tmp_path / "Music"
    (music / "LD").mkdir(parents=True)
    paths = []
    for n, src in enumerate(made, 1):
        paths.append(str(music / "LD" / f"0{n}.flac"))
        shutil.copyfile(src, paths[-1])
    clock = FakeClock(datetime.now(UTC) - timedelta(minutes=5))
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    # this computer's id, as the app will read it: Ctrl+Z undoes only its own saves (R20.16)
    own = settings.computer_id(settings.shared_path(env), str(tmp_path), "Laptop")
    save(str(music), clock, paths, {"genres": ["Ambient"]}, "Genre on 2 songs", OTHER)
    save(str(music), clock, paths[:1], {"title": "Spring Tide"}, "Title on 1 song", own)
    s = app.load(str(music), env, FakeClock(datetime.now(UTC)), lambda: ThreadPoolExecutor(1))
    s.paths_ = paths
    s.window.show()
    yield s
    s.close()


def find(shell, name):
    return tree.named(shell.window.contentItem(), name, visible=True)


def click(shell, item):
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


@pytest.mark.slow
def test_the_change_history_panel_lists_the_saves_and_undoes_one_with_no_qml_warning(
    shell, qtbot, qtlog
):
    """R4.9: ⋮ › Change history lists the entries by day, each with its files and computer, and
    undoes any of them file by file; Ctrl+Z undoes the most recent; the message carries Undo."""
    h = shell.changes
    qtbot.waitUntil(lambda: len(entries(h)) == 2 and not h.property("loading"), timeout=WAIT)
    shell.library.show("songs")
    assert find(shell, "more")  # ⋮, whose menu (a Popup: read from its source) has the item
    item = tree.qml_item(tree.qml("ViewHeader.qml"), "changeHistory")
    assert 'text: qsTr("Change history")' in item and "onTriggered: header.history.show()" in item
    h.show()
    qtbot.waitUntil(lambda: bool(find(shell, "historyPanel")), timeout=WAIT)
    qtbot.waitUntil(lambda: len(find(shell, "undoEntry")) == 2, timeout=WAIT)
    shell.window.grabWindow()
    assert len(find(shell, "undoFile")) == 3
    assert layout.faults(shell.window) == []
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        click(shell, find(shell, "undoFile")[0])  # the newest save's one file
    assert tags.read(shell.paths_[0])[0].title == "Neap Tide"
    qtbot.waitUntil(lambda: bool(find(shell, "messageUndo")), timeout=WAIT)
    shell.window.grabWindow()
    assert layout.faults(shell.window) == []
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        click(shell, find(shell, "messageUndo")[0])  # redone
    qtbot.waitUntil(lambda: tags.read(shell.paths_[0])[0].title == "Spring Tide", timeout=WAIT)
    qtbot.waitUntil(lambda: not h.property("busy"), timeout=WAIT)
    shell.window.requestActivate()
    with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
        QTest.keyClick(shell.window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: tags.read(shell.paths_[0])[0].title == "Neap Tide", timeout=WAIT)
    click(shell, find(shell, "closeHistory")[0])
    assert not h.property("opened")
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert not tour.loading(shell.window.contentItem())


def test_undoing_a_received_batch_that_added_songs_asks_first_and_ctrl_z_passes_it_by(
    root, qapp, qtbot
):
    """R20.16 (X12): a batch received from another computer is undone from Change history, never
    by Ctrl+Z (this computer's own latest save only); undoing one that added songs asks first,
    naming them and their folders, Cancel the default; Undo moves them to the trash, an undo
    logged as any save is."""
    music, index, paths = root
    os.makedirs(os.path.join(music, ".musikata", OTHER))
    with open(os.path.join(music, ".musikata", OTHER, "plays.json"), "w") as f:
        json.dump({"format": 1, "computer": {"id": OTHER, "name": "Studio-PC"}, "songs": []}, f)
    clock, gone = FakeClock(NOW), []

    def trash(path):
        gone.append(path)
        os.remove(path)
        return True

    h = ChangeHistory(music, index, clock, lambda: ME, ME, "Laptop", settings.RootTags(),
                      executor=ThreadPoolExecutor(1), zone=UTC, message_ms=60_000,
                      trash=trash)  # fmt: skip
    h.journal = journal = FakeJournal()
    try:
        added = history.FileChange("LD/02.flac", None, {}, added=True)
        received = history.save_entry(history.folder_of(music), history.Entry(
            "", NOW, ME, history.RECEIVED, "From Studio-PC: 1 song added", (added,),
            from_=(OTHER,)))  # fmt: skip
        started(h, qtbot)
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoLast()
        assert h.property("message")["text"] == "Nothing to undo"

        def ask():
            with qtbot.waitSignal(h.questionChanged, timeout=WAIT):
                h.undo(received.name)
            return h.property("question")

        q = ask()
        assert (q["title"], q["detail"]) == (
            "Remove the song Studio-PC added?",
            "Undoing this moves it to the trash on every computer.",
        )
        assert q["lines"] == [{"file": "02.flac", "lost": "LD"}]
        assert (q["anywayText"], q["cancelDefault"], q["skip"]) == ("Undo", True, False)
        h.answer("cancel")
        assert not h.property("busy") and os.path.exists(paths[1]) and gone == []
        ask()
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.answer("overwrite")
        assert gone == [paths[1]] and not os.path.exists(paths[1])
        ((_, saved),) = journal.saved_  # the undo is a change, and syncs
        assert [type(w).__name__ for w in saved] == ["Trashed"]
    finally:
        h.close()


def test_a_received_batchs_line_names_the_computers_it_came_from():
    """R20.16, A8.19, X11: "10:42 AM · Laptop · 15 files" for a batch received from Laptop, its
    senders named, though this computer received and wrote it; a scan's finds name this computer;
    a sender with no name known is "another computer" and the start of its id."""
    received = Row("r", NOW, ME, history.RECEIVED, "From Studio-PC: tags of 2 songs", None,
                   (("LD/01.flac", ("year",)),), 15, (OTHER,))  # fmt: skip
    two = Row("t", NOW, ME, history.RECEIVED, "x", None, (), 1, (OTHER, "0123456789"))
    found = Row("f", NOW, ME, history.FOUND, "Found on Laptop: 1 file added", None, (), 3)
    shown = view_rows([received, two, found], set(), NOW, ME, "Laptop", {OTHER: "Studio-PC"}, UTC)
    lines = [r["line"] for r in shown if r["kind"] == "entry"]
    assert lines == ["9:00 PM · Studio-PC · 15 files",
                     "9:00 PM · Studio-PC and another computer (01234567) · 1 file",
                     "9:00 PM · Laptop · 3 files"]  # fmt: skip


def test_the_index_keeps_a_received_entrys_senders_and_reads_them_back(tmp_path):
    """A3.5, A8.19: the senders an entry's file names (`from`) are kept in the index beside it,
    and listed with it; an entry of this computer's has none."""
    music = str(tmp_path / "Music")
    os.makedirs(os.path.join(music, ".musikata"))
    folder = history.folder_of(music)
    got = history.save_entry(folder, Entry("", NOW, ME, history.RECEIVED, "From Studio-PC: x",
                                           (FileChange("a.flac", None, {}, added=True),),
                                           from_=(OTHER, "abc")))  # fmt: skip
    added = (FileChange("b.flac", None, {}, added=True),)
    own = history.save_entry(folder, Entry("", NOW - timedelta(minutes=1), ME, "edit-tags", "y",
                                           added))  # fmt: skip
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        history.start(index, folder, NOW, 30)
        rows = {r.name: r for r in history.rows(index.read(), 10, 2)}
        assert rows[got.name].senders == (OTHER, "abc")
        assert rows[own.name].senders == ()
    finally:
        index.close()


def test_the_clusters_names_name_the_senders_and_the_question(root, qapp, qtbot):
    """A8.19: the cluster's names, sync's, name a received batch's senders on its line and in
    R20.16's question before any play file of theirs could (A2.8)."""
    music, index, _ = root
    h = ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop", settings.RootTags(),
                      executor=ThreadPoolExecutor(1), zone=UTC)  # fmt: skip
    try:
        history.save_entry(history.folder_of(music), Entry(
            "", NOW, ME, history.RECEIVED, "From Desk: tags of 1 song",
            (FileChange("LD/01.flac", None, {}, added=True),), from_=(OTHER,)))  # fmt: skip
        started(h, qtbot)
        h.show()
        assert entries(h) == [("From Desk: tags of 1 song", False)]
        line = next(r["line"] for r in h.property("rows") if r["kind"] == "entry")
        assert "another computer (6f1c0a5e)" in line
        h.set_members({OTHER: "Desk"})
        line = next(r["line"] for r in h.property("rows") if r["kind"] == "entry")
        assert line == "9:00 PM · Desk · 1 file"
        h.set_members({OTHER: "Desk"})  # as it was: nothing read again
    finally:
        h.close()


def test_the_added_question_names_every_computer_and_counts_the_songs():
    entry = history.Entry("n", NOW, ME, history.RECEIVED, "", (), from_=(OTHER, "x", "y"))
    files = tuple(
        history.FileUndo(history.FileChange(p, None, {}, added=True), p)
        for p in ("A/1.flac", "2.flac")
    )
    q = history_bridge.added_question(history.Plan(entry, files), {OTHER: "Studio-PC", "x": "Den"})
    assert q["title"] == "Remove the 2 songs Studio-PC, Den and another computer added?"
    assert q["detail"] == "Undoing this moves them to the trash on every computer."
    assert q["lines"] == [{"file": "1.flac", "lost": "A"}, {"file": "2.flac",
                                                           "lost": "The music folder"}]  # fmt: skip
    assert history_bridge.names_text([]) == "another computer"
    assert history_bridge.names_text(["A", "B"]) == "A and B"


def test_every_trash_a_save_makes_keeps_its_place_for_sync_while_paired(root, changes, tmp_path):
    """A8.14: the trash of Album art, the lyrics, Find covers, Clean up and Undo goes through the
    history's `kept`: while the library is paired, where the trash put a file is kept in
    trashed.json, as Move to trash keeps it; not while unpaired, and none without a history."""
    from musikata_core.sync import apply

    music, index, paths = root
    root_json(music)
    bin_ = tmp_path / "Bin"
    bin_.mkdir()

    def to_trash_at(full):
        to = str(bin_ / os.path.basename(full))
        shutil.move(full, to)
        return to

    cover = os.path.join(music, "LD", "cover.jpg")
    with open(cover, "wb") as f:
        f.write(b"old cover")
    assert art.save_image(cover, b"new cover", changes.kept(to_trash_at)).before == b"old cover"
    assert apply.load_binned(music) == []  # not paired: nothing kept
    changes.journal = FakeJournal()
    art.save_image(cover, b"newer cover", changes.kept(to_trash_at))
    (kept,) = apply.load_binned(music)
    assert (kept.path, kept.sha256) == ("LD/cover.jpg", hashlib.sha256(b"new cover").hexdigest())
    assert history_bridge.kept_trash(None, to_trash_at) is to_trash_at
    assert history_bridge.kept_trash(changes, to_trash_at) is not to_trash_at


@pytest.mark.slow
def test_change_history_undoes_a_choice_that_wrote_no_file_and_one_that_trashed(
    root, changes, qtbot, tmp_path
):
    """X11, R20.23: a choice on one of sync's listings is an entry with Undo though it wrote no
    file; undone, its listing is listed again (an `unsettle`). One that sent a song to the trash is
    undone too, where any other save's trash can't be: sync brings the song back. With the choice
    no longer in the log, it is any trash again."""
    from syncsim import MemoryKeeper

    from musikata_core.sync import choices, journal, listings, record
    from musikata_core.sync import log as logs

    music, index, paths = root
    root_json(music)
    own = "c3c3c3c3-0000-4000-8000-000000000003"
    log_, keeper = logs.Log(own), MemoryKeeper()
    look = journal.looker(music)
    j = journal.Journal(now_ms=lambda: 0, name=lambda: "Laptop")
    rows = [look("LD/01.flac"), look("LD/02.flac")]
    j.attach(log_, keeper, ME, record=record.start("lib", own, ME, rows), look=look)
    changes.journal = j

    def listing(field, *values):
        songs = (("LD/01.flac", rows[0].hash),)
        made = tuple(listings.Row(v, (ME,), ((own, n + 9),), 0, songs, n == 0)
                     for n, v in enumerate(values))  # fmt: skip
        return listings.Listing(field.ljust(64, "0"), field, made, songs)

    def gone(full):
        os.remove(full)
        return True

    def choose(x, value, described):
        write = art.writer(lambda job: tags.save(job.path, job.changes), gone)
        out = choices.choose(x, value, music, lambda p, h: p, write, record=changes.recording(),
                             described=described, trash=gone).run()  # fmt: skip
        changes.clock_.advance(seconds=1)
        return out.entry

    def undone(name):
        with qtbot.waitSignal(changes.messageChanged, timeout=WAIT):
            changes.undo(name)
        qtbot.waitUntil(lambda: not changes.property("busy"), timeout=WAIT)
        return changes.property("message")["text"]

    said = lambda: [logs.read(keeper.entries[own, n]).kind  # noqa: E731
                    for n in range(1, log_.highest(own) + 1)]  # fmt: skip
    x = listing("setting", 30, 60)
    kept = choose(listings.Listing(x.id, "setting", x.rows, (), "a.b"), 30, "Kept 30 days")
    trashed = choose(listing("trash", "trash", "tags"), "trash", "Moved Small Hours to the trash")
    started(changes, qtbot)
    entry = next(r for r in changes.property("rows") if r.get("name") == kept)
    assert entry["text"] == "Kept 30 days" and entry["line"].endswith("0 files")
    assert undone(kept) == "Undone: Kept 30 days" and said()[-1] == "unsettle"
    assert undone(trashed) == "Undone: Moved Small Hours to the trash"
    assert said() == ["settle", "settle", "unsettle", "unsettle"]
    held = listings.Listing("d" * 64, "deletes", (listing("x", 1).rows[0],), (), "laptop")
    assert undone(choose(held, "keep", "Kept them")) == history_bridge.SETTLED
    j.detach()  # its settle no longer held
    again = choose(listing("trash", "trash", "tags"), "trash", "Moved it again")
    assert undone(again) == history_bridge.IN_TRASH
