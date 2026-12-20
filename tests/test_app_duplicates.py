"""The same song more than once in the running app (src/musikata/duplicates.py, and its group in
src/musikata/attention.py; R2.12, R2.11, L09-needs-attention, L30-review-copies,
L32-review-confirm): what a group of copies says, each copy's Trash and Delete, Review…, and Clean
up: at once, or asked first when a copy is deleted or none is kept; the files to the system's trash
or deleted for good, the kept copy given their plays and highest rating, one entry in the change
history whose Undo gives back the plays and rating and says the files stay in the trash or can't
come back.

Why: cleaning up takes files out of the user's library, and a deletion can't be undone, so it must
be the copies they chose, asked first where nothing could bring them back, naming them; the copy
kept must not lose what the others had (plays, rating), and Undo must put back all it can and say
what it can't."""

import dataclasses
import json
import os
import shutil
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import mutagen.id3
import mutagen.wave
import pytest
import tree
from fakes import FakeClock, FakeJournal, root_json, wav
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, tour
from musikata import duplicates as copies_app
from musikata.attention import AttentionModel, chips_of, heading_row, rows_of
from musikata.duplicates import (
    Duplicates,
    bar_text,
    copy_rows,
    description_of,
    details_text,
    done_text,
    footer_text,
    format_text,
    heading_text,
    lengths_text,
    move_tip,
    names_text,
    question_of,
    rate_text,
)
from musikata.history import ChangeHistory, gone_text, undone_text
from musikata_core import (
    attention,
    db,
    duplicates,
    history,
    playlists,
    ratings,
    rootfiles,
    scanner,
    settings,
)
from musikata_core import tags as tags_core
from musikata_core.attention import Entry
from musikata_core.duplicates import DELETE, KEEP, TRASH, Choice, Copy, Group, Plan
from musikata_core.headings import Heading, Page
from musikata_core.problems import Survey
from musikata_core.sync import apply
from musikata_core.tags import Outcome

ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
NOW = datetime(2026, 11, 26, 21, 0, tzinfo=UTC)
H1, H2 = "1" * 64, "2" * 64

FLAC = Copy(1, "Lumen Drift/Glass Harbor/04 - Signal Fires.flac", "flac", 1_411_200, 44100,
            258.4, H1, "k", "Signal Fires", "Lumen Drift", "Glass Harbor", 52, 5)  # fmt: skip
RIP = Copy(2, "_Incoming/new rips/Signal Fires.flac", "flac", 905_000, 44100, 258.4, H1, "k",
           "Signal Fires", "Lumen Drift", "", 3, 4)  # fmt: skip
M4A = Copy(3, "_Incoming/From Phone/Moonpull (radio).m4a", "aac", 256_000, 44100, 285.2, H2,
           "k", "Moonpull", "Lumen Drift", "", 6, 0)  # fmt: skip


def entry_of(*copies, likely=False, why=duplicates.LOSSLESS_WINS):
    return attention.copies_entry(Group(copies, likely, why))


# ---------- what a group and its copies say ----------


def test_a_copy_says_its_format_and_bit_rate_as_l09_does():
    """L09: FLAC · 44.1 kHz; L30: format and bit rate, its sample rate and length under them."""
    assert format_text(FLAC) == "FLAC · 44.1 kHz"
    assert format_text(M4A) == "AAC · 256 kbps"
    assert format_text(Copy(9, "x.opus", "opus", 160_400, 48000)) == "Opus · 160 kbps"
    assert format_text(Copy(9, "x.wav", "wav")) == "WAV"
    assert format_text(Copy(9, "x")) == ""
    assert rate_text(FLAC) == "FLAC · 1,411 kbps" and rate_text(M4A) == "AAC · 256 kbps"
    assert rate_text(Copy(9, "x.wav", "wav")) == "WAV" and rate_text(Copy(9, "x")) == ""
    assert details_text(FLAC) == "44.1 kHz · 4:18"
    assert details_text(Copy(9, "x")) == ""


def test_a_group_says_its_artist_lengths_and_whether_its_copies_are_exact():
    """L09: "Lumen Drift · 4:18", Exact; "Lumen Drift · 4:44 and 4:45", Likely; why, in the
    chip's tooltip (R2.12)."""
    exact = entry_of(FLAC, RIP)
    assert heading_text(exact) == "Lumen Drift · 4:18" and copies_app.badge_text(exact) == "Exact"
    assert copies_app.badge_tip(exact) == "Exact copies: the same audio"
    likely = entry_of(FLAC, M4A, likely=True)
    assert heading_text(likely) == "Lumen Drift · 4:18 and 4:45"
    assert copies_app.badge_text(likely) == "Likely"
    assert copies_app.badge_tip(likely) == (
        "Likely copies: the same artist and title, lengths within 2 seconds")  # fmt: skip
    assert lengths_text([FLAC, RIP, M4A, Copy(9, "x", length=59.0)]) == "0:59, 4:18 and 4:45"
    assert lengths_text([]) == "" and heading_text(Entry("same-song", "x")) == "Unknown artist"


def test_its_rows_put_the_copy_kept_first_with_why_and_the_checked_for_the_trash():
    """L30's rows, best first by R2.12's rule: Keep on the copy kept (its tooltip saying it takes
    the others' plays), Exact or Likely on the rest against it, each row's Trash and Delete as
    chosen, and why each ranks where it does; the pill moves as the toggles change."""
    e = entry_of(FLAC, M4A, RIP, likely=True)
    rows = copy_rows(e, duplicates.start(copies_app.group_of(e)))
    assert [(r["song"], r["state"], r["checked"], r["kept"], r["pill"]) for r in rows] == [
        (1, KEEP, False, True, "Keep"), (2, TRASH, True, False, "Exact"),
        (3, KEEP, False, False, "Likely"),
    ]  # fmt: skip
    first, rip, m4a = rows
    assert (first["pillTone"], first["pillTip"]) == ("accent", copies_app.KEEP_TIP)
    assert "takes the plays and highest rating" in first["pillTip"]
    assert (rip["pillTone"], rip["pillTip"]) == ("ok", copies_app.EXACT_TIP)
    assert (m4a["pillTone"], m4a["pillTip"]) == ("warn", copies_app.LIKELY_TIP)
    assert (first["rate"], first["details"], first["plays"], first["rating"]) == (
        "FLAC · 1,411 kbps", "44.1 kHz · 4:18", "52 plays", 5
    )  # fmt: skip
    assert (first["folder"], first["name"], first["format"]) == (
        "Lumen Drift/Glass Harbor", "04 - Signal Fires.flac", "FLAC · 44.1 kHz"
    )  # fmt: skip
    # exact copies' bit rates are one (R2.12): the FLAC kept wins on its plays
    assert [(r["why"], r["whyKept"]) for r in rows] == [
        ("More plays", True), ("Fewer plays", False), ("Lossy", False)
    ]  # fmt: skip
    # the FLAC on Delete: the rip kept takes the plays, the FLAC says what it had
    rows = copy_rows(e, Choice(delete=frozenset({1})))
    assert [(r["song"], r["state"], r["pill"], r["why"]) for r in rows] == [
        (1, DELETE, "Exact", "More plays"), (2, KEEP, "Keep", "Lossless"),
        (3, KEEP, "Likely", "Lossy"),
    ]  # fmt: skip
    # none kept: no Keep; the rest against the best
    rows = copy_rows(e, Choice(trash=frozenset({1, 2, 3})))
    assert [(r["pill"], r["kept"]) for r in rows] == [("", False), ("Exact", False),
                                                      ("Likely", False)]  # fmt: skip


def test_the_footer_says_what_will_happen_the_parts_that_apply():
    """L30's footer: what goes each way, what the kept copy will have once it has the others'
    plays and highest rating (the owner's decision, Dec 4 12:58 PM: the result, not what moves),
    and what Undo can and can't do; only the parts that apply."""
    both = Plan(FLAC, (RIP,), (M4A,), None, 61)
    assert footer_text(both) == (
        "1 to the trash · 1 deleted · the kept copy will have 61 plays and 5 stars · Undo puts"
        " back plays and ratings; deleted files can't come back"
    )
    assert footer_text(Plan(RIP, (M4A,), (), None, 9)) == (
        "1 to the trash · the kept copy will have 9 plays and 4 stars · Undo puts back plays and"
        " ratings"
    )
    assert footer_text(Plan(M4A, (RIP,), (), 4, 9)) == (
        "1 to the trash · the kept copy will have 9 plays and 4 stars · Undo puts back plays and"
        " ratings"
    )
    fresh = dataclasses.replace(M4A, plays=0, rating=0)
    assert footer_text(Plan(fresh, (dataclasses.replace(RIP, plays=0, rating=1),), (), 1, 0)) == (
        "1 to the trash · the kept copy will have 1 star · Undo puts back plays and ratings"
    )
    assert footer_text(Plan(fresh, (fresh,), (), None, 0)) == (
        "1 to the trash · Undo puts back plays and ratings"  # nothing to have
    )
    unplayed = dataclasses.replace(RIP, plays=0, rating=0)
    assert footer_text(Plan(FLAC, (), (unplayed,), None, 52)) == (
        "1 deleted · the kept copy will have 52 plays and 5 stars · Undo puts back plays and"
        " ratings; deleted files can't come back"
    )
    assert footer_text(Plan(None, (RIP,), (FLAC,), None, 0)) == (
        "1 to the trash · 1 deleted · no copy is kept · deleted files can't come back"
    )
    assert footer_text(Plan(None, (RIP, FLAC), (), None, 0)) == "2 to the trash · no copy is kept"
    assert footer_text(Plan(FLAC, (), (), None, 52)) == "Every copy is kept"


def test_clean_up_asks_first_naming_what_is_deleted_and_trashed_and_who_takes_the_plays():
    """L32: "Permanently delete 1 file?", the files deleted and those to the trash by their
    paths, and what the kept copy takes; none kept, that the song leaves the library with its
    plays and rating; its button red, Delete, or what it does when nothing is deleted."""
    q = question_of([Plan(FLAC, (RIP,), (M4A,), None, 61)])
    assert q == {
        "title": "Permanently delete 1 file?",
        "detail": "_Incoming/From Phone/Moonpull (radio).m4a is permanently deleted. The other"
        " copy, _Incoming/new rips/Signal Fires.flac, goes to the system's trash, and the copy"
        " kept will have 61 plays and 5 stars.",
        "yes": "Delete", "destructive": True,
    }  # fmt: skip
    q = question_of([Plan(FLAC, (), (RIP, M4A), None, 61)])
    assert q["title"] == "Permanently delete 2 files?"
    assert q["detail"] == (
        "_Incoming/new rips/Signal Fires.flac and _Incoming/From Phone/Moonpull (radio).m4a are"
        " permanently deleted. The copy kept will have 61 plays and 5 stars."
    )
    q = question_of([Plan(FLAC, (), (RIP,), None, 55)])
    assert q["detail"].endswith("The copy kept will have 55 plays and 5 stars.")
    q = question_of([Plan(None, (RIP, FLAC), (), None, 0)])
    assert (q["title"], q["yes"]) == ("Move 2 songs to the trash?", "Move to trash")
    assert q["detail"] == (
        "_Incoming/new rips/Signal Fires.flac and Lumen Drift/Glass Harbor/04 - Signal Fires.flac"
        " go to the system's trash. No copy is kept: the song leaves the library with its plays"
        " and rating."
    )
    q = question_of([Plan(None, (), (RIP, FLAC), None, 0)])
    assert q["detail"].endswith("No copy is kept: the song leaves the library with its plays"
                                " and rating.")  # fmt: skip
    # the bar's, over several groups
    q = question_of([
        Plan(FLAC, (RIP,), (), None, 55), Plan(M4A, (RIP, FLAC), (), 5, 61),
        Plan(None, (M4A,), (), None, 0), Plan(None, (FLAC,), (), None, 0),
    ])  # fmt: skip
    assert q["title"] == "Move 5 songs to the trash?"
    assert q["detail"].endswith(  # several groups: each its own
        "and 3 more go to the system's trash, and each copy kept will have its group's plays and"
        " highest rating. No copy of 2 songs is kept: they leave the library with their plays and"
        " ratings."
    )
    assert q["detail"].endswith("No copy of 2 songs is kept: they leave the library with their"
                                " plays and ratings.")  # fmt: skip
    assert names_text(["a", "b", "c", "d"]) == "a, b and 2 more" and names_text([]) == ""


def test_the_bar_the_entry_and_the_message_name_what_went():
    """L09's bar, the change history's entry (R4.9) and the message after (R6.7, R2.11): what
    went each way, what didn't and why, and what Undo can't do."""
    assert bar_text(1) == "1 copy to the trash" and bar_text(3) == "3 copies to the trash"
    assert bar_text(1, 1) == "1 to the trash · 1 deleted" and bar_text(0, 2) == "2 deleted"
    assert move_tip(2) == "Move the 2 copies checked to the trash"
    assert move_tip(1) == "Move the 1 copy checked to the trash" and move_tip(0) == ""
    one = Plan(FLAC, (RIP,), (), None, 55)
    assert description_of([one], 1) == "Signal Fires: 1 to the trash"
    assert description_of([one], 1, 1) == "Signal Fires: 1 to the trash · 1 deleted"
    assert description_of([Plan(None, (), (M4A,), None, 0)], 0, 1) == "Moonpull: 1 deleted"
    assert description_of([one, one], 3) == "Copies of 2 songs: 3 to the trash"
    assert done_text(2, 0, []) == (
        "Moved 2 songs to the trash. The copies kept have their plays and rating; Undo can't"
        " take files out of the trash"
    )
    assert done_text(1, 1, []) == (
        "Moved 1 song to the trash and deleted 1 song. The copies kept have their plays and"
        " rating; Undo can't take files out of the trash; deleted files can't come back"
    )
    assert done_text(0, 1, [], kept=False) == "Deleted 1 song. Deleted files can't come back"
    assert done_text(1, 0, [], kept=False) == (
        "Moved 1 song to the trash. Undo can't take files out of the trash"
    )
    assert done_text(1, 0, [("b.mp3", "couldn't be moved to the trash"), ("c", "x")]) == (
        "Moved 1 song to the trash; b.mp3 couldn't be moved to the trash, and 1 more. The copies"
        " kept have their plays and rating; Undo can't take files out of the trash"
    )
    in_use = "wasn't deleted: it is open in another program; close it there, then try again"
    assert done_text(0, 0, [("b.mp3", in_use)]) == f"Nothing was cleaned up: b.mp3 {in_use}"
    assert done_text(0, 0, [("gone.wav", "isn't there any more")]) == (
        "Nothing was cleaned up: gone.wav isn't there any more"
    )
    assert done_text(0, 0, []) == "Nothing was cleaned up"
    # what was done after the files went, when a step of it failed
    assert done_text(1, 0, [], listed=True) == (
        "Moved 1 song to the trash. It stays listed until the library's next scan. The copies"
        " kept have their plays and rating; Undo can't take files out of the trash"
    )
    assert done_text(1, 1, [], listed=True, plays=False) == (
        "Moved 1 song to the trash and deleted 1 song. They stay listed until the library's next"
        " scan. The copies kept have their rating, but moving their plays to them failed; Undo"
        " can't take files out of the trash; deleted files can't come back"
    )
    assert done_text(2, 0, [], rating=False) == (
        "Moved 2 songs to the trash. The copies kept have their plays, but writing their rating"
        " failed; Undo can't take files out of the trash"
    )
    assert done_text(1, 0, [], plays=False, rating=False) == (
        "Moved 1 song to the trash. Moving their plays to the copies kept and writing their"
        " rating failed; Undo can't take files out of the trash"
    )
    assert undone_text(Outcome(), "Signal Fires", in_trash=1) == (
        "Undone: Signal Fires; 1 file moved to the trash stays there"
    )
    assert undone_text(Outcome(), "x", in_trash=2).endswith("2 files moved to the trash stay there")
    assert undone_text(Outcome(), "x", in_trash=1, deleted=2) == (
        "Undone: x; 1 file moved to the trash stays there; 2 files deleted can't come back"
    )
    assert gone_text(1, 0) == "Undo can't take files out of the trash"
    assert gone_text(0, 1) == "Undo can't bring back files deleted for good"
    assert gone_text(2, 1) == (
        "Undo can't take files out of the trash or bring back files deleted for good"
    )


def test_needs_attention_lists_the_groups_of_copies_first_with_their_chip():
    """L09: Copies a chip of its own, first after All; each group of copies a heading, "Same song
    more than once · Signal Fires · 2 files", with Review… (a wrench) and Ignore, its copies the
    songs under it."""
    e = entry_of(FLAC, RIP)
    h = Heading(e, (1, 2))
    row = heading_row(h)
    assert (row["title"], row["line"]) == ("Same song more than once", "Signal Fires · 2 files")
    assert [(a["name"], a["icon"]) for a in row["actions"]] == [("review", "wrench"),
                                                               ("ignore", "earOff")]  # fmt: skip
    assert row["actions"][0]["tip"] == "Choose which of the 2 copies to keep"
    chips = chips_of({"all": 3, "copies": 3}, "copies")
    assert [c["label"] for c in chips][:2] == ["All (3)", "Copies (3)"] and chips[1]["chosen"]
    assert rows_of([h], ()) == [("head", 0, -1), ("song", 0, 1), ("song", 0, 2)]


# ---------- the choice, in Needs attention's list ----------


def found(entries):
    """A survey of `entries` and its page, each a heading over its copies."""
    page = Page(tuple(Heading(e, tuple(c.song for c in e.copies)) for e in entries))
    return Survey(tuple(entries)), page


def model_of(entries):
    model = AttentionModel(lambda: None)
    model._found(model._generation, found(entries))
    model.choose("copies")
    return model


def test_a_groups_choice_is_kept_changed_by_its_rows_and_review_and_cleared(qapp):
    """R2.12: each copy kept, to the trash or deleted; the list's checkbox sends one to the trash
    or keeps it, Review…'s toggles either way; the bar's count, words and button; a group found
    again keeps its choice while its copies are there."""
    exact, likely = entry_of(FLAC, RIP), entry_of(RIP, M4A, likely=True)
    likely = dataclasses.replace(likely, about="other")
    model = model_of([exact, likely])
    assert model.property("checkedCount") == 1 and model.property("barText") == (
        "1 copy to the trash"
    )
    assert model.property("moveTip") == "Move the 1 copy checked to the trash"
    assert model.property("moveLabel") == "Move to trash"
    row = next(i for i in range(model.rowCount()) if model.entry_at(i) is not None)
    model.toggleCopy(row, 2)
    assert model.property("checkedCount") == 0 and model.property("moveTip") == ""
    model.toggleCopy(row, 1)  # the copy kept sent to the trash: its exact copy takes its plays
    assert model.choice_of(exact) == Choice(trash=frozenset({1}))
    model.toggle_copy(exact.about, 1, DELETE)  # Review…'s Delete: Trash off
    assert model.choice_of(exact) == Choice(delete=frozenset({1}))
    assert model.property("barText") == "1 deleted" and model.property("moveLabel") == "Clean up"
    assert model.property("moveTip") == "Clean up the 1 copy checked"
    model.toggleCopy(row, 1)  # the list's checkbox on a copy deleted: kept
    assert model.choice_of(exact) == Choice()
    model.toggle_copy(exact.about, 1, DELETE)
    model.toggleCopy(row, 99)
    model.toggleCopy(-1, 1)
    model.toggle_copy("gone", 1, TRASH)
    model.check_copy("gone", 1)
    model.set_choice("gone", Choice())
    assert model.choice_of(exact) == Choice(delete=frozenset({1}))
    entries = [model.entry_at(i) for i in range(model.rowCount())]
    other = next(i for i, e in enumerate(entries) if e is not None and e.about == "other")
    model.toggleCopy(other, 3)
    assert [(a, [c.song for c in p.gone]) for a, p in model.checked_plans()] == [
        (exact.about, [1]), ("other", [3])
    ]  # fmt: skip
    model._found(model._generation, found((exact, likely)))  # found again: kept
    assert model.choice_of(exact) == Choice(delete=frozenset({1}))
    # its copy going no longer of it: anew
    changed = dataclasses.replace(entry_of(RIP, M4A, likely=True), about=exact.about)
    model._found(model._generation, found((changed, likely)))
    assert model.choice_of(model.entry_of(exact.about)) == Choice()
    assert model.entry_titled("Signal Fires").about == exact.about
    assert model.entry_titled("Nothing") is None and model.entry_of("nothing") is None
    model.set_choice("other", Choice(delete=frozenset({2})))
    model.clearChecked()
    assert model.checked() == 0


# ---------- moving the others to the trash, and Undo ----------


def tag(path, artist, title, album=None):
    """The artist and title tagged; with `album`, the album artist, the album and track 4 too, so
    the tags match the path `Lumen Drift/<album>/04 - <title>` (R3.9)."""
    f = mutagen.wave.WAVE(str(path))
    if f.tags is None:
        f.add_tags()
    f.tags.add(mutagen.id3.TPE1(encoding=3, text=artist))
    f.tags.add(mutagen.id3.TIT2(encoding=3, text=title))
    if album:
        f.tags.add(mutagen.id3.TPE2(encoding=3, text=artist))
        f.tags.add(mutagen.id3.TALB(encoding=3, text=album))
        f.tags.add(mutagen.id3.TRCK(encoding=3, text="4"))
    f.save()


@pytest.fixture
def root(tmp_path):
    """Signal Fires filed and an exact copy of it, Moonpull filed and a likely copy of it, as
    WAVs scanned, rated (in ratings.json) and played on this computer: (root, index, paths). The
    filed ones' tags match their paths (R3.9)."""
    music = tmp_path / "Music"
    (music / ".musikata").mkdir(parents=True)
    paths = {
        "signal": music / "Lumen Drift" / "Glass Harbor" / "04 - Signal Fires.wav",
        "rip": music / "_Incoming" / "Signal Fires.wav",
        "moon": music / "Lumen Drift" / "Tide Tables" / "04 - Moonpull.wav",
        "radio": music / "_Incoming" / "Moonpull (radio).wav",
    }
    for name, seed, title in (("signal", 4, "Signal Fires"), ("rip", 4, "Signal Fires"),
                              ("moon", 5, "Moonpull"), ("radio", 6, "Moonpull")):  # fmt: skip
        wav(paths[name], seed)
        album = {"signal": "Glass Harbor", "moon": "Tide Tables"}.get(name)
        tag(paths[name], "Lumen Drift", title, album)
    index = db.Index(str(tmp_path / "musikata.db"))
    with ThreadPoolExecutor(1) as pool:
        scanner.scan(str(music), index, pool, hold=False)
    clock = FakeClock(NOW)
    w = ratings.Writing(str(music), index, write_file, True, clock)
    w(tags_core.Job(str(paths["rip"]), {"rating": 5}))
    w(tags_core.Job(str(paths["moon"]), {"rating": 2}))
    w(tags_core.Job(str(paths["radio"]), {"rating": 4}))
    ids = dict(index.read().execute("SELECT path, id FROM song"))
    rel = {k: scanner.path_under(str(music), str(p)) for k, p in paths.items()}

    def play(c):
        for name, n in (("signal", 5), ("rip", 2), ("moon", 3), ("radio", 4)):
            for _ in range(n):
                rootfiles.count(c, ME, ids[rel[name]], NOW)

    index.write(play).result()
    yield str(music), index, {k: str(p) for k, p in paths.items()}, rel, ids
    index.close()


def trash_of(*songs):
    """The choice of these copies to the trash, the rest kept."""
    return Choice(trash=frozenset(songs))


def write_file(job):
    return tags_core.save(job.path, job.changes, audio_hash=scanner.audio_hash)


class Trash:
    """The system's trash, as a folder: a file moved there, or not when `refuse` names it."""

    def __init__(self, folder, refuse=()):
        self.folder, self.refuse, self.moved = folder, set(refuse), []

    def __call__(self, path):
        if os.path.basename(path) in self.refuse:
            return False
        os.makedirs(self.folder, exist_ok=True)
        to = os.path.join(self.folder, os.path.basename(path))
        shutil.move(path, to)
        self.moved.append(path)
        return to  # where it went, as art.to_trash_at says


def plays_of(index):
    """Runs a change on this computer's rows (rootfiles.Keeping.change), on the index directly."""

    def change(fn):
        return index.write(lambda c: fn(c, ME))

    return change


def history_of(music, index, w):
    h = ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop", settings.RootTags(),
                      executor=ThreadPoolExecutor(1), watching=False, message_ms=60_000, write=w,
                      look=history.looking(w.kept))  # fmt: skip
    h.plays = copies_app.plays_back(plays_of(index), lambda: ME)
    return h


def test_moving_the_others_gives_the_kept_copy_their_plays_and_rating_in_one_entry(root, tmp_path):
    """R2.12: the copies checked go to the trash and out of the index; the kept copy takes their
    plays (summed, this computer's) and their highest rating when higher (as ratings are
    written: here ratings.json); one entry names the rating, the plays and the files moved."""
    music, index, paths, rel, ids = root
    found = {g.kept.title: g for g in duplicates.found(index.read())}
    signal, moon = found["Signal Fires"], found["Moonpull"]
    assert [c.path for c in signal.copies] == [rel["signal"], rel["rip"]]
    assert moon.likely and [c.path for c in moon.copies] == [rel["moon"], rel["radio"]]
    trash = Trash(str(tmp_path / "Trash"))
    clock = FakeClock(NOW)
    w = ratings.Writing(music, index, write_file, True, clock)
    rec = history.Recording(music, lambda: ME, clock, kept=w.kept)
    plans = [duplicates.plan(signal, trash_of(ids[rel["rip"]])),
             duplicates.plan(moon, trash_of(ids[rel["radio"]]))]  # fmt: skip
    out = copies_app.move(music, plans, trash, copies_app.remover(music, index), w, rec,
                          plays_of(index))  # fmt: skip
    assert [c.path for c in out.trashed] == [rel["rip"], rel["radio"]] and out.failed == []
    assert out.plays == 6 and not os.path.exists(paths["rip"]) and os.path.exists(paths["signal"])
    c = index.read()
    assert {p for (p,) in c.execute("SELECT path FROM song")} == {rel["signal"], rel["moon"]}
    assert rootfiles.totals(c, [ids[rel["signal"]], ids[rel["moon"]]]) == {
        ids[rel["signal"]]: 7, ids[rel["moon"]]: 7
    }  # fmt: skip
    assert w.kept(paths["signal"]) == 5 and w.kept(paths["moon"]) == 4
    entry = history.read(history.folder_of(music), out.outcome.entry)
    assert (entry.action, entry.description) == ("copies", "Copies of 2 songs: 2 to the trash")
    assert [(f.path, f.fields()) for f in entry.files] == [
        (rel["signal"], ["rating", "plays"]), (rel["rip"], ["trashed"]),
        (rel["moon"], ["rating", "plays"]), (rel["radio"], ["trashed"]),
    ]  # fmt: skip
    # nothing to move, or the history off: nothing kept
    assert copies_app.move(music, [], trash, lambda p: None, w, None).outcome.entry is None


def test_a_copy_that_cant_go_to_the_trash_stays_with_its_plays_and_rating(root, tmp_path):
    music, index, paths, rel, ids = root
    signal = next(g for g in duplicates.found(index.read()) if not g.likely)
    trash = Trash(str(tmp_path / "Trash"), refuse={"Signal Fires.wav"})
    w = ratings.Writing(music, index, write_file, True, FakeClock(NOW))
    gone = Copy(99, "_Incoming/gone.wav")
    plan = Plan(signal.kept, (*signal.copies[1:], gone), (), 5, 0)
    out = copies_app.move(music, [plan], trash, copies_app.remover(music, index), w, None,
                          plays_of(index))  # fmt: skip
    assert out.trashed == [] and out.failed == [
        ("Signal Fires.wav", "couldn't be moved to the trash"), ("gone.wav", "isn't there any more")
    ]  # fmt: skip
    assert os.path.exists(paths["rip"]) and w.kept(paths["signal"]) == 0
    assert rootfiles.totals(index.read(), [ids[rel["signal"]]]) == {ids[rel["signal"]]: 5}


def test_a_move_whose_entry_cant_be_written_moves_nothing(root, tmp_path):
    """R4.9, A3.5: the entry, the copies going, the plays foreseen and the rating, is written
    before anything changes; when it can't be, no copy goes, no play moves, no rating is
    written."""
    music, index, paths, rel, ids = root
    signal = next(g for g in duplicates.found(index.read()) if not g.likely)
    with open(history.folder_of(music), "w") as f:
        f.write("a file where the folder should be")
    trash = Trash(str(tmp_path / "Trash"))
    w = ratings.Writing(music, index, write_file, True, FakeClock(NOW))
    rec = history.Recording(music, lambda: ME, FakeClock(NOW), kept=w.kept)
    plan = duplicates.plan(signal, trash_of(ids[rel["rip"]]))
    out = copies_app.move(music, [plan], trash, copies_app.remover(music, index), w, rec,
                          plays_of(index))  # fmt: skip
    assert out.outcome.refused == history.UNKEPT and out.trashed == [] and trash.moved == []
    assert os.path.exists(paths["rip"]) and w.kept(paths["signal"]) == 0
    assert rootfiles.totals(index.read(), [ids[rel["signal"]], ids[rel["rip"]]]) == {
        ids[rel["signal"]]: 5, ids[rel["rip"]]: 2
    }  # fmt: skip


def test_undo_passes_by_the_plays_of_a_copy_that_didnt_go(root, tmp_path):
    """A3.5: the entry names every copy going, written first; one that couldn't go keeps its
    plays, and Undo gives back only the plays that moved."""
    music, index, paths, rel, ids = root
    signal = next(g for g in duplicates.found(index.read()) if not g.likely)
    moon = next(g for g in duplicates.found(index.read()) if g.likely)
    trash = Trash(str(tmp_path / "Trash"), refuse={"Moonpull (radio).wav"})
    clock = FakeClock(NOW)
    w = ratings.Writing(music, index, write_file, True, clock)
    rec = history.Recording(music, lambda: ME, clock, kept=w.kept)
    plans = [duplicates.plan(signal, trash_of(ids[rel["rip"]])),
             duplicates.plan(moon, trash_of(ids[rel["radio"]]))]  # fmt: skip
    out = copies_app.move(music, plans, trash, copies_app.remover(music, index), w, rec,
                          plays_of(index))  # fmt: skip
    assert [c.path for c in out.trashed] == [rel["rip"]] and out.plays == 2
    entry = history.read(history.folder_of(music), out.outcome.entry)
    assert rel["radio"] in [f.path for f in entry.files]  # written ahead: named, though it stayed
    totals = rootfiles.totals(index.read(), [ids[rel["moon"]], ids[rel["radio"]]])
    assert totals == {ids[rel["moon"]]: 3, ids[rel["radio"]]: 4}
    p = history.plan(entry, music, history.finder(index.read()), look=history.looking(w.kept))
    back = copies_app.plays_back(plays_of(index), lambda: ME)
    history.undo(p, music, True, w, None, plays=back)
    mine = {e.path: e.count for e in rootfiles.own(index.read(), ME)}
    assert (mine[rel["moon"]], mine[rel["radio"]]) == (3, 4)  # nothing taken from the kept one
    assert mine[rel["signal"]] == 7  # the rip's given back, standing for its exact copy (A2.8)


def ask_and_move(d, qtbot, about=None):
    """Clean up (or, `about`, the bar's Move to trash) asked and answered: done once it ends."""
    d.clean() if about is None else d.moveChecked()
    assert d.property("question")["title"]
    with qtbot.waitSignal(d.changed, timeout=WAIT, check_params_cb=lambda: not d.property(
            "moving")):  # fmt: skip
        d.answer(True)


def clean_now(d, qtbot):
    """Clean up when it asks nothing: done once it ends."""
    with qtbot.waitSignal(d.changed, timeout=WAIT, check_params_cb=lambda: not d.property(
            "moving")):  # fmt: skip
        d.clean()
    assert d.property("question") == {}


class Deleter:
    """organize.delete, noting what it deleted; refusing, with why, the names in `refuse`."""

    def __init__(self, refuse=()):
        self.refuse, self.deleted = set(refuse), []

    def __call__(self, path):
        if os.path.basename(path) in self.refuse:
            raise tags_core.WriteError(path, "it is open in another program; close it there, then"
                                             " try again")  # fmt: skip
        os.remove(path)
        self.deleted.append(path)


def make(music, index, tmp_path, qtbot, available=lambda: True, **kw):
    w = ratings.Writing(music, index, write_file, True, FakeClock(NOW))
    h = history_of(music, index, w)
    model = AttentionModel(index.read)
    model.refresh()
    done = []
    kw.setdefault("delete", Deleter())
    d = Duplicates(music, model, w, copies_app.remover(music, index), h, plays=plays_of(index),
                   trash=Trash(str(tmp_path / "Trash")), done=lambda: done.append(1),
                   executor=ThreadPoolExecutor(1), available=available, **kw)  # fmt: skip
    d.model_, d.history_, d.done_, d.w_ = model, h, done, w
    return d


def test_clean_up_moves_to_the_trash_at_once_and_undo_gives_back_the_plays_and_rating(
    root, tmp_path, qtbot
):
    """R2.12, R2.11 through the bridge: Review… opens the group, its rows' Trash and Delete
    changeable; Clean up waits until a copy goes, then, nothing deleted and a copy kept, acts at
    once; its message offers Undo and says the files stay in the trash; Undo gives back the plays
    and the rating, and says so too."""
    music, index, paths, rel, ids = root
    root_json(music)
    d = make(music, index, tmp_path, qtbot)
    model, h = d.model_, d.history_
    try:
        moon = model.entry_titled("Moonpull")
        assert d.property("opened") is False and d.property("rows") == []
        assert (d.property("title"), d.property("about"), d.property("footer")) == ("", "", "")
        d.open(moon)
        assert d.property("opened") and d.property("title") == "Copies of Moonpull"
        assert d.property("about") == "Lumen Drift · 0:00"
        assert [r["state"] for r in d.property("rows")] == [KEEP, KEEP]  # likely: kept
        assert d.property("footer") == "Every copy is kept"
        assert d.property("cleanLabel") == "Clean up"
        assert d.property("cleanLater") == "Turn on Trash or Delete on a copy first"
        assert (d.property("trashTip"), d.property("deleteTip"), d.property("ignoreTip")) == (
            copies_app.TRASH_TIP, "Permanently delete the file. This action is not undoable",
            "These aren't copies: ignore them until a file changes",
        )  # fmt: skip
        d.clean()  # nothing going: nothing done
        assert d.property("question") == {} and os.path.exists(paths["radio"])
        d.toggle(ids[rel["radio"]], TRASH)
        d.toggle(ids[rel["radio"]], "keep")  # not a toggle: nothing
        assert d.property("cleanLater") == ""
        assert d.property("footer") == (
            "1 to the trash · the kept copy will have 7 plays and 4 stars · Undo puts back plays"
            " and ratings"
        )
        h.journal = journal = FakeJournal()  # a paired library: logged for sync (A8.10)
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            clean_now(d, qtbot)
        assert not d.property("opened") and not os.path.exists(paths["radio"])
        assert h.property("message")["text"].endswith("Undo can't take files out of the trash")
        ((where, saved),) = journal.saved_  # one save: the copy gone and the rating written
        assert where == music and [type(w).__name__ for w in saved] == ["Trashed", "Written"]
        assert (saved[0].path, saved[1].path) == (paths["radio"], paths["moon"])
        (kept,) = apply.load_binned(music)  # where the trash put it, kept for sync (A8.14)
        assert (kept.path, kept.hash) == (rel["radio"], saved[0].hash)
        assert kept.trash == os.path.join(str(tmp_path / "Trash"), os.path.basename(paths["radio"]))
        moon_id = ids[rel["moon"]]
        assert rootfiles.totals(index.read(), [moon_id]) == {moon_id: 7}
        assert d.w_.kept(paths["moon"]) == 4
        qtbot.waitUntil(lambda: index.read().execute("SELECT COUNT(*) FROM change").fetchone()[0]
                        == 1, timeout=WAIT)  # fmt: skip
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoMessage()
        qtbot.waitUntil(lambda: "Undone" in h.property("message").get("text", ""), timeout=WAIT)
        assert h.property("message")["text"] == (
            "Undone: Moonpull: 1 to the trash; 1 file moved to the trash stays there"
        )
        assert rootfiles.totals(index.read(), [moon_id]) == {moon_id: 3}
        assert d.w_.kept(paths["moon"]) == 2
        mine = {e.path: e.count for e in rootfiles.own(index.read(), ME)}
        assert mine[rel["radio"]] == 4  # waiting for its file to come back from the trash
        # Undo on the file in the trash alone: nothing to undo, and the message says why
        (name,) = [
            n for (n,) in index.read().execute("SELECT name FROM change WHERE undoes IS NULL")
        ]
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoFile(name, 1)
        assert h.property("message")["text"] == "Undo can't take files out of the trash"
        assert not h.property("busy")
    finally:
        d.shut()
        h.close()


def test_a_copy_on_delete_is_asked_about_first_then_deleted_and_undo_says_it_cant_come_back(
    root, tmp_path, qtbot
):
    """R2.12's Delete (L32): Clean up asks first, Cancel and Esc doing nothing; Delete deletes the
    file for good, the kept copy taking its plays and rating, all one entry; Undo gives those
    back and says the file deleted can't come back."""
    music, index, paths, rel, ids = root
    d = make(music, index, tmp_path, qtbot)
    model, h = d.model_, d.history_
    try:
        signal = model.entry_titled("Signal Fires")
        d.open(signal)
        assert [r["state"] for r in d.property("rows")] == [KEEP, TRASH]  # exact: on Trash
        d.toggle(ids[rel["rip"]], DELETE)
        assert [r["state"] for r in d.property("rows")] == [KEEP, DELETE]
        assert d.property("footer") == (
            "1 deleted · the kept copy will have 7 plays and 5 stars · Undo puts back plays and"
            " ratings; deleted files can't come back"
        )
        d.clean()
        q = d.property("question")
        assert (q["title"], q["yes"], q["destructive"]) == ("Permanently delete 1 file?",
                                                            "Delete", True)  # fmt: skip
        assert q["detail"] == (
            "_Incoming/Signal Fires.wav is permanently deleted. The copy kept will have 7 plays and"
            " 5 stars."
        )
        d.close()  # Esc on the question: it closes, the dialog stays
        assert d.property("question") == {} and d.property("opened")
        d.clean()
        d.answer(False)
        assert os.path.exists(paths["rip"]) and d.property("opened")
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            ask_and_move(d, qtbot)
        assert d._delete.deleted == [paths["rip"]]
        assert not os.path.exists(paths["rip"]) and not (tmp_path / "Trash").exists()
        assert h.property("message")["text"] == (
            "Deleted 1 song. The copies kept have their plays and rating; deleted files can't"
            " come back"
        )
        signal_id = ids[rel["signal"]]
        assert rootfiles.totals(index.read(), [signal_id]) == {signal_id: 7}
        assert d.w_.kept(paths["signal"]) == 5
        qtbot.waitUntil(lambda: index.read().execute("SELECT COUNT(*) FROM change").fetchone()[0]
                        == 1, timeout=WAIT)  # fmt: skip
        (name,) = [n for (n,) in index.read().execute("SELECT name FROM change")]
        entry = history.read(history.folder_of(music), name)
        assert (entry.description, [(f.path, f.fields()) for f in entry.files]) == (
            "Signal Fires: 1 deleted",
            [(rel["signal"], ["rating", "plays"]), (rel["rip"], ["deleted"])],
        )  # fmt: skip
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoMessage()
        qtbot.waitUntil(lambda: "Undone" in h.property("message").get("text", ""), timeout=WAIT)
        assert h.property("message")["text"] == (
            "Undone: Signal Fires: 1 deleted; 1 file deleted can't come back"
        )
        mine = {e.path: e.count for e in rootfiles.own(index.read(), ME)}
        assert mine[rel["signal"]] == 7  # the rip's given back, standing for its exact copy (A2.8)
        assert d.w_.kept(paths["signal"]) == 0
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            h.undoFile(name, 1)  # the file deleted alone: nothing to undo
        assert h.property("message")["text"] == "Undo can't bring back files deleted for good"
    finally:
        d.shut()
        h.close()


def test_with_no_copy_kept_clean_up_asks_and_the_song_leaves_with_its_plays_and_rating(
    root, tmp_path, qtbot
):
    """R2.12: every copy going asks first, saying the song leaves the library with its plays and
    rating; nobody takes them, and playlists naming the copies keep their entries, missing
    (R8.7)."""
    music, index, paths, rel, ids = root
    os.makedirs(os.path.join(music, "Playlists"), exist_ok=True)
    with open(os.path.join(music, "Playlists", "Mix.m3u8"), "w", encoding="utf-8") as f:
        f.write(f"../{rel['moon']}\n")
    store = playlists.Store(music, index)
    playlists.refresh(music, index, {"Playlists": [playlists.Found("Mix.m3u8", 1, 1)]},
                      lambda folder: True)  # fmt: skip
    d = make(music, index, tmp_path, qtbot, repoint=store.repoint)
    model, h = d.model_, d.history_
    try:
        d.open(model.entry_titled("Moonpull"))
        d.toggle(ids[rel["moon"]], TRASH)
        d.toggle(ids[rel["radio"]], DELETE)
        assert d.property("footer") == (
            "1 to the trash · 1 deleted · no copy is kept · deleted files can't come back"
        )
        assert [r["pill"] for r in d.property("rows")] == ["", "Likely"]
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            ask_and_move(d, qtbot)
        assert not os.path.exists(paths["moon"]) and not os.path.exists(paths["radio"])
        assert h.property("message")["text"] == (
            "Moved 1 song to the trash and deleted 1 song. Undo can't take files out of the"
            " trash; deleted files can't come back"
        )
        mine = {e.path: e.count for e in rootfiles.own(index.read(), ME)}
        assert (mine[rel["moon"]], mine[rel["radio"]]) == (3, 4)  # kept in the play file
        named = [p for (p,) in index.read().execute("SELECT path FROM playlist_entry")]
        assert named == [rel["moon"]]  # missing now (R8.7), never pointed elsewhere
    finally:
        d.shut()
        h.close()


def test_a_copy_that_cant_be_deleted_stays_and_says_why(root, tmp_path, qtbot):
    """organize.delete's failure (a file open in another program): the copy stays with its
    plays and rating, and the message names it and why."""
    music, index, paths, rel, ids = root
    d = make(music, index, tmp_path, qtbot, delete=Deleter(refuse={"Signal Fires.wav"}))
    model, h = d.model_, d.history_
    try:
        d.open(model.entry_titled("Signal Fires"))
        d.toggle(ids[rel["rip"]], DELETE)
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            ask_and_move(d, qtbot)
        assert os.path.exists(paths["rip"]) and d.property("opened")
        assert h.property("message")["text"] == (
            "Nothing was cleaned up: Signal Fires.wav wasn't deleted: it is open in another"
            " program; close it there, then try again"
        )
        signal_id = ids[rel["signal"]]
        assert rootfiles.totals(index.read(), [signal_id]) == {signal_id: 5}
    finally:
        d.shut()
        h.close()


def test_reviews_folder_link_and_ignore_reach_the_window(root, tmp_path, qtbot):
    """L30: a folder's link closes the dialog and shows the file in Folders, and Ignore dismisses
    the group, closing the dialog; each does nothing without its part. (Its ▶ is a preview,
    R7.11: test_app_previews.)"""
    music, index, paths, rel, ids = root
    d = make(music, index, tmp_path, qtbot)
    shown, ignored = [], []
    try:
        signal = d.model_.entry_titled("Signal Fires")
        d.showFile(rel["rip"])
        d.ignore()  # nothing open: nothing
        d.show, d.dismiss = shown.append, ignored.append
        d.open(signal)
        d.showFile(rel["rip"])
        assert shown == [rel["rip"]] and not d.property("opened")
        d.open(signal)
        d.ignore()
        assert [e.about for e in ignored] == [signal.about] and not d.property("opened")
    finally:
        d.shut()
        d.history_.close()


def test_the_bars_move_takes_every_groups_checked_and_waits_for_the_root(root, tmp_path, qtbot):
    music, index, paths, rel, ids = root
    there = {"on": False}
    d = make(music, index, tmp_path, qtbot, available=lambda: there["on"])
    model, h = d.model_, d.history_
    try:
        assert model.checked() == 1  # the exact copy, on Trash at first
        d.moveChecked()  # the root isn't there: nothing asked, the message says why
        assert d.property("question") == {}
        assert h.property("message")["text"] == copies_app.NOT_THERE
        there["on"] = True
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            ask_and_move(d, qtbot, about="all")  # asked though nothing is deleted (R2.11)
        assert not os.path.exists(paths["rip"]) and os.path.exists(paths["radio"])
        assert d.done_ == [1]  # no rating written: the lists read again
        assert h.property("message")["text"].startswith("Moved 1 song to the trash")
        d.answer(True)  # no question open: nothing
        d.close()
        assert not d.property("opened")
    finally:
        d.shut()
        h.close()


def test_the_tour_opens_a_groups_review_and_its_question_then_puts_the_choice_back(
    root, tmp_path, qtbot
):
    music, index, paths, rel, ids = root
    d = make(music, index, tmp_path, qtbot)
    try:
        signal = d.model_.entry_titled("Signal Fires")
        d.go({"view": "attention", "review": "Signal Fires"})  # the group, not its question
        assert d.property("opened") and d.property("question") == {}
        d.go({"view": "attention", "review": "Signal Fires", "confirm": True})
        assert d.property("opened") and d.property("question")["title"] == (
            "Permanently delete 1 file?"
        )
        assert d.model_.choice_of(signal) == Choice(delete=frozenset({ids[rel["rip"]]}))
        d.go({"view": "albums"})
        assert not d.property("opened") and d.property("question") == {}
        assert d.model_.choice_of(signal) == Choice(trash=frozenset({ids[rel["rip"]]}))
        d.go({"view": "attention", "review": "Nothing"})
        assert not d.property("opened")
        d.go({"view": "albums"})
    finally:
        d.shut()
        d.history_.close()
    assert not d._available()


class Held:
    """An executor that keeps the jobs it is given until `run` runs them, here."""

    def __init__(self):
        self.jobs = []

    def submit(self, fn):
        self.jobs.append(fn)

    def run(self):
        while self.jobs:
            self.jobs.pop(0)()

    def shutdown(self, wait=True):
        pass


def test_while_a_clean_up_goes_on_the_dialog_says_so_and_one_that_did_nothing_stays_open(
    root, tmp_path, qtbot
):
    """R2.12: the dialog says a clean-up is going on and starts no other until it ends; one that
    moved nothing leaves the dialog open on its copies; one that ends after the window closed
    changes nothing."""
    music, index, paths, rel, ids = root
    held = Held()
    w = ratings.Writing(music, index, write_file, True, FakeClock(NOW))
    h = history_of(music, index, w)
    model = AttentionModel(index.read)
    model.refresh()
    trash = Trash(str(tmp_path / "Trash"), refuse={"Signal Fires.wav"})
    d = Duplicates(music, model, w, copies_app.remover(music, index), h, plays=plays_of(index),
                   trash=trash, executor=held)  # fmt: skip
    try:
        d.toggle(ids[rel["rip"]], TRASH)  # no group open: nothing changed or done
        d.clean()
        assert d.property("question") == {} and model.checked() == 1
        d.open(model.entry_titled("Signal Fires"))
        d.clean()  # trash only, a copy kept: at once
        assert d.property("moving") and d.property("footer") == "Cleaning up…"
        assert d.property("cleanLater") == "A clean-up is going on"
        d.clean()  # another while it goes on: nothing
        d.ignore()
        assert d.property("question") == {} and len(held.jobs) == 1
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            held.run()
        assert d.property("opened") and not d.property("moving") and os.path.exists(paths["rip"])
        assert h.property("message")["text"] == (
            "Nothing was cleaned up: Signal Fires.wav couldn't be moved to the trash"
        )
        d.clean()
        d.shut()  # the window closes before the clean-up ends
        held.run()
        assert not d.property("moving") and d.property("opened")
    finally:
        d.shut()
        h.close()


def test_a_move_whose_rows_cant_be_taken_out_says_the_files_went_and_gives_the_rest(
    root, tmp_path, qtbot, caplog
):
    """The index failing after the files went to the trash: the message says they went and stay
    listed until the next scan (scanner.scan takes out the songs whose file is gone), and the
    copy kept still takes their plays and rating, in an entry Undo can reverse."""
    music, index, paths, rel, ids = root

    def broken(paths_):
        raise OSError("the index is gone")

    d = make(music, index, tmp_path, qtbot)
    d._remove = broken
    try:
        with qtbot.waitSignal(d.history_.messageChanged, timeout=WAIT):
            ask_and_move(d, qtbot, about="all")
        message = d.history_.property("message")
        assert message["text"] == (
            "Moved 1 song to the trash. It stays listed until the library's next scan. The copies"
            " kept have their plays and rating; Undo can't take files out of the trash"
        )
        assert message["undo"]
        assert "couldn't be taken out of the library" in caplog.text
        assert not os.path.exists(paths["rip"])
        c = index.read()
        assert c.execute("SELECT 1 FROM song WHERE path = ?", (rel["rip"],)).fetchone()
        signal = ids[rel["signal"]]
        assert rootfiles.totals(c, [signal]) == {signal: 7} and d.w_.kept(paths["signal"]) == 5
    finally:
        d.shut()
        d.history_.close()


def test_a_move_whose_plays_or_rating_fail_says_so_and_the_files_still_went(root, tmp_path):
    """Giving the plays failing (a job of rootfiles.Keeping that broke gives None; another way
    raises) and the rating not written: the files went all the same, and Moved says which steps
    didn't run, for the message."""
    music, index, paths, rel, ids = root
    exact, likely = sorted(duplicates.found(index.read()), key=lambda g: g.likely)
    trash = Trash(str(tmp_path / "Trash"))

    def broke(fn):
        done = Future()
        done.set_result(None)
        return done

    def raised(fn):
        done = Future()
        done.set_exception(OSError("the play counts are closed"))
        return done

    def refused(job):
        raise tags_core.WriteError(job.path, "it is read-only")

    w = ratings.Writing(music, index, write_file, True, FakeClock(NOW))
    remove = copies_app.remover(music, index)
    plan = duplicates.plan(likely, trash_of(ids[rel["radio"]]))
    out = copies_app.move(music, [plan], trash, remove, refused, None, broke)
    assert [c.path for c in out.trashed] == [rel["radio"]] and not os.path.exists(paths["radio"])
    assert out.plays_left and out.plays == 0 and len(out.outcome.failed) == 1
    mine = {e.path: e.count for e in rootfiles.own(index.read(), ME)}
    assert (mine[rel["moon"]], mine[rel["radio"]]) == (3, 4)  # the plays where they were
    assert w.kept(paths["moon"]) == 2
    plan = duplicates.plan(exact, trash_of(ids[rel["rip"]]))
    out = copies_app.move(music, [plan], trash, remove, w, None, raised)
    assert out.plays_left and not out.outcome.failed and w.kept(paths["signal"]) == 5
    assert not out.listed


def test_plays_are_given_back_only_for_this_computers_entries(root):
    music, index, paths, rel, ids = root
    back = copies_app.plays_back(plays_of(index), lambda: ME)
    assert back("another", [], False) == [] and back("another", [], True) == []
    assert copies_app.plays_back(None, lambda: ME)(ME, [], False) == []
    assert back(ME, [], False) == [] and back(ME, [], True) == []


# ---------- in the window ----------


@pytest.fixture
def shell(root, tmp_path, qapp, qtbot):
    """MusiKata over the root's copies, scanned."""
    music, index, *_ = root
    index.close()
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
def test_the_groups_review_and_question_load_with_no_qml_warning_and_text_in_their_boxes(
    shell, qtbot, qtlog
):
    """Copies in the window (L09): each group of copies a heading with its songs and Review… (a
    wrench); Review… opening its dialog (L30) with its rows' ▶, folder links and toggles, a copy
    set to Delete and Clean up asking first (L32), its button red; every text in its box."""
    lib = shell.library
    qtbot.waitUntil(lambda: lib.property("attentionCount") != "", timeout=WAIT)
    lib.show("attention")
    shell.attention.go({"view": "attention", "attention": "copies"})
    settled(shell, qtbot)
    assert len(find(shell, "headingAction-review")) == 2 and len(find(shell, "attentionSong")) == 4
    assert layout.faults(shell.window) == []
    click(shell, find(shell, "headingAction-review")[0])
    qtbot.waitUntil(lambda: bool(find(shell, "reviewDialog")), timeout=WAIT)
    settled(shell, qtbot)
    assert layout.faults(shell.window) == []
    assert len(find(shell, "playCopy")) == 2 and len(find(shell, "copyFolder")) == 2
    assert len(find(shell, "trashToggle")) == 2 and find(shell, "ignoreCopies")
    clean = find(shell, "cleanCopies")[0]
    assert clean.property("destructive") and clean.property("label") == "Clean up"
    click(shell, find(shell, "deleteToggle")[1])  # its second copy deleted
    qtbot.waitUntil(lambda: [r["state"] for r in shell.copies.property("rows")] == [KEEP, DELETE],
                    timeout=WAIT)  # fmt: skip
    click(shell, clean)
    qtbot.waitUntil(lambda: bool(find(shell, "copiesQuestion")), timeout=WAIT)
    settled(shell, qtbot)
    assert layout.faults(shell.window) == []
    assert find(shell, "answerMove")[0].property("destructive")
    click(shell, find(shell, "cancelQuestion")[0])
    qtbot.waitUntil(lambda: not find(shell, "copiesQuestion"), timeout=WAIT)
    click(shell, find(shell, "cancelReview")[0])
    qtbot.waitUntil(lambda: not find(shell, "reviewDialog"), timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    json.dumps(shell.copies.property("rows"))  # plain data


@pytest.mark.slow
def test_a_folders_link_shows_the_file_in_folders_and_back_returns(shell, qtbot, root):
    """L30: a row's folder closes the dialog and opens Folders there with the file selected,
    a step of the window's history that Back returns from (R6.11)."""
    music, index, paths, rel, ids = root
    lib = shell.library
    qtbot.waitUntil(lambda: lib.property("attentionCount") != "", timeout=WAIT)
    lib.show("attention")
    shell.attention.go({"view": "attention", "attention": "copies"})
    shell.copies.go({"view": "attention", "review": "Signal Fires"})
    assert shell.copies.property("opened")
    shell.copies.showFile(rel["rip"])
    folders = lib.property("folders").property("model")
    qtbot.waitUntil(lambda: lib.property("view") == "folders" and folders.selected_songs()
                    == [ids[rel["rip"]]], timeout=WAIT)  # fmt: skip
    assert folders.folder() == "_Incoming" and not shell.copies.property("opened")
    lib.showFile("nowhere/x.wav")  # not a song of the library: nothing
    assert lib.property("view") == "folders"
    shell.navigation.back()
    qtbot.waitUntil(lambda: lib.property("view") == "attention", timeout=WAIT)


def test_permanent_delete_is_reached_only_from_reviews_clean_up():
    """R2.11, R2.12: nothing deletes a song for good but Review…'s Delete, after its question:
    organize.delete is called from musikata.duplicates' clean-up alone."""
    src = os.path.join(os.path.dirname(tree.QML), "..")
    callers = []
    for folder, _dirs, names in os.walk(src):
        for name in names:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = f.read()
                if "organize.delete" in text or "import delete" in text:
                    callers.append(os.path.relpath(os.path.join(folder, name), src))
    assert sorted(callers) == [os.path.join("musikata", "duplicates.py")]


def luminance(color):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def test_clean_ups_red_holds_white_words_at_r18_4s_contrast():
    """The destructive button (Clean up, Delete): white on Theme's alarm red, at least 4.5:1."""
    with open(os.path.join(tree.QML, "Theme.qml"), encoding="utf-8") as f:
        (alarm,) = [line.split('"')[1] for line in f if "property color alarm:" in line]
    assert (1.05 / (luminance(alarm) + 0.05)) >= 4.5
    button = tree.qml("Btn.qml")
    assert "color: btn.destructive ? Theme.alarm" in button
    assert button.count('color: btn.destructive ? "#ffffff"') == 2  # the icon and the label


def test_the_play_counts_change_this_computers_rows_through_their_keeping(root, qapp):
    """R2.12's plays moved run on the play counts' own thread, with this computer's key."""
    from musikata.plays import PlayCounts

    music, index, *_ = root
    keeping = rootfiles.Keeping(index, rootfiles.folder_of(music), FakeClock(NOW), ME)
    counts = PlayCounts(keeping, rootfiles.folder_of(music), FakeClock(NOW), watching=False)
    try:
        assert counts.change(lambda c, me: me).result() == ME
    finally:
        counts.close()


def test_the_playlists_naming_a_copy_moved_to_the_trash_are_pointed_at_the_copy_kept(
    root, tmp_path
):
    """R2.12, R8: every playlist naming a copy moved names the copy kept instead, in the same
    step (playlists.Store.repoint); one that fails is logged and the move stands."""
    music, index, paths, rel, ids = root
    exact = next(g for g in duplicates.found(index.read()) if not g.likely)
    os.makedirs(os.path.join(music, "Playlists"), exist_ok=True)
    with open(os.path.join(music, "Playlists", "Mix.m3u8"), "w", encoding="utf-8") as f:
        f.write(f"../{rel['rip']}\n../{rel['moon']}\n")
    store = playlists.Store(music, index)
    found = {"Playlists": [playlists.Found("Mix.m3u8", 1, 1)]}
    playlists.refresh(music, index, found, lambda folder: True)
    w = ratings.Writing(music, index, write_file, True, FakeClock(NOW))
    plan = duplicates.plan(exact, trash_of(ids[rel["rip"]]))
    remove, trash = copies_app.remover(music, index), Trash(str(tmp_path / "Trash"))
    out = copies_app.move(music, [plan], trash, remove, w, None, repoint=store.repoint)
    assert [c.path for c in out.trashed] == [rel["rip"]]
    named = [p for (p,) in index.read().execute(
        "SELECT path FROM playlist_entry ORDER BY position")]  # fmt: skip
    assert named == [rel["signal"], rel["moon"]]

    def broken(moves):
        raise OSError("the playlists folder can't be written")

    likely = next(g for g in duplicates.found(index.read()) if g.likely)
    plan = duplicates.plan(likely, trash_of(ids[rel["radio"]]))
    out = copies_app.move(music, [plan], trash, remove, w, None, repoint=broken)
    assert [c.path for c in out.trashed] == [rel["radio"]]
