"""A shared folder's claim (A8.18, R20.20): renewed, watched on the taker's own monotonic clock,
taken, read before each batch and step; the other sharer's saves in its own file, logged by the
claimer as that computer's."""

import json
import os

import pytest
from syncsim import LIBRARY, computer_id, log_id, song_file

from musikata_core.sync import apply, claim, record, store
from musikata_core.sync import log as logs
from musikata_core.sync.claim import MINE, TAKE, THEIRS, Claim, Found, Watch

A, B, C = computer_id(1), computer_id(2), computer_id(3)
MEMBERS = {A, B}
T = 1_765_532_467_300
TRASHED = {"path": "Marrow Oak/Kindling/03 Cinder Path.flac", "hash": "7c" * 32}


def held_by(computer, counter=1):
    return Found(Claim(computer, counter))


# ---------- the claim's logic


def test_a_claim_renewed_each_minute_is_never_taken():
    """The claimer raises its counter each minute (its minutes uneven: 50 to 70 seconds); a
    sharer reading at its own pace for three hours never takes it."""
    watch, counter, renewed, verdicts = Watch(), 0, 0.0, set()
    for second in range(0, 3 * 3600, 37):  # the sharer's look, out of step with the renewals
        while renewed + 50 + (counter % 21) <= second:
            renewed, counter = renewed + 50 + (counter % 21), counter + 1
        watch, what = claim.look(watch, held_by(A, counter), B, MEMBERS, now=float(second))
        verdicts.add(what)
    assert verdicts == {THEIRS} and counter > 150


@pytest.mark.parametrize(("still", "what"), [(599.0, THEIRS), (600.0, TAKE), (601.0, TAKE)])
def test_a_counter_still_for_ten_minutes_on_the_takers_own_clock_is_taken(still, what):
    """9:59 still: left; 10:00 and 10:01: taken. Only the taker's monotonic clock counts: the
    claim holds no time, so the claimer's clock, however far off, never matters."""
    start = 1e9  # any monotonic origin
    watch, first = claim.look(Watch(), held_by(A, 7), B, MEMBERS, now=start)
    assert first == THEIRS and watch == Watch((A, 7), start)
    watch, then = claim.look(watch, held_by(A, 7), B, MEMBERS, now=start + still)
    assert then == what and watch.since == start
    assert "time" not in claim.next_claim(A, held_by(A, 7)).to_file()


def test_a_counter_that_moves_starts_the_wait_again():
    watch, _ = claim.look(Watch(), held_by(A, 7), B, MEMBERS, now=0.0)
    watch, what = claim.look(watch, held_by(A, 8), B, MEMBERS, now=590.0)
    assert what == THEIRS and watch.since == 590.0
    _, what = claim.look(watch, held_by(A, 8), B, MEMBERS, now=1189.0)
    assert what == THEIRS
    _, what = claim.look(watch, held_by(C, 8), B, {A, B, C}, now=1189.0)  # another took it
    assert what == THEIRS


def test_the_claim_this_computer_holds_is_its_to_renew_and_sync_from_this_computer_takes_it():
    assert claim.look(Watch((A, 1), 0.0), held_by(B, 3), B, MEMBERS, now=5.0) == (Watch(), MINE)
    _, what = claim.look(Watch(), held_by(A, 3), B, MEMBERS, now=5.0, force=True)
    assert what == TAKE
    assert claim.next_claim(B, held_by(A, 3)) == Claim(B, 4)
    assert claim.next_claim(B, Found(None, claim.MISSING)) == Claim(B, 1)
    assert claim.next_claim(A, held_by(A, claim.COUNTER_MAX)) == Claim(A, 0)


@pytest.mark.parametrize(
    ("found", "what"),
    [
        (Found(None, claim.MISSING), TAKE),  # never synced: taken at once
        (held_by(computer_id(9)), TAKE),  # a computer that doesn't share the folder
        (Found(None, claim.BROKEN), THEIRS),  # empty or broken: a claim that doesn't move
    ],
)
def test_claim_json_missing_broken_or_naming_a_computer_that_doesnt_share_it(found, what):
    watch, first = claim.look(Watch(), found, B, MEMBERS, now=0.0)
    assert first == what
    if what == THEIRS:
        _, later = claim.look(watch, found, B, MEMBERS, now=600.0)
        assert later == TAKE


@pytest.mark.parametrize(
    "data",
    [None, {}, {"computer": A}, {"counter": 3}, {"computer": "Laptop", "counter": 3},
     {"computer": "0000000A-0000-4000-8000-00000000000A", "counter": 3},
     {"computer": A, "counter": -1},
     {"computer": A, "counter": True}, {"computer": A, "counter": 2**53},
     {"computer": A, "counter": "3"}, {"computer": 7, "counter": 3}],
)  # fmt: skip
def test_a_claim_not_of_its_shape_is_none(data):
    assert claim.claim_of(data) is None


# ---------- claim.json on a disk


@pytest.mark.parametrize(
    ("body", "state"),
    [(None, claim.MISSING), (b"", claim.BROKEN), (b'{"computer": "', claim.BROKEN),
     (b"[1]", claim.BROKEN), (b"\xff\xfe", claim.BROKEN),
     (b'{"computer": "x", "counter": 1}', claim.BROKEN)],
)  # fmt: skip
def test_claim_json_as_found_on_the_disk(tmp_path, body, state):
    root = str(tmp_path)
    if body is not None:
        os.makedirs(store.sync_dir(root))
        with open(claim.claim_path(root), "wb") as f:
            f.write(body)
    assert claim.read_claim(root) == Found(None, state)
    assert not claim.holds(root, A)


def test_a_claim_of_a_newer_format_is_read_and_its_unknown_fields_pass(tmp_path):
    root = str(tmp_path)
    os.makedirs(store.sync_dir(root))
    with open(claim.claim_path(root), "w") as f:
        json.dump({"format": 9, "computer": A, "counter": 4, "since": "later"}, f)
    assert claim.read_claim(root) == held_by(A, 4) and claim.holds(root, A)


def test_renewing_raises_the_counter_and_taking_reads_it_back(tmp_path):
    root = str(tmp_path)
    assert claim.take(root, A, claim.read_claim(root))
    assert claim.read_claim(root) == held_by(A, 1)
    assert claim.renew(root, A, claim.read_claim(root))
    assert claim.renew(root, A, claim.read_claim(root))
    assert claim.read_claim(root) == held_by(A, 3) and claim.holds(root, A)
    assert not claim.holds(root, B)


def test_a_claim_that_cant_be_written_is_neither_renewed_nor_taken(tmp_path):
    root = str(tmp_path)
    os.makedirs(os.path.join(root, ".musikata"))
    with open(store.sync_dir(root), "w") as f:  # a file where the folder would be
        f.write("x")
    assert not claim.take(root, A, Found(None, claim.MISSING))
    assert not claim.renew(root, A, held_by(A))


def test_two_taking_at_once_the_last_write_holds_it_and_the_other_writes_nothing(tmp_path):
    """Both read it unrenewed and write: each reads back the last write, so one holds it, and the
    other's run stops before it writes anything."""
    root = str(tmp_path)
    found = claim.read_claim(root)
    assert store.write_json(claim.claim_path(root), claim.next_claim(A, found).to_file(), 1)
    assert claim.take(root, B, found)  # B wrote last
    assert not claim.holds(root, A) and claim.holds(root, B)
    assert claim.take(root, B, claim.read_claim(root))


def a_folder(root, me):
    return apply.Folder(root, read=lambda p: None, trash=bool, write_tags=print,
                        waiting=lambda s: None, claimed=lambda: claim.holds(root, me))  # fmt: skip


def test_sync_from_this_computer_takes_at_once_and_the_old_claimer_stops_before_its_next_batch(
    tmp_path,
):
    """R20.20: B's Sync from this computer takes the claim A renews; A's next batch reads the
    claim before batch.json and writes nothing."""
    root = str(tmp_path)
    roots_file = os.path.join(root, ".musikata", "root.json")
    os.makedirs(os.path.dirname(roots_file))
    with open(roots_file, "w") as f:
        json.dump({"format": 1, "id": LIBRARY}, f)
    assert claim.take(root, A, claim.read_claim(root))
    folder = a_folder(root, A)
    assert folder.claimed()
    watch, what = claim.look(Watch(), claim.read_claim(root), B, MEMBERS, now=0.0, force=True)
    assert what == TAKE and claim.take(root, B, claim.read_claim(root))
    f = song_file("one")
    p = apply.Plan(steps=(apply.Step(apply.PLACE, "x.flac", ("x.flac", f.hash),
                                     now=apply.row_of("x.flac", f), file=f),))  # fmt: skip
    ran = apply.run(p, folder, {}, apply.asides.Aside(), library=LIBRARY, computer=A, now=T)
    assert ran.stopped == apply.CLAIM and ran.done == ()
    assert not os.path.exists(folder.batch_path) and os.listdir(root) == [".musikata"]
    _, now = claim.look(Watch(), claim.read_claim(root), A, MEMBERS, now=0.0)
    assert now == THEIRS


def test_the_taker_carries_on_the_log_and_the_record():
    """The record and the log identity are the folder's: handed over with the claim, the record is
    the taker's, its log identity and counter as they were, and A8.12's checks let it log
    (a record another computer wrote, not taken by the claim, is never synced here)."""
    kept = record.start(LIBRARY, log_id(1), A, [apply.row_of("x.flac", song_file("one"))])
    kept = record.Record(**{**kept.__dict__, "n": 12, "fingerprint": "ab" * 32})
    mine = claim.handed(kept, B)
    assert (mine.log, mine.n, mine.rows, mine.computer) == (kept.log, 12, kept.rows, B)
    heard = {12: "ab" * 32}
    ok = record.check(mine, library=LIBRARY, synced=None, heard=heard, claimed=True)
    assert ok.what == record.LOG
    never = record.check(mine, library=LIBRARY, synced=None, heard=heard)
    assert never.what == record.FRESH


# ---------- the other sharer's saves


def a_log():
    log = logs.Log(log_id(1))

    def keep(entry):
        log.add(entry, T)
        log.mark_applied(entry.log, entry.n)

    return log, keep


def test_the_other_sharers_move_to_trash_is_logged_as_a_trash_and_its_save_as_its_change(tmp_path):
    """R20.20: B, sharing the folder A syncs, writes its saves to its own file; A logs each as
    B's entry (its time B's), so B's Move to trash stays a delete, never a missing; the record
    keeps how far, B drops what is logged, and its next save is numbered on."""
    root = str(tmp_path)
    tags = {"path": "a.flac", "hash": "ab" * 32, "fields": {"year": 2019}}
    move = {"from": "a.flac", "to": "b.flac", "hash": "ab" * 32}
    assert claim.save(root, B, logs.TRASH, T, "Moved 1 song to the trash", [TRASHED])
    assert claim.save(root, B, logs.TAGS, T + 5, "Year on 1 song", [tags])
    assert claim.save(root, B, logs.MOVE, T + 9, "Moved 1 file", [move], name="Laptop")
    log, keep = a_log()
    kept = record.start(LIBRARY, log.own, A, [])
    saves = claim.read_saves(root, B)
    assert claim.touched(saves.saves) == {TRASHED["path"], "a.flac", "b.flac"}
    entries, kept = claim.log_saves(log, kept, B, saves, keep)
    assert [(e.kind, e.computer, e.time, e.obj["changes"]) for e in entries] == [
        (logs.TRASH, B, T, [TRASHED]), (logs.TAGS, B, T + 5, [tags]), (logs.MOVE, B, T + 9, [move])
    ]  # fmt: skip
    assert entries[2].obj["name"] == "Laptop" and "name" not in entries[0].obj
    assert kept.shared == {B: 3} and log.highest(log.own) == 3
    again, kept = claim.log_saves(log, kept, B, claim.read_saves(root, B), keep)
    assert again == [] and kept.shared == {B: 3}
    assert claim.drop_logged(root, B, kept)
    left = claim.read_saves(root, B)
    assert left.saves == () and left.n == 3
    assert claim.drop_logged(root, B, kept)  # nothing left to drop
    assert claim.save(root, B, logs.TRASH, T + 20, "Moved 1 song to the trash", [TRASHED])
    later, kept = claim.log_saves(log, kept, B, claim.read_saves(root, B), keep)
    assert [e.n for e in later] == [4] and kept.shared == {B: 4}


def test_a_sharer_that_takes_the_claim_logs_what_is_left_in_its_own_file_first(tmp_path):
    root = str(tmp_path)
    assert claim.save(root, B, logs.TRASH, T, "Moved 1 song to the trash", [TRASHED])
    log, keep = a_log()
    kept = claim.handed(record.start(LIBRARY, log.own, A, []), B)
    entries, kept = claim.log_saves(log, kept, B, claim.read_saves(root, B), keep)
    assert [(e.kind, e.computer) for e in entries] == [(logs.TRASH, B)] and kept.shared == {B: 1}
    assert claim.drop_logged(root, B, kept) and claim.read_saves(root, B).saves == ()


def test_a_save_larger_than_an_entry_holds_is_logged_in_parts_and_one_too_large_passed_by(
    monkeypatch,
):
    monkeypatch.setattr(record, "SPLIT", 300)
    log, keep = a_log()
    changes = [{"path": f"{i:03d}.flac", "hash": f"{i:064x}"} for i in range(9)]
    nine = claim.Save(1, logs.TRASH, T, "Moved 9 songs", tuple(changes))
    huge = claim.Save(2, logs.TAGS, T, "huge", ({"x": "y" * 2000},))
    saves = claim.Saves(B, 2, (nine, huge))
    monkeypatch.setattr(logs, "MAX_ENTRY", 1000)
    entries, kept = claim.log_saves(log, record.start(LIBRARY, log.own, A, []), B, saves, keep)
    assert len(entries) > 1 and [c for e in entries for c in e.obj["changes"]] == changes
    assert kept.shared == {B: 2}  # the one too large passed by, as logged


@pytest.mark.parametrize(
    ("save", "why"),
    [
        ("x", "isn't an object"), ({"n": 0}, "n isn't"), ({"n": True}, "n isn't"),
        ({"n": 1, "kind": ""}, "kind isn't"), ({"n": 1, "kind": "x" * 65}, "kind isn't"),
        ({"n": 1, "kind": "introduction", "changes": []}, "cluster's own"),
        ({"n": 1, "kind": "tags", "changes": {}}, "changes aren't"),
        ({"n": 1, "kind": "tags", "changes": [], "time": "yesterday"}, "time isn't"),
        ({"n": 1, "kind": "tags", "changes": [], "time": "2026-12-12T09:41:07.300Z",
          "description": 3}, "description isn't"),
        ({"n": 1, "kind": "tags", "changes": [], "time": "2026-12-12T09:41:07.300Z",
          "name": 3}, "name isn't"),
    ],
)  # fmt: skip
def test_a_save_not_of_its_shape_is_passed_by_and_said(save, why):
    good = {"n": 2, "kind": "trash", "time": "2026-12-12T09:41:07.300Z", "changes": [TRASHED]}
    saves = claim.saves_of({"computer": B, "n": 2, "saves": [save, good], "later": 1}, B)
    assert [s.n for s in saves.saves] == [2] and why in saves.problems[0]
    assert saves.extra == {"later": 1} and saves.to_file()["later"] == 1


def test_a_sharers_file_not_of_its_shape_holds_no_saves_and_its_numbers_never_go_back():
    assert claim.saves_of(None, B) == claim.Saves(B)
    broken = claim.saves_of({"n": "7", "saves": {}}, B)
    assert broken.saves == () and len(broken.problems) == 2 and broken.n == 0
    good = {"n": 9, "kind": "trash", "time": "2026-12-12T09:41:07.300Z", "changes": []}
    twice = claim.saves_of({"n": 3, "saves": [good, good]}, B)
    assert [s.n for s in twice.saves] == [9] and twice.n == 9 and "another's" in twice.problems[0]


def test_a_sharers_file_of_a_newer_format_is_never_written_over(tmp_path):
    root = str(tmp_path)
    path = claim.shared_path(root, B)
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        json.dump({"format": 9, "computer": B, "n": 4, "saves": []}, f)
    assert not claim.save(root, B, logs.TRASH, T, "x", [TRASHED])
    assert not claim.drop_logged(root, B, record.start(LIBRARY, log_id(1), A, []))
    assert claim.drop_logged(root, C, record.start(LIBRARY, log_id(1), A, []))  # none: nothing
