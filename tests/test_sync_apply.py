"""Applying a batch (src/musikata_core/sync/apply.py; A8.13, R20.16, R20.17, R20.19): the plan
of a batch of each kind, in its order (trashes, moves each once its path is free, a cycle through
a half-way name, places, tags); rows found by name, by audio, files of one audio told apart, rows
left alone; the many-deletes hold at 19, 20, 21 and 1,204 trashes from one computer, 15 from each
of two, replaced audio and an Undo's trashes among them, settled by Move to trash and by Keep them,
counted on each receiving copy; a song set aside and one a listing holds; every step kind against
every check failing (root.json missing, unreadable, another library's; the claim; room; the file
changed since its record; its new name taken by a file the record doesn't hold, by one still to
leave, by one that stays; the bytes not fetched; each error a step can meet); overwrite refused at
every destination shape (a case twin, NFD against NFC, an existing file, one put there at the last
moment); batch.json written first, a crash before each operation and a restart from the files; the
history entry's words; the rename that never replaces and the folder on a real disk.

Why: sync writes into a person's music folder from another computer's word. Nothing may be lost or
written over: no file leaves but into its trash by a rule, no file is renamed over another, an edit
made here since the last scan is scanned first, and a crash at any point leaves each step made or
not, never made twice (testing.md, "Shapes": `sync.apply`, `sync.room`)."""

import ctypes
import dataclasses
import errno
import json
import os
import pathlib
import sys
import unicodedata

import pytest
from syncsim import (
    GB,
    LIBRARY,
    Crash,
    FakeDisk,
    case_blind,
    computer_id,
    digest,
    forms_one,
    log_id,
    rows_of,
    song_file,
)

from musikata_core.sync import apply, listings, merge, names, record, room, store
from musikata_core.sync import aside as asides
from musikata_core.sync import log as logs
from musikata_core.sync.apply import MOVE, OUTSIDE, PLACE, TAGS, TRASH
from musikata_core.sync.merge import Library

T = 1_765_465_200_000
A, B, C = log_id(1), log_id(2), log_id(3)
PA, PB, PC = computer_id(1), computer_id(2), computer_id(3)
WHO = {A: (PA, "Desktop"), B: (PB, "Laptop"), C: (PC, "Studio-PC")}
ONE, TWO = "Lumen Drift/Glass Harbor/01 Tidewater.flac", "Lumen Drift/Glass Harbor/02 Undertow.flac"
F1 = dataclasses.replace(
    song_file("one", year=2019, genre="Electronic"), nonsound=digest("one's other frames")
)
F2 = dataclasses.replace(song_file("two", year=2019), nonsound=digest("two's other frames"))
BASE = Library({ONE: F1, TWO: F2})
ME = computer_id(9)


def entry(log, n, kind, *changes, time=0, seen=None, description=None):
    """An entry of `log` numbered `n`, made at T + `time` ms, having seen `seen`."""
    computer, name = WHO[log]
    prev = logs.NONE if n == 1 else digest(f"{log}{n - 1}")
    seen = dict(seen or {}) | ({log: n - 1} if n > 1 else {})
    placing = {"name": name} if kind in logs.PLACING else {}
    return logs.make(log, n, prev, computer, T + time, seen, kind, description or kind,
                     list(changes), **placing)  # fmt: skip


def song(path=ONE, f=F1):
    return {"path": path, "hash": f.hash}


def rows(library):
    return dict(rows_of(library))


def planned(base, *entries, **kw):
    out = merge.land(base, entries)
    return apply.plan(rows(base), out, **kw), out


def kinds(p):
    return [(s.kind, s.path) + ((s.to,) if s.to else ()) for s in p.steps]


def made(base, *entries, disk=None, **kw):
    """`entries` landed over `base` and made on a disk holding `base` (or `disk`)."""
    p, out = planned(base, *entries, **kw)
    disk = disk or FakeDisk(dict(base.files))
    ran = apply.run(p, disk, rows(base), asides.Aside(), library=LIBRARY, computer=ME, now=T)
    return ran, disk, out


def contents(files):
    return {p: (f.ident, f.sha256, merge.canonical(dict(f.fields)), f.nonsound)
            for p, f in files.items()}  # fmt: skip


# ---------- the plan: a batch of each kind


def test_a_tag_edit_and_a_rating_are_one_tags_step_each():
    p, _ = planned(
        BASE,
        entry(A, 1, logs.TAGS, song() | {"fields": {"year": 2020}}),
        entry(B, 1, logs.RATING, song(TWO, F2) | {"stars": 4}),
    )
    assert kinds(p) == [(TAGS, ONE), (TAGS, TWO)]
    assert p.steps[0].was.fields == F1.fields and p.steps[0].now.fields["year"] == 2020
    assert p.steps[0].now.sha256 is None  # a song's whole hash changes with its tags
    assert p.steps[1].now.fields["rating"] == 4


def test_a_move_a_trash_a_new_file_and_a_replacement():
    new = song_file("three", year=1)
    rip = song_file("one again", year=2019)
    p, _ = planned(
        BASE,
        entry(A, 1, logs.MOVE, {"from": TWO, "to": "Elsewhere/02 Undertow.flac", "hash": F2.hash}),
        entry(
            B,
            1,
            logs.FILE,
            {
                "path": "New/03.flac",
                "sha256": new.sha256,
                "size": 5,
                "hash": new.hash,
                "fields": {"year": 1},
            },
        ),  # fmt: skip
        entry(
            C,
            1,
            logs.REPLACE,
            song() | {"new": {"sha256": rip.sha256, "size": 9, "hash": rip.hash}},
        ),  # fmt: skip
    )
    assert kinds(p) == [
        (TRASH, ONE),
        (MOVE, TWO, "Elsewhere/02 Undertow.flac"),
        (PLACE, ONE),
        (PLACE, "New/03.flac"),
    ]
    trash, _, place, _ = p.steps
    assert trash.song == place.song == (ONE, F1.hash)  # one song's steps: its place waits behind
    assert trash.by.computer == PC and trash.trashed == (ONE, F1.hash)
    assert [path for path, _ in p.fetch] == [ONE, "New/03.flac"]
    assert p.steps[3].now == apply.row_of("New/03.flac", p.steps[3].file)


def test_a_trash_is_a_step_by_its_computer():
    p, _ = planned(BASE, entry(B, 1, logs.TRASH, song()))
    assert kinds(p) == [(TRASH, ONE)] and p.steps[0].by.computer == PB


def test_a_change_outside_musikatas_fields_rewrites_the_file_then_its_tags():
    p, _ = planned(
        BASE,
        entry(A, 1, logs.OUTSIDE, song() | {"sha256": digest("gain"), "nonsound": digest("ns")}),
    )
    assert kinds(p) == [(OUTSIDE, ONE)]
    assert p.steps[0].now.nonsound == digest("ns") and p.steps[0].now.sha256 == digest("gain")
    p, _ = planned(
        BASE,
        entry(A, 1, logs.OUTSIDE, song() | {"sha256": digest("gain"), "nonsound": digest("ns")}),
        entry(B, 1, logs.TAGS, song() | {"fields": {"year": 1}}, seen={A: 1}),
    )
    assert kinds(p) == [(OUTSIDE, ONE), (TAGS, ONE)]
    assert p.steps[0].now.sha256 is None  # its fields differ from the bytes fetched


def test_an_outside_change_waits_for_the_rows_fingerprint_and_the_rest_flows():
    """A row whose non-sound fingerprint the scan hasn't worked out yet can't be checked against
    an outside change: it waits for it (a cover or lyrics added here since were replaced, not in
    the trash), while its tags are written."""
    mine = {k: dataclasses.replace(r, nonsound=None) for k, r in rows(BASE).items()}
    out = merge.land(BASE, [
        entry(A, 1, logs.OUTSIDE, song() | {"sha256": digest("gain"), "nonsound": digest("ns")}),
        entry(B, 1, logs.TAGS, song() | {"fields": {"year": 1}}, seen={A: 1}),
    ])  # fmt: skip
    assert kinds(apply.plan(mine, out)) == [(TAGS, ONE)]
    assert kinds(apply.plan(rows(BASE), out)) == [(OUTSIDE, ONE), (TAGS, ONE)]


def test_a_file_that_isnt_a_song_changed_in_place_is_replaced():
    cover, new = merge.File(digest("cover"), 9), merge.File(digest("cover 2"), 10)
    base = Library({"A/cover.jpg": cover})
    old = {"path": "A/cover.jpg", "hash": cover.sha256}
    p, _ = planned(
        base, entry(A, 1, logs.REPLACE, old | {"new": {"sha256": new.sha256, "size": 10}})
    )
    assert kinds(p) == [(TRASH, "A/cover.jpg"), (PLACE, "A/cover.jpg")]


def test_nothing_landed_plans_nothing():
    p, _ = planned(BASE)
    assert p == apply.Plan()


def test_moves_run_back_to_front_and_a_swap_goes_through_a_half_way_name():
    a, b, c = "x/a.flac", "x/b.flac", "x/c.flac"
    fa, fb = song_file("a"), song_file("b")
    base = Library({a: fa, b: fb})
    chain = entry(A, 1, logs.MOVE, {"from": a, "to": b, "hash": fa.hash},
                  {"from": b, "to": c, "hash": fb.hash})  # fmt: skip
    p, _ = planned(base, chain)
    assert kinds(p) == [(MOVE, b, c), (MOVE, a, b)]  # b leaves before a comes
    swap = entry(A, 1, logs.MOVE, {"from": a, "to": b, "hash": fa.hash},
                 {"from": b, "to": a, "hash": fb.hash})  # fmt: skip
    p, _ = planned(base, swap)
    half = "x/a (moving).flac"
    assert kinds(p) == [(MOVE, a, half), (MOVE, b, a), (MOVE, half, b)]
    ran, disk, out = made(base, swap)
    assert ran.stopped is None and contents(disk.files) == contents(out.library.files)
    assert set(ran.rows) == {a, b}  # the half-way name gone from the record


def test_a_three_way_cycle_with_its_half_way_name_taken():
    a, b, c = "x/a.flac", "x/b.flac", "x/c.flac"
    fa, fb, fc = song_file("a"), song_file("b"), song_file("c")
    taken = "x/a (moving).flac"
    base = Library({a: fa, b: fb, c: fc, taken: song_file("other")})
    moves = [
        {"from": x, "to": y, "hash": f.hash} for x, y, f in ((a, b, fa), (b, c, fb), (c, a, fc))
    ]
    cycle = entry(A, 1, logs.MOVE, *moves)
    p, out = planned(base, cycle)
    half = "x/a (moving 2).flac"
    assert kinds(p)[0] == (MOVE, a, half) and kinds(p)[-1] == (MOVE, half, b)
    ran, disk, _ = made(base, cycle)
    assert ran.stopped is None and contents(disk.files) == contents(out.library.files)


def test_a_rename_of_case_only_moves_the_file_itself():
    low = "x/tidewater.flac"
    base = Library({"x/Tidewater.flac": F1})
    e = entry(A, 1, logs.MOVE, {"from": "x/Tidewater.flac", "to": low, "hash": F1.hash})
    ran, disk, _ = made(base, e)
    assert kinds(apply.plan(rows(base), merge.land(base, [e]))) == [(MOVE, "x/Tidewater.flac", low)]
    assert ran.stopped is None and list(disk.files) == [low] and disk.refused == 0


def test_a_row_no_library_file_is_stays_and_one_waiting_on_its_hash_too():
    """Nothing leaves the folder that no rule sent to the trash: a row the library doesn't hold
    (a file the scan logged nothing for yet) is left as it is, never trashed."""
    stray = record.Row("Odd/x.flac", 3, digest("stray audio"), digest("stray"))
    waiting = record.Row("Odd/y.flac", 3)  # its hash not worked out yet
    p = apply.plan(rows(BASE) | {stray.path: stray, waiting.path: waiting}, merge.land(BASE, []))
    assert p.steps == () and sorted(r.path for r in p.stray) == [stray.path, waiting.path]


def test_a_song_this_copys_scan_found_missing_isnt_fetched_back():
    e = entry(A, 1, logs.MISSING, song() | {"size": 1})
    out = merge.land(BASE, [e])
    mine = {TWO: rows(BASE)[TWO]}  # its disk lost ONE: the record holds only TWO
    assert kinds(apply.plan(mine, out)) == [(PLACE, ONE)]  # another copy's: fetched
    found = listings.missing(
        [e, entry(A, 2, logs.MISSING, {"path": 3}, "not a change")], (), out.names
    )
    away = listings.away(found, PA)
    assert away == {(ONE, F1.hash)}
    assert apply.plan(mine, out, away=away).steps == ()
    assert listings.away(found, PB) == frozenset()  # another computer's scan: not this one's
    moved = entry(B, 1, logs.MOVE, {"from": ONE, "to": "M/1.flac", "hash": F1.hash}, seen={A: 1})
    assert apply.plan(mine, merge.land(BASE, [e, moved]), away=away).steps == ()  # moved since


def test_a_row_at_a_name_an_earlier_batch_gave_it_is_found_by_its_audio():
    """The library the entries land names a file by every name it had in that landing; a name an
    earlier, smaller set of entries put it at here may not be among them: the row is found by its
    audio (a live file of it, else one a rule trashed), never taken for a new file."""
    old = record.Row("Earlier/(Laptop).flac", 1, F1.hash, F1.sha256, None, dict(F1.fields))
    mine = {old.path: old, TWO: rows(BASE)[TWO]}
    p = apply.plan(mine, merge.land(BASE, []))
    assert kinds(p) == [(MOVE, old.path, ONE)]
    p = apply.plan(mine, merge.land(BASE, [entry(A, 1, logs.TRASH, song())]))
    assert kinds(p) == [(TRASH, old.path)] and p.steps[0].by.computer == PA


def test_files_of_one_audio_with_other_bytes_are_told_apart_by_when_they_were_added():
    """Two files of one audio at one path (another rip's tags), the later renamed: both are known
    by the plain name, so a folder holding them the other way round (as an earlier batch left
    it) has each found by when it was added, and swapped back through a half-way name."""
    a1 = dataclasses.replace(F1, added=T)
    lib = Library({ONE: a1})
    other = {"path": ONE, "sha256": digest("rip 2"), "size": 1, "hash": F1.hash}
    out = merge.land(lib, [entry(B, 1, logs.FILE, other, time=9)])
    later = next(p for p in out.library.files if p != ONE)
    a2 = out.library.files[later]
    assert later.endswith("(Laptop).flac") and a2.added == T + 9
    swapped = {
        ONE: dataclasses.replace(apply.row_of(ONE, a2), sha256=None),
        later: dataclasses.replace(apply.row_of(later, a1), sha256=None),
    }
    p = apply.plan(swapped, out)
    half = later.replace(".flac", " (moving).flac")
    assert kinds(p) == [(MOVE, later, half), (MOVE, ONE, later), (MOVE, half, ONE)]
    disk = FakeDisk({ONE: a2, later: a1})
    ran = apply.run(p, disk, swapped, asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None and contents(disk.files) == contents(out.library.files)


def test_rows_in_nfd_are_found_by_their_nfc_names():
    nfc = "Café/01.flac"
    nfd = unicodedata.normalize("NFD", nfc)
    base = Library({nfc: F1})
    mine = {nfd: dataclasses.replace(rows(base)[nfc], path=nfd)}
    assert apply.plan(mine, merge.land(base, [])).steps == ()
    e = entry(A, 1, logs.TAGS, {"path": nfc, "hash": F1.hash, "fields": {"year": 1}})
    p = apply.plan(mine, merge.land(base, [e]))
    assert kinds(p) == [(TAGS, nfd)] and p.steps[0].was.path == nfd  # where the disk has it


# ---------- many deletes (R20.16)


def library_of(n):
    return Library({f"Many/{i:04d}.flac": song_file(f"many {i}") for i in range(n)})


def trashes(log, lib, n, first=0, **kw):
    paths = sorted(lib.files)[first : first + n]
    return entry(log, 1, logs.TRASH, *({"path": p, "hash": lib.files[p].hash} for p in paths),
                 **kw)  # fmt: skip


@pytest.mark.parametrize(("n", "held"), [(19, False), (20, False), (21, True), (1204, True)])
def test_one_computers_deletes_are_held_past_20_songs(n, held):
    lib = library_of(max(n, 21))
    p, _ = planned(lib, trashes(B, lib, n))
    if not held:
        assert [s.kind for s in p.steps] == [TRASH] * n and p.held == ()
        return
    assert p.steps == () and len(p.held) == 1
    (hold,) = p.held
    assert hold.computer == PB and len(hold.songs) == n and hold.entries == ((B, 1),)
    listing = hold.listing
    assert listing.field == apply.DELETES and listing.key == PB and len(listing.songs) == n
    (row,) = listing.rows
    assert row.value == "trash" and row.computers == (PB,) and not row.landed and row.time == T
    assert listing.id == listings.listing_id(apply.DELETES, PB, [(B, 1)])  # every copy alike


def test_15_from_each_of_two_computers_are_not_held():
    lib = library_of(30)
    p, _ = planned(lib, trashes(B, lib, 15), trashes(C, lib, 15, first=15))
    assert len(p.steps) == 30 and p.held == ()


def test_replaced_audio_and_an_undos_trashes_count_toward_the_20():
    lib = library_of(21)
    paths = sorted(lib.files)
    undo = trashes(B, lib, 18, description="Undo: 18 songs added")
    rips = [song_file(f"rip {i}") for i in range(3)]
    replaced = entry(B, 2, logs.REPLACE, *(
        {"path": p, "hash": lib.files[p].hash,
         "new": {"sha256": r.sha256, "size": r.size, "hash": r.hash}}
        for p, r in zip(paths[18:], rips, strict=True)
    ))  # fmt: skip
    p, _ = planned(lib, undo, replaced)
    assert p.steps == () and len(p.held) == 1 and len(p.held[0].songs) == 21
    assert {s.kind for s in p.held[0].steps} == {TRASH, PLACE}  # a replacement held whole
    chosen = apply.Choices(songs=dict.fromkeys(p.held[0].songs, ((T, A, 1), "trash")))
    p, _ = planned(lib, undo, replaced, settled=chosen)
    assert len(p.steps) == 24 and p.held == ()


def test_this_computers_own_deletes_are_never_held():
    lib = library_of(30)
    p, _ = planned(lib, trashes(B, lib, 30), mine=PB)
    assert len(p.steps) == 30 and p.held == ()


def test_deletes_are_counted_over_what_this_copy_still_has_to_make():
    """Each copy counts its own: the same 21 trashes are 20 here, where one song was gone
    already, and 21 on another copy, which holds them."""
    lib = library_of(21)
    e = trashes(B, lib, 21)
    out = merge.land(lib, [e])
    here = rows(lib)
    del here[sorted(lib.files)[0]]
    assert len(apply.plan(here, out).steps) == 20
    assert len(apply.plan(rows(lib), out).held) == 1


def test_a_settle_choosing_move_to_trash_plans_them_and_keep_them_keeps_them():
    lib = library_of(25)
    e = trashes(B, lib, 25)
    (hold,) = planned(lib, e)[0].held
    for value, steps, kept in (("trash", 25, ()), ("keep", 0, hold.songs)):
        settle = entry(C, 1, logs.SETTLE, apply.settle_change(hold, value), seen={B: 1})
        chosen = apply.settled([settle])
        when = (settle.time, C, 1)
        assert chosen.songs == dict.fromkeys(hold.songs, (when, value))
        assert chosen.entries == {(B, 1): (when, value)}
        p, _ = planned(lib, e, settle, settled=chosen)
        assert len(p.steps) == steps and p.held == () and p.kept == kept and p.send == ()


def test_the_latest_settle_of_a_song_wins_and_one_not_of_its_shape_is_passed_by():
    s1 = ("Many/0000.flac", digest("a"))
    change = {"field": "deletes", "key": PB, "songs": [{"path": s1[0], "hash": s1[1]}]}
    early = entry(A, 1, logs.SETTLE, change | {"value": "keep"}, time=0)
    late = entry(C, 1, logs.SETTLE, change | {"value": "trash"}, time=9)
    junk = entry(A, 2, logs.SETTLE, "not a change", {"field": "year"}, change | {"value": "maybe"},
                 change | {"value": "keep", "songs": "all"},
                 change | {"value": "keep", "songs": [{"path": 3}]})  # fmt: skip
    other = entry(B, 1, logs.TAGS, change | {"value": "keep"})
    bad_refs = entry(A, 3, logs.SETTLE, change | {"value": "keep", "entries": [["x"], [3, 1], 7]},
                     time=-5)  # fmt: skip
    assert {k: v for k, (_, v) in apply.settled([late, early, junk, other, bad_refs]).songs.items()
            } == {s1: "trash"}  # fmt: skip
    assert apply.settled([early, late]).songs[s1][1] == "trash"
    assert apply.settled([early, late, bad_refs]).entries == {}
    bare = apply.Step(TRASH, "x.flac", ("x.flac", "h"))  # no entry or song to choose by
    assert apply.settled([early]).of(bare) is None


def test_keep_them_on_a_copy_holding_fewer_of_the_deletes_keeps_them_all_everywhere():
    """A copy holding 30 of one computer's 45 deletes chooses Keep them: the settle names the
    delete's entries, so a copy holding all 45 keeps all 45 (it trashed the 15 the settle's songs
    didn't name, unasked), sends back the 15 the choosing copy couldn't, and the same holds for a
    song of those deletes that arrives later."""
    lib = Library({f"Many/{i:04d}.flac": song_file(f"many {i}") for i in range(45)})
    paths = sorted(lib.files)
    e = entry(B, 1, logs.TRASH, *({"path": p, "hash": lib.files[p].hash} for p in paths))
    out = merge.land(lib, [e])
    assert [len(h.songs) for h in apply.plan(rows(lib), out, mine=ME).held] == [45]
    there = apply.plan({p: rows(lib)[p] for p in paths[:30]}, out, mine=PC)
    keep = entry(C, 1, logs.SETTLE, apply.settle_change(there.held[0], apply.KEEP), seen={B: 1})
    p = apply.plan(rows(lib), out, mine=ME, settled=apply.settled([keep]))
    assert len(p.kept) == 45 and p.held == () and not [s for s in p.steps if s.kind == TRASH]
    assert [song[0] for song in p.send] == paths[30:]
    trash_it = entry(A, 1, logs.SETTLE, apply.settle_change(there.held[0], apply.TRASH_IT),
                     seen={B: 1, C: 1}, time=5)  # fmt: skip
    p = apply.plan(rows(lib), out, mine=ME, settled=apply.settled([keep, trash_it]))
    assert len([s for s in p.steps if s.kind == TRASH]) == 45 and p.kept == ()


def test_keep_them_sends_the_files_back_as_new_files():
    lib = library_of(2)
    kept = rows(lib)
    unknown = record.Row("Many/x.flac", 1, digest("x"))  # its whole hash not known: not sent
    changes = apply.send_back([*kept.values(), unknown])
    assert [c["path"] for c in changes] == sorted(lib.files)
    assert changes[0]["sha256"] == lib.files[sorted(lib.files)[0]].sha256


# ---------- waiting behind a song set aside (A8.17)


def test_a_song_set_aside_has_every_later_change_wait_behind_it_while_others_flow():
    e1 = entry(
        A, 1, logs.TAGS, song() | {"fields": {"year": 1}}, song(TWO, F2) | {"fields": {"year": 2}}
    )
    e2 = entry(A, 2, logs.MOVE, {"from": ONE, "to": "M/1.flac", "hash": F1.hash})
    kept = asides.Aside().put((ONE, F1.hash), asides.IN_USE, "", T)
    p, _ = planned(BASE, e1, e2, aside=kept)
    assert kinds(p) == [(TAGS, TWO)]
    assert [(s.kind, s.path) for s in p.waiting] == [(MOVE, ONE), (TAGS, "M/1.flac")]
    p, _ = planned(BASE, e1, e2, aside=kept, retry=kept.due(asides.SCAN))
    assert kinds(p) == [(MOVE, ONE, "M/1.flac"), (TAGS, TWO), (TAGS, "M/1.flac")]
    assert p.songs == {(ONE, F1.hash), (TWO, F2.hash)}


def test_a_song_a_first_pairings_listing_holds_waits_even_when_others_are_tried_again():
    held = asides.Aside().hold((ONE, F1.hash), "listing-1", T)
    e = entry(A, 1, logs.TAGS, song() | {"fields": {"year": 1}})
    p, _ = planned(BASE, e, aside=held, retry={(ONE, F1.hash)})
    assert p.steps == () and [s.kind for s in p.waiting] == [TAGS]
    p, _ = planned(BASE, e, aside=held.released({"listing-1"}))
    assert kinds(p) == [(TAGS, ONE)]


def test_a_change_set_aside_that_a_later_entry_makes_moot_is_dropped():
    kept = asides.Aside().put((ONE, F1.hash), asides.IN_USE, "", T)
    e1 = entry(A, 1, logs.TAGS, song() | {"fields": {"year": 1}})
    e2 = entry(A, 2, logs.TAGS, song() | {"fields": {"year": 2019}})  # back as the file holds it
    p, _ = planned(BASE, e1, e2, aside=kept)
    assert p.steps == p.waiting == () and kept.moot(p.songs).changes == {}


# ---------- the run: every step kind against every check


MOVED, NEW = "Moved/01 Tidewater.flac", "New/03 Small Hours.flac"
NEWF = song_file("small hours", title="Small Hours")
OUT_CHANGE = {"sha256": digest("gain whole"), "nonsound": digest("gain")}
ONE_STEP = {
    TRASH: lambda: entry(B, 1, logs.TRASH, song()),
    MOVE: lambda: entry(B, 1, logs.MOVE, {"from": ONE, "to": MOVED, "hash": F1.hash}),
    PLACE: lambda: entry(B, 1, logs.FILE, {"path": NEW, "sha256": NEWF.sha256, "size": NEWF.size,
                                           "hash": NEWF.hash, "fields": dict(NEWF.fields)}),
    OUTSIDE: lambda: entry(B, 1, logs.OUTSIDE, song() | OUT_CHANGE),
    TAGS: lambda: entry(B, 1, logs.TAGS, song() | {"fields": {"year": 1}}),
}  # fmt: skip
EVERY = list(ONE_STEP)
WAS = [TRASH, MOVE, OUTSIDE, TAGS]  # the kinds that change a file the record names
NEW_NAME = [MOVE, PLACE]  # the kinds that put a file at a name
FETCHED = [PLACE, OUTSIDE]  # the kinds whose bytes are fetched


def one(kind):
    p, out = planned(BASE, ONE_STEP[kind]())
    assert [s.kind for s in p.steps] == [kind]
    return p, out


def go(p, disk, mine=None, aside=None):
    return apply.run(p, disk, mine or rows(BASE), aside or asides.Aside(), library=LIBRARY,
                     computer=ME, now=T)  # fmt: skip


@pytest.mark.parametrize("kind", EVERY)
def test_each_step_kind_made_as_planned(kind):
    p, out = one(kind)
    disk = FakeDisk(dict(BASE.files))
    ran = go(p, disk)
    assert ran.stopped is None and ran.done == p.steps and ran.waiting == ()
    assert contents(disk.files) == contents(out.library.files)
    assert disk.order[0] == ("batch", "")  # batch.json first, naming the step and what it holds
    assert apply.batch_of(disk.batch).steps[0].to_json() == p.steps[0].to_json()
    assert {
        k: r.same_as(apply.row_of(k, disk.files[k])) for k, r in ran.rows.items()
    } == dict.fromkeys(ran.rows, True)


@pytest.mark.parametrize("kind", EVERY)
@pytest.mark.parametrize("root", [None, "11111111-2222-4333-8444-555555555555"])
def test_root_json_missing_unreadable_or_anothers_writes_nothing(kind, root):
    """R20.16: an empty mount point (no root.json, or one that can't be read) or another library's
    folder is never written: not even batch.json."""
    p, _ = one(kind)
    disk = FakeDisk(dict(BASE.files), library=root)
    ran = go(p, disk)
    assert ran.stopped == apply.ROOT and ran.done == () and ran.waiting == p.steps
    assert disk.order == [] and disk.batch is None and disk.files == BASE.files


@pytest.mark.parametrize("kind", EVERY)
def test_the_claim_anothers_writes_nothing(kind):
    p, _ = one(kind)
    disk = FakeDisk(dict(BASE.files))
    disk.claim = False
    ran = go(p, disk)
    assert ran.stopped == apply.CLAIM and disk.order == [] and disk.files == BASE.files


class Unmounting(FakeDisk):
    """A drive that goes, or a claim taken, after `after` reads of it."""

    def __init__(self, files, after, what):
        super().__init__(files)
        self.after, self.what, self.reads = after, what, 0

    def library(self):
        self.reads += 1
        return None if self.what == "root" and self.reads > self.after else LIBRARY

    def claimed(self):
        return not (self.what == "claim" and self.reads > self.after)


@pytest.mark.parametrize(("what", "why"), [("root", apply.ROOT), ("claim", apply.CLAIM)])
def test_root_json_and_the_claim_are_read_again_before_each_step(what, why):
    p, _ = planned(BASE, entry(B, 1, logs.TAGS, song() | {"fields": {"year": 1}},
                               song(TWO, F2) | {"fields": {"year": 2}}))  # fmt: skip
    disk = Unmounting(dict(BASE.files), 1, what)
    ran = go(p, disk)
    assert ran.stopped == why and [s.path for s in ran.done] == [ONE]
    assert [s.path for s in ran.waiting] == [TWO] and disk.files[TWO] == F2


def test_batch_json_that_cant_be_written_writes_nothing():
    p, _ = one(TAGS)

    class Full(FakeDisk):
        def save_batch(self, doc):
            return False

    disk = Full(dict(BASE.files))
    ran = go(p, disk)
    assert ran.stopped == apply.UNRECORDED and disk.files == BASE.files


@pytest.mark.parametrize("kind", WAS)
def test_a_file_changed_here_since_its_record_is_scanned_first_never_written_over(kind):
    """An edit made here since the last scan (unlogged) is never overwritten: the run stops for
    a scan, which logs it, and the merge then settles the two."""
    p, _ = one(kind)
    edited = dataclasses.replace(F1, fields={"year": 1999, "title": "mine"})
    disk = FakeDisk({ONE: edited, TWO: F2})
    ran = go(p, disk)
    assert (ran.stopped, ran.detail) == (apply.RESCAN, ONE) and disk.files[ONE] == edited
    assert [k for k, _ in disk.order] == ["batch"] and disk.trashed == []


@pytest.mark.parametrize("kind", FETCHED)
def test_a_file_fetched_is_never_asked_for_room_again_at_its_place(kind):
    """Its bytes are on the disk already, under their waiting name: the rename writes nothing, so
    a disk past the floor doesn't stop it (it stopped for room, "2 GB more", the file left
    waiting). The room is asked at the fetch (#179's S6); a disk that fills all the same stops the
    run for room at the step (ENOSPC)."""
    p, _ = one(kind)
    disk = FakeDisk(dict(BASE.files))
    disk.size, disk.free = 100 * GB, room.floor(100 * GB) - 1
    ran = go(p, disk)
    assert ran.stopped is None and ran.done == p.steps


@pytest.mark.parametrize("kind", FETCHED)
def test_bytes_not_fetched_yet_wait_and_the_rest_flow(kind):
    p, _ = planned(
        BASE, ONE_STEP[kind](), entry(C, 1, logs.TAGS, song(TWO, F2) | {"fields": {"year": 3}})
    )
    disk = FakeDisk(dict(BASE.files))
    disk.unfetched = {p.steps[0].dest}
    ran = go(p, disk)
    assert ran.stopped is None and [s.kind for s in ran.waiting] == [kind]
    assert [s.path for s in ran.done] == [TWO]


NFD_NEW = unicodedata.normalize("NFD", "New/03 Café.flac")


@pytest.mark.parametrize("kind", NEW_NAME)
@pytest.mark.parametrize("shape", ["the same name", "a case twin", "NFD against NFC"])
def test_a_new_name_held_by_a_file_the_record_doesnt_hold_is_scanned_first(kind, shape):
    """Overwrite refused at every destination shape: a file there by its own name, by a name one
    with it but for case, or in the other Unicode form, put there since the last scan."""
    if kind == MOVE:
        p, _ = planned(BASE, entry(B, 1, logs.MOVE, {"from": ONE, "to": "New/03 Café.flac",
                                                     "hash": F1.hash}))  # fmt: skip
    else:
        cafe = {"path": "New/03 Café.flac", "sha256": NEWF.sha256, "size": 1, "hash": NEWF.hash}
        p, _ = planned(BASE, entry(B, 1, logs.FILE, cafe))
    there = {"the same name": "New/03 Café.flac", "a case twin": "new/03 CAFÉ.flac",
             "NFD against NFC": NFD_NEW}[shape]  # fmt: skip
    mine = song_file("mine")
    disk = FakeDisk(dict(BASE.files) | {there: mine})
    ran = go(p, disk)
    assert (ran.stopped, ran.detail) == (apply.RESCAN, "New/03 Café.flac")
    assert disk.files[there] == mine and disk.refused == 0


def two_songs_tagged():
    """ONE moved to a name a file the scan doesn't read holds, and TWO tagged."""
    return planned(BASE, entry(B, 1, logs.MOVE, {"from": ONE, "to": "New/x.flac", "hash": F1.hash}),
                   entry(B, 2, logs.TAGS, song(TWO, F2) | {"fields": {"year": 3}}))  # fmt: skip


def test_a_stop_for_a_scan_that_found_nothing_sets_the_song_aside_and_the_rest_flow():
    """A new name held by something the scan doesn't read (a folder, a file in a folder holding
    .musikataignore): the run stops for a scan once; after a scan that logged nothing there, the
    song is set aside as a name and the rest flow (the run stopped there on every run, and no
    step after it was tried). The same for a file the scan reads as the record says but that
    isn't, and for a name taken at the last moment."""
    p, _ = two_songs_tagged()
    disk = FakeDisk(dict(BASE.files) | {"New/X.flac": song_file("a folder, say")})
    first = go(p, disk)
    assert (first.stopped, first.detail) == (apply.RESCAN, "New/x.flac") and first.done == ()
    ran = apply.run(p, disk, rows(BASE), asides.Aside(), library=LIBRARY, computer=ME, now=T,
                    scanned=["New/x.flac"])  # fmt: skip
    assert ran.stopped is None and [s.kind for s in ran.done] == [TAGS]
    assert ran.aside.changes[ONE, F1.hash].reason == asides.NAME
    p, _ = one(TAGS)
    disk = FakeDisk(dict(BASE.files) | {ONE: dataclasses.replace(F1, fields={"year": 9})})
    ran = apply.run(p, disk, rows(BASE), asides.Aside(), library=LIBRARY, computer=ME, now=T,
                    scanned=[ONE])  # fmt: skip
    assert ran.stopped is None and ran.aside.changes[ONE, F1.hash].reason == asides.FAILED
    p, _ = one(MOVE)
    disk = FakeDisk(dict(BASE.files))
    disk.fail[("move", ONE)] = FileExistsError(errno.EEXIST, "taken")
    ran = apply.run(p, disk, rows(BASE), asides.Aside(), library=LIBRARY, computer=ME, now=T,
                    scanned=[MOVED])  # fmt: skip
    assert ran.stopped is None and ran.aside.changes[ONE, F1.hash].reason == asides.NAME


def test_a_linked_folder_not_reached_gets_no_step_and_is_said_away():
    """R20.16: a linked folder without its mark (its drive away, an empty mount point) gets no
    step, no write and no trash, and the run says it is away; the rest flow, and batch.json
    names none of its steps. Recovery leaves its steps as they were (a trash there read as made
    brought the song back from the scan once the drive was back)."""
    linked = "Linked/a.flac"
    base = Library(dict(BASE.files) | {linked: song_file("linked")})
    p, _ = planned(base, entry(B, 1, logs.TRASH, song(linked, base.files[linked])),
                   entry(B, 2, logs.TAGS, song() | {"fields": {"year": 4}}))  # fmt: skip
    disk = FakeDisk(dict(base.files))
    disk.away_links = {"Linked"}
    ran = apply.run(p, disk, rows(base), asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None and ran.away == ("Linked",) and [s.kind for s in ran.done] == [TAGS]
    assert [s.kind for s in ran.waiting] == [TRASH] and linked in disk.files
    assert [x["path"] for x in disk.batch["steps"]] == [ONE]
    crashed = apply.batch_of(apply.batch_doc(p.steps, ME, T))
    gone = lambda q: None if q == linked else disk.look(q)  # noqa: E731 - its drive away
    assert linked in apply.recover(crashed, rows(base), gone, away=disk.away)
    assert linked not in apply.recover(crashed, rows(base), gone)  # as it read before


def test_batch_json_names_only_the_steps_whose_bytes_are_here():
    """A fill of 50,000 songs wrote all their steps, 34 MB, at every run, each finding nothing
    more had come."""
    tags = entry(B, 2, logs.TAGS, song() | {"fields": {"year": 1}})
    p, _ = planned(BASE, ONE_STEP[PLACE](), tags)
    disk = FakeDisk(dict(BASE.files))
    disk.unfetched = {NEW}
    ran = go(p, disk)
    assert [x["kind"] for x in disk.batch["steps"]] == [TAGS] and [s.kind for s in ran.done] == [
        TAGS
    ]
    disk.unfetched = set()
    disk.batch = None
    nothing = go(apply.Plan(), disk)
    assert nothing.done == () and disk.batch is None


def test_a_song_set_aside_after_its_move_is_kept_by_its_new_name():
    """Moved in this run, its tags then failing: it is set aside where it is now, so the next plan
    finds it there, and one set aside before keeps when it first failed and its tries."""
    e1 = entry(B, 1, logs.MOVE, {"from": ONE, "to": MOVED, "hash": F1.hash})
    e2 = entry(B, 2, logs.TAGS, {"path": MOVED, "hash": F1.hash, "fields": {"year": 5}})
    p, out = planned(BASE, e1, e2)
    disk = FakeDisk(dict(BASE.files))
    disk.fail[("tags", MOVED)] = PermissionError(errno.EACCES, "read-only")
    before = asides.Aside().put((ONE, F1.hash), asides.IN_USE, "busy", T - 1000)
    ran = apply.run(p, disk, rows(BASE), before, library=LIBRARY, computer=ME, now=T,
                    )  # fmt: skip
    assert list(ran.aside.changes) == [(MOVED, F1.hash)]
    c = ran.aside.changes[MOVED, F1.hash]
    assert (c.reason, c.since, c.tries) == (asides.READ_ONLY, T - 1000, 2)
    again = apply.plan(ran.rows, out, aside=ran.aside)
    assert [s.song for s in again.waiting] == [(MOVED, F1.hash)]


@pytest.mark.parametrize("kind", NEW_NAME)
def test_a_name_taken_at_the_last_moment_is_never_renamed_over(kind):
    """A file put at the new name after it was looked at: the rename refuses (it never
    replaces), and the run stops for a scan."""

    class Late(FakeDisk):
        def named(self, path):
            return []  # the file came after the look

    p, _ = one(kind)
    mine = song_file("mine")
    disk = Late(dict(BASE.files) | {p.steps[0].dest: mine})
    ran = go(p, disk)
    assert ran.stopped == apply.RESCAN and disk.refused == 1 and disk.files[p.steps[0].dest] == mine


def test_a_new_name_held_by_a_file_still_to_leave_waits_for_the_next_batch():
    """The file at the new name is to be trashed first, but its trash was set aside (in use): the
    move waits behind it, never over it."""
    e = entry(B, 1, logs.TRASH, song(TWO, F2))
    m = entry(B, 2, logs.MOVE, {"from": ONE, "to": TWO, "hash": F1.hash})
    p, out = planned(BASE, e, m)
    assert kinds(p) == [(TRASH, TWO), (MOVE, ONE, TWO)]
    disk = FakeDisk(dict(BASE.files))
    disk.fail[("trash", TWO)] = OSError(errno.EBUSY, "busy")
    ran = go(p, disk)
    assert ran.stopped is None and ran.done == () and [s.kind for s in ran.waiting] == [MOVE]
    assert set(ran.aside.changes) == {(TWO, F2.hash)} and disk.files == BASE.files
    del disk.fail[("trash", TWO)]  # the song stops playing: tried again
    p = apply.plan(ran.rows, out, aside=ran.aside, retry=ran.aside.due(asides.STOPPED, [TWO]))
    ran = go(p, disk, ran.rows, ran.aside)
    assert contents(disk.files) == contents(out.library.files) and ran.aside.changes == {}


def test_a_new_name_held_by_a_file_that_stays_sets_the_song_aside_as_a_name():
    """A file the record holds that no library file is (left as it is) at a name one with a file
    to place, but for case: the place is set aside as a name this folder can't hold (R20.17),
    never put over the twin."""
    twin, other = "x/TIDEWATER.flac", song_file("twin")
    out = merge.land(Library({"x/Tidewater.flac": F1}), [])
    mine = {twin: apply.row_of(twin, other)}
    p = apply.plan(mine, out)
    assert kinds(p) == [(PLACE, "x/Tidewater.flac")] and [r.path for r in p.stray] == [twin]
    disk = FakeDisk({twin: other})
    ran = go(p, disk, mine)
    assert ran.stopped is None and ran.done == () and disk.refused == 0
    (change,) = ran.aside.changes.values()
    assert change.reason == asides.NAME and twin in change.detail
    assert change.song == ("x/Tidewater.flac", F1.hash)


def test_case_twins_in_the_library_wait_written_nowhere_while_some_copy_sets_case_aside():
    """Case twins a folder that tells case apart gave the library (A8.15), under the strictest
    rule of a cluster where some copy sets case aside: the later added waits, written on no
    copy, and the plan says it can't be named (R20.17); where every copy tells case apart, both
    are placed side by side."""
    twin, other = "x/TIDEWATER.flac", song_file("twin", added=5)
    out = merge.land(Library({"x/Tidewater.flac": F1, twin: other}), [])
    p = apply.plan({}, out)
    assert kinds(p) == [(PLACE, "x/Tidewater.flac")]
    assert [(s.kind, s.path) for s in p.waiting] == [(PLACE, twin)]
    assert p.unnamed == ((twin, names.CASE),) and p.fetch == (("x/Tidewater.flac", F1),)
    apart = apply.plan({}, out, rule=names.LINUX)
    assert kinds(apart) == [(PLACE, "x/TIDEWATER.flac"), (PLACE, "x/Tidewater.flac")]
    assert apart.unnamed == () and apart.waiting == ()


# ---------- a folder spelled otherwise on a case-blind disk (decision 3 of Dec 12)

BLIND = names.WINDOWS_NTFS  # sets case aside, keeps names as written


def spelled_case(disk_paths, library, *, traits=BLIND, rule=BLIND, direct=True):
    """A disk of `traits` holding `disk_paths` (each the library file of its key in `library`,
    a path to its file), its record as the scan reads it (the disk's spelling), and the plan of
    `library` against it under `rule`."""
    by_key = {names.nfc(p).casefold(): f for p, f in library.items()}
    files = {p: by_key.get(names.nfc(p).casefold(), song_file(p)) for p in disk_paths}
    disk = FakeDisk(files, traits=traits)
    disk.case_direct = direct
    mine = {p: apply.row_of(p, f) for p, f in disk.files.items()}
    return disk, mine, apply.plan(mine, merge.land(Library(library), []), rule=rule)


def folder_steps(p):
    return [(s.path, s.to) for s in p.steps if s.kind == apply.FOLDER]


A1, A2 = song_file("tidewater", added=1), song_file("kindling", added=2)


@pytest.mark.parametrize("direct", [True, False])
def test_a_folder_spelled_otherwise_on_a_case_blind_disk_is_renamed_to_the_librarys_spelling(
    direct,
):
    """Decision 3 = B: the disk holds `lumen drift/` for the library's `Lumen Drift/` (one name
    to it): the folder is renamed to the library's spelling, case only (through a temporary name
    where the filesystem needs it), after the batch's other steps; a file placed into it goes into
    the folder as the disk holds it, and the record is the disk's spelling after."""
    library = {"Lumen Drift/Tidewater.flac": A1, "Lumen Drift/Kindling.flac": A2}
    disk, mine, p = spelled_case(["lumen drift/Tidewater.flac"], library, direct=direct)
    assert kinds(p)[-1] == (apply.FOLDER, "lumen drift", "Lumen Drift")
    assert folder_steps(p) == [("lumen drift", "Lumen Drift")]
    ran = go(p, disk, mine)
    assert ran.stopped is None and ran.waiting == ()
    assert sorted(disk.files) == sorted(library) and sorted(ran.rows) == sorted(library)
    assert disk.refused == 0 and disk.bad_names == 0
    assert apply.plan(ran.rows, merge.land(Library(library), []), rule=BLIND).steps == ()


def test_a_nested_folder_and_a_files_own_name_in_another_case_are_each_renamed_top_down():
    library = {
        "Lumen Drift/Glass Harbor/01 Tidewater.flac": A1,
        "Lumen Drift/Glass Harbor/02 Kindling.flac": A2,
        "Lumen Drift/Marrow/03.flac": song_file("three", added=3),
    }
    disk, mine, p = spelled_case(
        ["lumen drift/glass harbor/01 tidewater.flac", "lumen drift/glass harbor/02 Kindling.flac",
         "lumen drift/Marrow/03.flac"],
        library,
    )  # fmt: skip
    assert folder_steps(p) == [
        ("lumen drift", "Lumen Drift"),
        ("Lumen Drift/glass harbor", "Lumen Drift/Glass Harbor"),
    ]
    ran = go(p, disk, mine)
    assert ran.stopped is None and sorted(disk.files) == sorted(library)
    assert sorted(ran.rows) == sorted(library)


def test_a_file_the_library_holds_under_another_spelling_is_renamed_with_its_folder():
    """A file in the folder whose own library path keeps the other spelling (a case clash, written
    only where it was made) goes with the folder: one name either way on this disk; the record
    holds it as the disk now does."""
    late = song_file("late", added=9)
    library = {"Lumen Drift/Tidewater.flac": A1, "lumen drift/Late.flac": late}
    disk, mine, p = spelled_case(["lumen drift/Tidewater.flac", "lumen drift/Late.flac"], library)
    assert p.unnamed == (("lumen drift/Late.flac", names.CASE),)
    ran = go(p, disk, mine)
    assert sorted(disk.files) == ["Lumen Drift/Late.flac", "Lumen Drift/Tidewater.flac"]
    assert sorted(ran.rows) == sorted(disk.files)


@pytest.mark.parametrize("traits", [None, names.LINUX])
def test_on_a_disk_that_tells_case_apart_two_spellings_are_never_one_folder(traits):
    """A disk that tells case apart, in a cluster that sets it aside: the folder step finds two
    folders (or none of the new spelling) and does nothing; the files move as any move."""
    library = {"Lumen Drift/Tidewater.flac": A1, "Lumen Drift/Kindling.flac": A2}
    disk, mine, p = spelled_case(
        ["lumen drift/Tidewater.flac", "Lumen Drift/Kindling.flac"], library, traits=traits
    )
    ran = go(p, disk, mine)
    assert ran.stopped is None and sorted(disk.files) == sorted(library)
    assert not any(s.kind == apply.FOLDER for s in ran.done)
    assert [op for op in disk.order if op[0] == "folder"] == []


def test_where_every_copy_tells_case_apart_no_folder_is_renamed():
    library = {"Lumen Drift/Tidewater.flac": A1}
    _, _, p = spelled_case(["lumen drift/Tidewater.flac"], library, rule=names.LINUX)
    assert folder_steps(p) == []


@pytest.mark.parametrize("at", [1, 2])
def test_a_crash_between_the_two_renames_is_finished_at_the_next_start(at):
    """A filesystem that renames case only through a temporary name, crashed between the two
    renames (or before them): the next start finishes it from batch.json, the record follows, and
    the batch planned again has nothing left."""
    library = {"Lumen Drift/Tidewater.flac": A1}
    disk, mine, p = spelled_case(["lumen drift/Tidewater.flac"], library, direct=False)
    folder_at = next(i for i, s in enumerate(p.steps) if s.kind == apply.FOLDER)
    disk.crash_at = folder_at + at  # batch.json and the steps before it: then its renames
    with pytest.raises(Crash):
        go(p, disk, mine)
    disk.crash_at = None
    assert any(q.startswith(".lumen drift.musikata-case/") for q in disk.files) == (at == 2)
    rows_now = apply.recover(apply.batch_of(disk.batch), mine, disk.look, respelled=disk.mend)
    assert sorted(disk.files) == sorted(rows_now)
    again = apply.plan(rows_now, merge.land(Library(library), []), rule=BLIND)
    ran = go(again, disk, rows_now)
    assert ran.stopped is None and sorted(disk.files) == ["Lumen Drift/Tidewater.flac"]
    assert sorted(ran.rows) == sorted(disk.files)


def scanned_on(disk):
    """What a scan of `disk` reads: each file at the path the disk holds it under."""
    return {p: apply.row_of(p, f) for p, f in disk.files.items()}


def test_the_record_holds_the_disks_spelling_so_a_scan_logs_only_a_rename_by_hand():
    """Decision 3, its owner's follow-up: a file moved or placed into a folder the disk spells
    otherwise is recorded as the disk holds it, so a run stopped before the folder step leaves a
    record a scan agrees with (nothing logged, the step planned again), never one a scan would read
    as a rename by hand."""
    library = {"Lumen Drift/Tidewater.flac": A1, "Lumen Drift/Kindling.flac": A2}
    disk, mine, p = spelled_case(["lumen drift/Tidewater.flac"], library)
    p = dataclasses.replace(p, steps=tuple(s for s in p.steps if s.kind != apply.FOLDER))
    ran = go(p, disk, mine)  # as if stopped before its folder step
    assert sorted(ran.rows) == sorted(disk.files) == ["lumen drift/Kindling.flac",
                                                      "lumen drift/Tidewater.flac"]  # fmt: skip
    assert record.difference(ran.rows, scanned_on(disk)).changes == ()
    again = apply.plan(ran.rows, merge.land(Library(library), []), rule=BLIND)
    assert folder_steps(again) == [("lumen drift", "Lumen Drift")]


def test_a_folder_renamed_by_hand_since_the_record_stops_the_folder_step_for_a_scan():
    """The folder step renames only a folder the disk still spells as the record does: one
    renamed by hand since (`LUMEN DRIFT`) stops the run for a scan, which logs that rename."""
    library = {"Lumen Drift/Tidewater.flac": A1}
    disk, mine, p = spelled_case(["lumen drift/Tidewater.flac"], library)
    p = dataclasses.replace(p, steps=tuple(s for s in p.steps if s.kind == apply.FOLDER))
    disk.files = {p.replace("lumen drift", "LUMEN DRIFT"): f for p, f in disk.files.items()}
    ran = go(p, disk, mine)
    assert ran.stopped == apply.RESCAN and ran.detail == "lumen drift"
    assert sorted(disk.files) == ["LUMEN DRIFT/Tidewater.flac"]
    diff = record.difference(ran.rows, scanned_on(disk))
    assert [(c.kind, [x["to"] for x in c.changes]) for c in diff.changes] == [
        (logs.MOVE, ["LUMEN DRIFT/Tidewater.flac"])
    ]


@pytest.mark.parametrize("by_hand", [False, True])
def test_a_rename_by_hand_while_a_folder_step_was_half_made_recovery_first_then_the_scan(by_hand):
    """A crash between the folder step's two renames, the folder left under its half-way name;
    then, before the next start, someone renames that folder by hand (`LUMEN DRIFT`), or no one
    does. Recovery runs first: it finishes the step where the half-way folder is still there, else
    leaves the record as this disk last spelled it; then the scan logs only what was renamed by
    hand, a move every copy takes."""
    library = {"Lumen Drift/Tidewater.flac": A1}
    disk, mine, p = spelled_case(["lumen drift/Tidewater.flac"], library, direct=False)
    disk.crash_at = next(i for i, s in enumerate(p.steps) if s.kind == apply.FOLDER) + 2
    with pytest.raises(Crash):
        go(p, disk, mine)
    disk.crash_at = None
    assert sorted(disk.files) == [".lumen drift.musikata-case/Tidewater.flac"]
    if by_hand:
        disk.files = {"LUMEN DRIFT/Tidewater.flac": disk.files.popitem()[1]}
    rows_now = apply.recover(apply.batch_of(disk.batch), mine, disk.look,
                             respelled=disk.mend, spelling=disk.spelling)  # fmt: skip
    diff = record.difference(rows_now, scanned_on(disk))
    if by_hand:
        assert sorted(rows_now) == ["lumen drift/Tidewater.flac"]  # as this disk last spelled it
        assert [(c.kind, [(x["from"], x["to"]) for x in c.changes]) for c in diff.changes] == [
            (logs.MOVE, [("lumen drift/Tidewater.flac", "LUMEN DRIFT/Tidewater.flac")])
        ]
    else:
        assert sorted(disk.files) == sorted(rows_now) == ["Lumen Drift/Tidewater.flac"]
        assert diff.changes == ()


def test_a_temporary_name_taken_leaves_the_folder_as_it_is_and_tries_again_later():
    library = {"Lumen Drift/Tidewater.flac": A1}
    disk, mine, p = spelled_case(
        ["lumen drift/Tidewater.flac", ".lumen drift.musikata-case/x.txt"], library, direct=False
    )
    before = dict(disk.files)
    ran = go(p, disk, mine)
    assert ran.stopped is None and disk.files == before  # nothing overwritten, nor renamed
    assert [s.kind for s in ran.waiting] == [apply.FOLDER] and disk.refused == 1
    assert sorted(ran.rows) == sorted(disk.files)  # the record as the disk spells it


def test_a_folder_step_in_batch_json_reads_back():
    library = {"Lumen Drift/Tidewater.flac": A1}
    _, _, p = spelled_case(["lumen drift/Tidewater.flac"], library)
    doc = json.loads(json.dumps(apply.batch_doc(p.steps, ME, T)))
    back = apply.batch_of(doc).steps
    assert [(s.kind, s.path, s.to) for s in back] == [(s.kind, s.path, s.to) for s in p.steps]


ERRORS = [
    (OSError(errno.EBUSY, "busy"), asides.IN_USE),
    (PermissionError(errno.EACCES, "denied"), asides.READ_ONLY),
    (OSError(errno.EROFS, "read-only file system"), asides.READ_ONLY),
    (asides.CantTrash(errno.EIO, "no trash"), asides.NO_TRASH),
    (OSError(errno.EINVAL, "invalid argument"), asides.NAME),
    (OSError(errno.EIO, "input/output error"), asides.FAILED),
]


@pytest.mark.parametrize("kind", EVERY)
@pytest.mark.parametrize(("error", "reason"), ERRORS)
def test_a_step_that_fails_is_set_aside_with_why_and_the_rest_flow(kind, error, reason):
    p, _ = planned(
        BASE, ONE_STEP[kind](), entry(C, 1, logs.TAGS, song(TWO, F2) | {"fields": {"year": 3}})
    )
    s = next(x for x in p.steps if x.kind == kind)
    disk = FakeDisk(dict(BASE.files))
    disk.fail[(kind, s.path)] = error
    ran = go(p, disk)
    assert ran.stopped is None and [x.path for x in ran.done] == [TWO]
    (change,) = ran.aside.changes.values()
    assert (change.reason, change.song, change.since) == (reason, s.song, T)
    assert disk.files[ONE] == F1 if kind != PLACE else NEW not in disk.files


@pytest.mark.parametrize("kind", EVERY)
@pytest.mark.parametrize(("error", "why"), [
    (OSError(errno.ENOSPC, "no space"), apply.ROOM),
    (FileExistsError(errno.EEXIST, "exists"), apply.RESCAN),
    (FileNotFoundError(errno.ENOENT, "gone"), apply.RESCAN),
])  # fmt: skip
def test_a_full_disk_stops_for_room_and_a_path_taken_or_gone_for_a_scan(kind, error, why):
    p, _ = one(kind)
    disk = FakeDisk(dict(BASE.files))
    disk.fail[(kind, p.steps[0].path)] = error
    ran = go(p, disk)
    assert ran.stopped == why and ran.done == () and ran.waiting == p.steps


def test_a_later_step_of_a_song_set_aside_in_this_run_waits_behind_it():
    e = entry(B, 1, logs.MOVE, {"from": ONE, "to": MOVED, "hash": F1.hash})
    t = entry(B, 2, logs.TAGS, {"path": MOVED, "hash": F1.hash, "fields": {"year": 7}})
    p, _ = planned(BASE, e, t)
    disk = FakeDisk(dict(BASE.files))
    disk.fail[("move", ONE)] = PermissionError(errno.EACCES, "denied")
    ran = go(p, disk)
    assert [s.kind for s in ran.waiting] == [TAGS] and ran.done == ()


def test_a_song_tried_again_that_goes_through_is_no_longer_set_aside():
    kept = asides.Aside().put((ONE, F1.hash), asides.IN_USE, "", T - 5)
    p, out = planned(BASE, ONE_STEP[TAGS](), aside=kept, retry=kept.due(asides.RETRY))
    ran = go(p, FakeDisk(dict(BASE.files)), aside=kept)
    assert ran.aside.changes == {} and len(ran.done) == 1


def test_a_song_set_aside_again_counts_its_tries_and_keeps_when_it_first_failed():
    kept = asides.Aside().put((ONE, F1.hash), asides.IN_USE, "busy", T - 5)
    p, _ = planned(BASE, ONE_STEP[TAGS](), aside=kept, retry=kept.due(asides.START))
    disk = FakeDisk(dict(BASE.files))
    disk.fail[("tags", ONE)] = OSError(errno.EBUSY, "busy")
    ran = go(p, disk, aside=kept)
    (change,) = ran.aside.changes.values()
    assert (change.since, change.tried, change.tries) == (T - 5, T, 2)


# ---------- crash recovery


def every_kind():
    """A base and entries whose plan holds every kind of step: a trash, a replacement, a swap,
    a new file, an outside change and a tag edit."""
    fa, fb, fg, fr = (song_file(x) for x in ("a", "b", "gone", "r"))
    base = Library(dict(BASE.files) | {"x/a.flac": fa, "x/b.flac": fb, "G/g.flac": fg,
                                       "R/r.flac": fr})  # fmt: skip
    rip = song_file("r again")
    entries = [
        entry(B, 1, logs.TAGS, song() | {"fields": {"year": 2001}}),
        entry(B, 2, logs.MOVE, {"from": "x/a.flac", "to": "x/b.flac", "hash": fa.hash},
              {"from": "x/b.flac", "to": "x/a.flac", "hash": fb.hash}),
        entry(B, 3, logs.TRASH, {"path": "G/g.flac", "hash": fg.hash}),
        entry(B, 4, logs.FILE, {"path": NEW, "sha256": NEWF.sha256, "size": 1, "hash": NEWF.hash}),
        entry(B, 5, logs.REPLACE, {"path": "R/r.flac", "hash": fr.hash,
                                   "new": {"sha256": rip.sha256, "size": 1, "hash": rip.hash}}),
        entry(B, 6, logs.OUTSIDE, song(TWO, F2) | OUT_CHANGE),
    ]  # fmt: skip
    return base, entries


def test_every_kind_of_step_lands_the_library_on_the_disk():
    base, entries = every_kind()
    p, out = planned(base, *entries)
    assert sorted({s.kind for s in p.steps}) == sorted(EVERY)
    disk = FakeDisk(dict(base.files))
    ran = apply.run(p, disk, rows(base), asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None and contents(disk.files) == contents(out.library.files)
    assert sorted(p for p, _ in disk.trashed) == ["G/g.flac", "R/r.flac"]


def restart(base, out, disk, saved):
    """The next start after a crash: batch.json read back, the record brought up to the disk,
    the batch planned again and made."""
    mine = saved
    if disk.batch is not None:
        mine = apply.recover(apply.batch_of(disk.batch), saved, disk.look)
        assert apply.recover(apply.batch_of(disk.batch), mine, disk.look) == mine  # twice: once
        disk.drop_batch()
    disk.crash_at = None
    p = apply.plan(mine, out)
    ran = apply.run(p, disk, mine, asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None
    return ran


@pytest.mark.parametrize("at", range(11))
def test_a_crash_before_any_operation_then_a_restart_ends_as_with_none(at):
    """A8.13: a crash before each operation (the batch record's write the first) leaves each
    step made or not; the restart takes those made as sync's, plans the rest and makes them:
    the disk and trash as with no crash, no step made twice, nothing for a scan to log."""
    base, entries = every_kind()
    p, out = planned(base, *entries)
    n = len(p.steps)
    assert n == 9
    clean = FakeDisk(dict(base.files))
    apply.run(p, clean, rows(base), asides.Aside(), library=LIBRARY, computer=ME, now=T)
    disk = FakeDisk(dict(base.files))
    disk.crash_at = at
    if at <= n:
        with pytest.raises(Crash):
            apply.run(p, disk, rows(base), asides.Aside(), library=LIBRARY, computer=ME, now=T)
        saved = rows(base)  # the record as it was: saved only once a batch ends
    else:  # after the last step: the record saved, batch.json not yet removed
        saved = apply.run(p, disk, rows(base), asides.Aside(), library=LIBRARY, computer=ME,
                          now=T).rows  # fmt: skip
    ops = len(disk.order)
    ran = restart(base, out, disk, saved)
    assert contents(disk.files) == contents(clean.files)
    assert sorted(disk.trashed) == sorted(clean.trashed) and disk.refused == 0
    left = n - max(at - 1, 0) if at <= n else 0  # the steps the crash kept from being made
    assert len(disk.order) - ops == left + (1 if left else 0)  # those alone, none twice
    scan = record.difference(ran.rows, dict(rows_of(disk.files)), whole=lambda q: None)
    assert scan.changes == ()


def test_recovery_leaves_a_path_holding_something_else_for_the_scan():
    """A file changed by hand between the crash and the restart: neither what the batch said it
    held nor what it would: the record keeps its row, so the scan logs the change."""
    p, _ = one(TAGS)
    disk = FakeDisk(dict(BASE.files))
    disk.crash_at = 1
    with pytest.raises(Crash):
        go(p, disk)
    disk.files[ONE] = dataclasses.replace(F1, fields={"year": 1234})
    mine = apply.recover(apply.batch_of(disk.batch), rows(BASE), disk.look)
    assert mine == rows(BASE)
    scan = record.difference(mine, dict(rows_of(disk.files)), whole=lambda q: None)
    assert [c.kind for c in scan.changes] == [logs.TAGS]


def test_recovery_takes_a_trash_whose_path_a_later_step_filled():
    base, entries = every_kind()
    p, _ = planned(base, *entries)
    disk = FakeDisk(dict(base.files))
    apply.run(p, disk, rows(base), asides.Aside(), library=LIBRARY, computer=ME, now=T)
    mine = apply.recover(apply.batch_of(disk.batch), rows(base), disk.look)
    assert mine["R/r.flac"].ident == song_file("r again").hash and "G/g.flac" not in mine


@pytest.mark.parametrize("crash", ["before the tags", "after them"])
def test_recovery_of_a_move_then_its_tags_leaves_no_ghost_row(crash):
    """A rename with a retag, the commonest batch: once its tags are written the moved file no
    longer holds the move's own row, and the move is done all the same (its old path's row was
    kept, a ghost the next scan logged missing to every copy)."""
    e1 = entry(B, 1, logs.MOVE, {"from": ONE, "to": "Moved/one.flac", "hash": F1.hash})
    e2 = entry(B, 2, logs.TAGS, {"path": "Moved/one.flac", "hash": F1.hash, "fields": {"year": 7}})
    p, out = planned(BASE, e1, e2)
    assert kinds(p) == [(MOVE, ONE, "Moved/one.flac"), (TAGS, "Moved/one.flac")]
    disk = FakeDisk(dict(BASE.files))
    disk.crash_at = 2 if crash == "before the tags" else 3
    with pytest.raises(Crash):
        if crash == "after them":
            disk.crash_at = None
            go(p, disk)
            raise Crash("before the record was saved")
        go(p, disk)
    mine = apply.recover(apply.batch_of(disk.batch), rows(BASE), disk.look)
    assert sorted(mine) == sorted(disk.files)
    ran = restart(BASE, out, disk, rows(BASE))
    assert sorted(ran.rows) == sorted(disk.files)
    assert (
        record.difference(ran.rows, dict(rows_of(disk.files)), whole=lambda q: None).changes == ()
    )


def test_recovery_removes_a_moves_old_name_left_beside_it(tmp_path):
    """A move made as a hard link then the old name's removal (no exclusive rename), cut between
    the two; or across drives, cut between the copy's rename and the original's removal: the
    record takes the move, and the old name goes when it is that file (its next scan logged it
    a new file, a duplicate on every copy); another file there stays, for the scan."""
    root = a_root(tmp_path)
    write_song(root / "old" / "a.flac", "one")
    write_song(root / "old" / "b.flac", "two")
    write_song(root / "old" / "c.flac", "three")
    (root / "new").mkdir()
    os.link(root / "old" / "a.flac", root / "new" / "a.flac")  # cut after the link
    write_song(root / "new" / "b.flac", "two")  # cut after the copy across drives
    write_song(root / "new" / "c.flac", "three")
    write_song(root / "old" / "c.flac", "three, changed by hand")
    folder = apply.Folder(str(root), read=song_reader, trash=bool, waiting=lambda s: None,
                          write_tags=song_tags([]))  # fmt: skip
    was = {
        n: dataclasses.replace(song_reader(str(root / "new" / f"{n}.flac")), path=f"old/{n}.flac")
        for n in "abc"
    }
    steps = [apply.Step(MOVE, f"old/{n}.flac", (f"old/{n}.flac", was[n].hash), to=f"new/{n}.flac",
                        was=was[n], now=dataclasses.replace(was[n], path=f"new/{n}.flac"))
             for n in "abc"]  # fmt: skip
    batch = apply.batch_of(apply.batch_doc(steps, ME, T))
    look = lambda q: (lambda r: r and dataclasses.replace(r, path=q))(folder.look(q))  # noqa: E731
    mine = apply.recover(batch, {f"old/{n}.flac": was[n] for n in "abc"}, look, folder.leftover)
    assert sorted(mine) == ["new/a.flac", "new/b.flac", "new/c.flac"]
    assert not (root / "old" / "a.flac").exists() and not (root / "old" / "b.flac").exists()
    assert (root / "old" / "c.flac").exists()  # not the moved file: the scan logs it, new
    folder.leftover("gone.flac", "new/a.flac")  # nothing there: nothing done


def test_a_link_whose_old_name_cant_be_removed_is_taken_back(tmp_path, monkeypatch):
    """Without the exclusive rename, a move is a hard link then the old name's removal; the old
    folder read-only, the removal is refused: the new name is taken back, so the file is under
    one name and the move is set aside (it was under both, and the next scan logged the new name
    as a new file)."""
    monkeypatch.setattr(apply, "_EXCL", None)
    a = write(tmp_path / "old" / "a", "a")
    real = os.unlink

    def refused(path, *args, **kw):
        if str(path) == str(a):
            raise PermissionError(errno.EACCES, "read-only", str(path))
        return real(path, *args, **kw)

    monkeypatch.setattr(os, "unlink", refused)
    with pytest.raises(PermissionError):
        apply.rename_new(str(a), str(tmp_path / "b"))
    assert a.exists() and not (tmp_path / "b").exists()


def test_a_rename_onto_the_files_own_hard_link_by_another_name_is_refused(tmp_path):
    """Not a rename of case only: the file's other name is a file at the new name, never renamed
    over (POSIX makes such a rename nothing, and it read as made with the old name still there)."""
    a = write(tmp_path / "a", "a")
    os.link(a, tmp_path / "hard")
    with pytest.raises(FileExistsError):
        apply.rename_new(str(a), str(tmp_path / "hard"))
    assert a.exists() and (tmp_path / "hard").exists()


def test_a_move_across_drives_copies_checks_renames_then_removes(tmp_path, monkeypatch):
    """A linked folder on another drive: the rename can't cross (EXDEV, set aside as failed at
    every try, the song's later changes waiting for ever); the file is copied beside its new name,
    checked, renamed into it, then the original removed. A copy that isn't the file is removed
    and the move refused; a name taken is never written over."""
    root = a_root(tmp_path)
    write_song(root / "a.flac", "one")
    write_song(root / "b.flac", "two")
    write_song(root / "Linked" / "b.flac", "theirs")
    folder = a_folder(root)
    real = apply.rename_new

    def across(src, dst, *a):
        if ".musikata-moving" not in src:
            raise OSError(errno.EXDEV, "Invalid cross-device link", src)
        return real(src, dst, *a)

    monkeypatch.setattr(apply, "rename_new", across)
    folder.move("a.flac", "Linked/a.flac")
    assert not (root / "a.flac").exists() and song_reader(str(root / "Linked" / "a.flac"))
    with pytest.raises(FileExistsError):
        folder.move("b.flac", "Linked/b.flac")
    assert (root / "b.flac").exists() and sorted(os.listdir(root / "Linked")) == [
        "a.flac",
        "b.flac",
    ]
    monkeypatch.setattr(apply.filecmp, "cmp", lambda *a, **k: False)
    with pytest.raises(OSError, match="isn't the file"):
        folder.move("b.flac", "Linked/c.flac")
    assert (root / "b.flac").exists() and sorted(os.listdir(root / "Linked")) == [
        "a.flac",
        "b.flac",
    ]
    monkeypatch.setattr(
        apply, "rename_new", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "io"))
    )
    with pytest.raises(OSError, match="io"):
        folder.move("b.flac", "Linked/d.flac")


AT = "2026-12-12T09:00:00.000Z"


@pytest.mark.parametrize("doc", [
    {"computer": ME, "started": AT},
    {"steps": [], "started": AT},
    {"steps": [], "computer": ME, "started": "yesterday"},
    {"steps": ["move"], "computer": ME, "started": AT},
    {"steps": [{"kind": "copy", "path": "a"}], "computer": ME, "started": AT},
    {"steps": [{"kind": "move", "path": 3}], "computer": ME, "started": AT},
    {"steps": [{"kind": "move", "path": "a", "to": 3}], "computer": ME,
     "started": AT},
    {"steps": [{"kind": "move", "path": "a", "was": {"path": "../a"}}], "computer": ME,
     "started": AT},
])  # fmt: skip
def test_batch_json_that_isnt_one_is_refused(doc):
    with pytest.raises(apply.BatchError):
        apply.batch_of(doc)


def test_batch_json_read_back_holds_its_steps():
    base, entries = every_kind()
    p, _ = planned(base, *entries)
    doc = apply.batch_doc(p.steps, ME, T)
    back = apply.batch_of(doc)
    assert back.computer == ME and back.started == T
    assert [s.to_json() for s in back.steps] == doc["steps"]
    assert back.steps[0].song == p.steps[0].song


# ---------- the history entry (R20.16)


def test_a_received_batch_is_one_history_entry_in_words():
    base, entries = every_kind()
    p, _ = planned(base, *entries)
    assert apply.describe(p.steps, ["Laptop"]) == (
        "From Laptop: tags of 2 songs, 1 song added, 1 song replaced, 2 songs moved, "
        "1 song moved to the trash"
    )
    assert apply.describe(p.steps[:1], ["Laptop", "Desktop", "Den"]).startswith(
        "From Laptop, Desktop and Den: "
    )
    assert apply.describe((), []) == "From another computer: nothing changed"
    lib = library_of(1204)
    many, _ = planned(lib, trashes(B, lib, 1204), mine=PB)
    assert apply.describe(many.steps, ["Laptop"]) == "From Laptop: 1,204 songs moved to the trash"


# ---------- the edge: a rename that never replaces, and the folder on a real disk


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.mark.realdisk
def test_a_rename_never_replaces_a_file_there(tmp_path):
    a, b = write(tmp_path / "a", "a"), write(tmp_path / "b", "b")
    with pytest.raises(FileExistsError):
        apply.rename_new(str(a), str(b))
    assert a.read_text() == "a" and b.read_text() == "b"
    apply.rename_new(str(a), str(tmp_path / "c"))
    assert not a.exists() and (tmp_path / "c").read_text() == "a"


@pytest.mark.realdisk
def test_a_rename_to_the_file_itself_by_another_name_goes_on(tmp_path):
    """A rename of case only on a filesystem that sets case aside finds the file itself at the
    new name (here a second link to it): the file is renamed, nothing replaced."""
    a = write(tmp_path / "a", "a")
    blind = case_blind(tmp_path)
    if not blind:  # a disk that tells case apart: the file's second name made by a link
        os.link(a, tmp_path / "A")
    apply.rename_new(str(a), str(tmp_path / "A"))
    assert (tmp_path / "A").read_text() == "a"
    if blind:  # renamed for real, in case only
        assert "A" in os.listdir(tmp_path) and "a" not in os.listdir(tmp_path)


@pytest.mark.realdisk
def test_a_rename_refused_for_a_file_that_isnt_the_one_moved_when_the_look_fails(
    tmp_path, monkeypatch
):
    a, b = write(tmp_path / "a", "a"), write(tmp_path / "b", "b")

    def gone(x, y):
        raise FileNotFoundError(errno.ENOENT, "gone")

    monkeypatch.setattr(os.path, "samefile", gone)
    with pytest.raises(FileExistsError):
        apply.rename_new(str(a), str(b))
    assert b.read_text() == "b"


@pytest.mark.realdisk
def test_without_the_systems_exclusive_rename_a_hard_link_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(apply, "_EXCL", None)
    a, b = write(tmp_path / "a", "a"), write(tmp_path / "b", "b")
    with pytest.raises(FileExistsError):
        apply.rename_new(str(a), str(b))
    apply.rename_new(str(a), str(tmp_path / "c"))
    assert not a.exists() and (tmp_path / "c").read_text() == "a" and b.read_text() == "b"


def fake_excl(err):
    import ctypes

    def call(a, b):
        ctypes.set_errno(err)
        return -1

    return call


@pytest.mark.realdisk
@pytest.mark.parametrize("err", [errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP])
def test_a_filesystem_refusing_the_exclusive_flag_falls_back_to_a_link(tmp_path, monkeypatch, err):
    monkeypatch.setattr(apply, "_EXCL", fake_excl(err))
    a = write(tmp_path / "a", "a")
    apply.rename_new(str(a), str(tmp_path / "c"))
    assert (tmp_path / "c").read_text() == "a"


@pytest.mark.realdisk
def test_the_exclusive_renames_other_errors_are_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(apply, "_EXCL", fake_excl(errno.EACCES))
    a = write(tmp_path / "a", "a")
    with pytest.raises(PermissionError):
        apply.rename_new(str(a), str(tmp_path / "c"))
    assert a.exists()


@pytest.mark.realdisk
def test_a_filesystem_without_links_looks_then_renames(tmp_path, monkeypatch):
    monkeypatch.setattr(apply, "_EXCL", None)

    def no_link(*args, **kw):
        raise PermissionError(errno.EPERM, "links aren't allowed here")

    monkeypatch.setattr(os, "link", no_link)
    a, b = write(tmp_path / "a", "a"), write(tmp_path / "b", "b")
    with pytest.raises(FileExistsError):
        apply.rename_new(str(a), str(b))
    apply.rename_new(str(a), str(tmp_path / "c"))
    assert (tmp_path / "c").read_text() == "a" and b.read_text() == "b"


@pytest.mark.realdisk
def test_a_links_other_errors_are_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(apply, "_EXCL", None)

    def broken(*args, **kw):
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(os, "link", broken)
    a = write(tmp_path / "a", "a")
    with pytest.raises(OSError, match="input/output"):
        apply.rename_new(str(a), str(tmp_path / "c"))


@pytest.mark.realdisk
def test_windows_own_rename_is_used_there(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(os, "rename", lambda a, b: calls.append((a, b)))
    apply.rename_new("a", "b", platform="win32")
    assert calls == [("a", "b")]


@pytest.mark.realdisk
def test_the_systems_exclusive_rename_is_found_by_platform():
    calls = []

    class Libc:
        def renameat2(self, *args):
            calls.append(args)
            return 0

        def renamex_np(self, *args):
            calls.append(args)
            return 0

    assert apply._excl("linux", Libc())(b"a", b"b") == 0
    assert apply._excl("darwin", Libc())(b"a", b"b") == 0
    assert calls == [(-100, b"a", -100, b"b", 1), (b"a", b"b", 4)]
    assert apply._excl("linux", object()) is None and apply._excl("win32") is None
    assert apply._excl("freebsd14") is None


@pytest.mark.realdisk
@pytest.mark.skipif(not sys.platform.startswith(("linux", "darwin")), reason="Windows' rename")
def test_this_systems_exclusive_rename_is_found_and_refuses_a_name_taken(tmp_path):
    """This system's own (Linux's renameat2, macOS's renamex_np, run on CI's Mac): found in its C
    library, it renames to a free name and refuses one a file holds, touching neither."""
    excl = apply._excl(sys.platform)
    assert excl is not None
    a, b = write(tmp_path / "a", "a"), write(tmp_path / "b", "b")
    assert excl(os.fsencode(a), os.fsencode(b)) == -1 and ctypes.get_errno() == errno.EEXIST
    assert a.read_text() == "a" and b.read_text() == "b"
    assert excl(os.fsencode(a), os.fsencode(tmp_path / "c")) == 0
    assert not a.exists() and (tmp_path / "c").read_text() == "a"


def a_root(tmp_path, library=LIBRARY):
    root = tmp_path / "Music"
    write(root / ".musikata" / "root.json", f'{{"format": 1, "id": "{library}"}}')
    return root


def reader(full):
    """A file read as the scan would, for these tests: its text is its audio."""
    try:
        with open(full, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    return record.Row("x", len(text), digest(text), digest(text + " whole"))


def a_folder(root, trashed=None, tags=None, waiting=None, claimed=lambda: True, trash=True):
    def to_trash(full):
        if trash:
            (trashed if trashed is not None else []).append(full)
            os.remove(full)
        return trash

    return apply.Folder(
        str(root),
        read=reader,
        trash=to_trash,
        write_tags=lambda full, fields: (tags if tags is not None else []).append((full, fields)),
        waiting=waiting or (lambda step: None),
        claimed=claimed,
    )


@pytest.mark.realdisk
def test_the_folder_reads_root_json_the_claim_and_its_room(tmp_path):
    root = a_root(tmp_path)
    folder = a_folder(root, claimed=lambda: False)
    assert folder.library() == LIBRARY and folder.claimed() is False
    size, free = folder.space()
    assert size >= free > 0
    assert apply.Folder(str(tmp_path / "nowhere"), read=reader, trash=bool,
                        write_tags=print, waiting=lambda s: None).library() is None  # fmt: skip


@pytest.mark.realdisk
def test_the_folder_looks_at_a_file_and_the_names_one_with_a_path(tmp_path):
    root = a_root(tmp_path)
    write(root / "x" / "Tidewater.flac", "one")
    write(root / "x" / unicodedata.normalize("NFD", "Café.flac"), "two")
    folder = a_folder(root)
    row = reader(str(root / "x" / "Tidewater.flac"))
    assert folder.matches("x/Tidewater.flac", row) and not folder.matches("x/none.flac", row)
    assert folder.named("x/TIDEWATER.flac") == ["x/Tidewater.flac"]
    assert folder.named("x/Café.flac") == [unicodedata.normalize("NFD", "x/Café.flac")]
    assert folder.named("nowhere/a.flac") == [] and folder.named("Tidewater.flac") == []
    write(root / "top.flac", "top")
    assert folder.named("TOP.flac") == []  # the root listed once this run
    folder.save_batch({"steps": []})  # the next run lists it again
    assert folder.named("TOP.flac") == ["top.flac"]
    assert folder.same("top.flac", "top.flac") and not folder.same("top.flac", "x/Tidewater.flac")
    assert not folder.same("top.flac", "none.flac")  # nothing there: not one file
    found = folder.full("x/Café.flac")
    assert os.path.samefile(found, root / "x" / unicodedata.normalize("NFD", "Café.flac"))
    if not forms_one(root):  # where NFC doesn't open it, found under the disk's spelling
        assert found == str(root / "x" / unicodedata.normalize("NFD", "Café.flac"))


@pytest.mark.realdisk
def test_the_folder_keeps_batch_json_and_reads_it_back(tmp_path):
    root = a_root(tmp_path)
    folder = a_folder(root)
    assert folder.load_batch() is None
    p, _ = one(MOVE)
    assert folder.save_batch(apply.batch_doc(p.steps, ME, T))
    back = folder.load_batch()
    assert back.steps[0].to_json() == p.steps[0].to_json()
    with open(folder.batch_path, "w") as f:
        f.write('{"format": 1, "steps": "cut sh')
    assert folder.load_batch() is None
    with open(folder.batch_path, "w") as f:
        f.write('{"format": 1, "steps": 3}')
    assert folder.load_batch() is None
    assert folder.drop_batch() and not os.path.exists(folder.batch_path)


@pytest.mark.realdisk
def test_the_folder_moves_places_rewrites_trashes_and_writes_tags(tmp_path):
    root = a_root(tmp_path)
    write(root / "a.flac", "a")
    trashed, tags = [], []
    fetched = write(tmp_path / "incoming" / "n.musikata-sync", "n")
    rewrite = write(tmp_path / "incoming" / "a.musikata-sync", "a, louder")
    waits = {"New/n.flac": str(fetched), "a.flac": str(rewrite)}
    folder = a_folder(root, trashed, tags, waiting=lambda s: waits.get(s.path))
    folder.move("a.flac", "Deep/er/a.flac")
    assert (root / "Deep" / "er" / "a.flac").read_text() == "a"
    place = apply.Step(PLACE, "New/n.flac", ("New/n.flac", "h"))
    assert folder.fetched(place)
    folder.place(place)
    assert (root / "New" / "n.flac").read_text() == "n" and not folder.fetched(place)
    write(root / "a.flac", "a")
    folder.rewrite(apply.Step(OUTSIDE, "a.flac", ("a.flac", "h")))
    assert (root / "a.flac").read_text() == "a, louder"
    folder.write_tags("a.flac", {"year": 1})
    assert tags == [(str(root / "a.flac"), {"year": 1})]
    folder.trash("a.flac")
    assert trashed == [str(root / "a.flac")]
    with pytest.raises(FileNotFoundError):
        folder.trash("a.flac")
    nothing = apply.Step(PLACE, "none.flac", ("none.flac", "h"))
    assert not folder.fetched(nothing)
    with pytest.raises(FileNotFoundError):
        folder.place(nothing)
    with pytest.raises(FileNotFoundError):
        folder.rewrite(nothing)


@pytest.mark.realdisk
def test_an_outside_change_put_in_place_writes_again_the_fields_edited_here(tmp_path):
    """Shapes (`sync.transfer`): fields edited here that the sender hadn't seen are written
    again once its file, changed outside MusiKata's fields, is put in place; fields the same
    are left as the file holds them."""
    root = a_root(tmp_path)
    tags = []
    fetched = write(tmp_path / "in" / "a.musikata-sync", "a, louder")
    folder = a_folder(root, tags=tags, waiting=lambda s: str(fetched))
    write(root / "a.flac", "a")
    mine = record.Row("a.flac", fields={"year": 2020})
    folder.rewrite(apply.Step(OUTSIDE, "a.flac", ("a.flac", "h"), now=mine))
    assert (root / "a.flac").read_text() == "a, louder"
    assert tags == [(str(root / "a.flac"), {"year": 2020})]  # the reader here holds no fields
    fetched = write(tmp_path / "in" / "a.musikata-sync", "a, louder still")
    tags.clear()
    folder.rewrite(apply.Step(OUTSIDE, "a.flac", ("a.flac", "h"), now=record.Row("a.flac")))
    assert tags == []  # the same fields: nothing written


@pytest.mark.realdisk
def test_a_file_placed_holds_the_librarys_fields_written_where_its_bytes_hold_others(tmp_path):
    """Decision 1 (Dec 12): a song fetched by its audio holds the fields of the copy that sent
    it; once placed, the library's current fields are written into it (and nothing is written
    when they are the same)."""
    root = a_root(tmp_path)
    tags = []
    fetched = write(tmp_path / "in" / "n.musikata-sync", "n")
    folder = a_folder(root, tags=tags, waiting=lambda s: str(fetched))
    winning = record.Row("New/n.flac", fields={"year": 2021})
    folder.place(apply.Step(PLACE, "New/n.flac", ("New/n.flac", "h"), now=winning))
    assert (root / "New" / "n.flac").read_text() == "n"
    assert tags == [(str(root / "New" / "n.flac"), {"year": 2021})]
    fetched = write(tmp_path / "in" / "m.musikata-sync", "m")
    tags.clear()
    folder.place(apply.Step(PLACE, "New/m.flac", ("New/m.flac", "h"), now=record.Row("x")))
    assert tags == []


@pytest.mark.realdisk
def test_the_folder_keeps_where_the_trash_put_each_file_it_moved_there(tmp_path):
    """Decision 2 (Dec 12): MusiKata knows where it put a file in the trash: each trash a batch
    makes is kept in `trashed.json` with its hashes, so a song a winning edit brings back is
    restored from there; read back in its shapes, entries whose file left the trash dropped."""
    root = a_root(tmp_path)
    write(root / "a.flac", "a")
    write(root / "cover.jpg", "jpeg")
    bin_ = tmp_path / "Trash"
    bin_.mkdir()

    def to_trash(full):
        place = str(bin_ / os.path.basename(full))
        os.replace(full, place)
        return place

    folder = apply.Folder(str(root), read=reader, trash=to_trash, write_tags=print,
                          waiting=lambda s: None)  # fmt: skip
    folder.trash("a.flac")
    folder.trash("cover.jpg")
    kept = apply.load_binned(str(root))
    assert kept == [
        apply.Binned("a.flac", str(bin_ / "a.flac"), 1, digest("a"), digest("a whole")),
        apply.Binned(
            "cover.jpg", str(bin_ / "cover.jpg"), 4, digest("jpeg"), digest("jpeg whole")
        ),  # fmt: skip
    ]
    os.remove(bin_ / "cover.jpg")  # emptied since
    assert [b.path for b in apply.load_binned(str(root))] == ["a.flac"]
    write(root / "b.flac", "b")
    a_folder(root, trashed=[]).trash("b.flac")
    assert [b.path for b in apply.load_binned(str(root))] == ["a.flac"]


@pytest.mark.realdisk
def test_a_file_that_isnt_a_song_is_kept_by_its_whole_hash_worked_out_as_it_is_trashed(tmp_path):
    root = a_root(tmp_path)
    write(root / "notes.txt", "notes")
    bin_ = tmp_path / "Trash"
    bin_.mkdir()

    def to_trash(full):
        place = str(bin_ / os.path.basename(full))
        os.replace(full, place)
        return place

    folder = apply.Folder(str(root), read=lambda full: None, trash=to_trash, write_tags=print,
                          waiting=lambda s: None)  # fmt: skip
    folder.trash("notes.txt")
    import hashlib

    whole = hashlib.sha256(b"notes").hexdigest()
    assert apply.load_binned(str(root)) == [
        apply.Binned("notes.txt", str(bin_ / "notes.txt"), 5, None, whole)
    ]
    os.remove(apply.binned_path(str(root)))
    os.makedirs(apply.binned_path(str(root)))  # trashed.json can't be written: said, and on
    write(root / "more.txt", "more")
    folder.trash("more.txt")
    assert not (root / "more.txt").exists() and apply.load_binned(str(root)) == []


@pytest.mark.realdisk
@pytest.mark.parametrize(
    "doc",
    [
        None,
        {"format": 1, "files": "x"},
        {"format": 1, "files": [3, {"path": "a"}, {"path": "a", "trash": 3, "size": 1}]},
        {"format": 1, "files": [{"path": "a", "trash": "/t/a", "size": -1}]},
        {"format": 1, "files": [{"path": "a", "trash": "/t/a", "size": 1, "hash": "XY"}]},
    ],
)
def test_trashed_json_not_of_its_shape_keeps_only_what_is(tmp_path, doc):
    root = a_root(tmp_path)
    if doc is not None:
        assert store.write_json(apply.binned_path(str(root)), doc, 1)
    assert apply.load_binned(str(root)) == []


@pytest.mark.realdisk
def test_a_linked_folder_is_reached_only_with_this_librarys_mark(tmp_path):
    """The scan marks each linked folder it reaches (`.musikata-link`, the library's id), once:
    a linked folder whose mark is gone (its drive unmounted, the link leading to the empty mount
    point) or another library's is away, and nothing is written under it; a folder that isn't a
    link needs none."""
    from musikata_core import scanner

    root = a_root(tmp_path)
    drive = tmp_path / "drive"
    write_song(drive / "Album" / "a.flac", "one")
    os.symlink(drive, root / "Linked")
    write_song(root / "Plain" / "b.flac", "two")
    folder = a_folder(root)
    tree = scanner.Tree()
    list(scanner.walk(str(root), tree=tree))
    assert tree.links == {"Linked"}
    assert folder.away("Linked/Album/a.flac") == "Linked" and folder.away("Plain/b.flac") is None
    assert apply.mark_links(str(root), tree.links, LIBRARY) == ["Linked"]
    assert apply.mark_links(str(root), tree.links, LIBRARY) == []  # once
    assert folder.away("Linked/Album/a.flac") is None and folder.away("top.flac") is None
    os.rename(drive, tmp_path / "unmounted")
    (tmp_path / "drive").mkdir()  # the empty mount point
    assert folder.away("Linked/Album/new.flac") == "Linked"
    write(drive / apply.LINK_MARK, json.dumps({"format": 1, "id": computer_id(7)}))
    assert folder.away("Linked/x.flac") == "Linked"  # another library's
    (root / ".musikata" / "root.json").unlink()
    assert folder.away("Linked/x.flac") == "Linked"  # no library here to be
    assert apply.mark_links(str(root), ["Gone"], LIBRARY) == [] and not (root / "Gone").exists()
    (root / "Locked").mkdir(mode=0o555)
    assert apply.mark_links(str(root), ["Locked"], LIBRARY) == []  # can't be written: said


@pytest.mark.realdisk
def test_a_drive_without_a_trash_refuses_a_delete(tmp_path):
    root = a_root(tmp_path)
    write(root / "a.flac", "a")
    with pytest.raises(asides.CantTrash):
        a_folder(root, trash=False).trash("a.flac")
    assert (root / "a.flac").exists()


@pytest.mark.realdisk
def test_a_batch_made_on_a_real_folder_end_to_end(tmp_path):
    """A move, a new file placed from its waiting name, and a trash, through `run` on a real
    folder: batch.json written first, the record kept up, nothing renamed over a file."""
    root = a_root(tmp_path)
    for name in ("x/a.flac", "x/b.flac"):
        write(root / name, name)
    base = Library({p: merge.File(digest(p + " whole"), len(p), digest(p)) for p in
                    ("x/a.flac", "x/b.flac")})  # fmt: skip
    new = "x/n.flac"
    fetched = write(tmp_path / "in" / "n.musikata-sync", new)
    entries = [
        entry(B, 1, logs.MOVE, {"from": "x/a.flac", "to": "y/a.flac", "hash": digest("x/a.flac")}),
        entry(B, 2, logs.TRASH, {"path": "x/b.flac", "hash": digest("x/b.flac")}),
        entry(B, 3, logs.FILE, {"path": new, "sha256": digest(new + " whole"), "size": len(new),
                                "hash": digest(new)}),
    ]  # fmt: skip
    p, out = planned(base, *entries)
    trashed = []
    folder = a_folder(root, trashed, waiting=lambda s: str(fetched))
    mine = {k: dataclasses.replace(r, sha256=None) for k, r in rows(base).items()}
    ran = apply.run(p, folder, mine, asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None and len(ran.done) == 3
    assert sorted(ran.rows) == ["x/n.flac", "y/a.flac"] and trashed == [str(root / "x/b.flac")]
    assert (root / "y" / "a.flac").read_text() == "x/a.flac"
    assert (root / "x" / "n.flac").read_text() == new
    assert folder.load_batch() is not None  # until the record is saved


class CaseBlind(apply.Folder):
    """A folder on a filesystem that sets case aside (NTFS, APFS, exFAT), modeled on this one:
    a path not there as given is found whatever its parts' case, as those systems find it."""

    def _spelled(self, parts):
        cur = self.root
        for part in parts:
            names = os.listdir(cur) if os.path.isdir(cur) else []
            cur = os.path.join(cur, next((n for n in sorted(names)
                                          if n.casefold() == part.casefold()), part))  # fmt: skip
        return cur


def write_song(path, audio, fields=None):
    """A song file for these tests: its audio and its fields as JSON."""
    return write(path, json.dumps([audio, fields or {}]))


def song_reader(full):
    try:
        with open(full, encoding="utf-8") as f:
            audio, fields = json.load(f)
    except OSError:
        return None
    return record.Row("x", 3, digest(audio), None, None, fields)


def song_tags(seen):
    def write_tags(full, fields):
        with open(full, encoding="utf-8") as f:
            audio, _ = json.load(f)
        write(pathlib.Path(full), json.dumps([audio, dict(fields)]))
        seen.append((full, dict(fields)))

    return write_tags


def _scanned(folder, paths):
    return {k: dataclasses.replace(folder.look(k), path=k) for k in paths}


@pytest.mark.realdisk
def test_a_folder_renamed_in_case_only_moves_its_file_on_a_case_blind_disk(tmp_path):
    """Another copy renamed ABBA/ to Abba/; here the disk sets case aside and lists the folder
    under the new spelling: the file itself, by key and as one file, is the move's own source,
    never a file the record doesn't hold (the run stopped for a scan at it on every run, and no
    step after it was tried)."""
    root = a_root(tmp_path)
    write_song(root / "ABBA" / "01.flac", "one")
    write_song(root / "Zed" / "z.flac", "zed", {"year": 1})
    f1 = merge.File(digest("one whole"), 3, digest("one"))
    fz = merge.File(digest("zed whole"), 3, digest("zed"), {"year": 1})
    base = Library({"ABBA/01.flac": f1, "Zed/z.flac": fz})
    tags = []
    folder = CaseBlind(str(root), read=song_reader, trash=bool, waiting=lambda s: None,
                       write_tags=song_tags(tags))  # fmt: skip
    mine = _scanned(folder, base.files)
    es = [
        entry(B, 1, logs.MOVE, {"from": "ABBA/01.flac", "to": "Abba/01.flac", "hash": f1.hash}),
        entry(B, 2, logs.TAGS, {"path": "Zed/z.flac", "hash": fz.hash, "fields": {"year": 2}}),
    ]
    p = apply.plan(mine, merge.land(base, es))
    assert folder.named("Abba/01.flac") == ["Abba/01.flac"]  # as the disk lists it: one file
    ran = apply.run(p, folder, mine, asides.Aside(), library=LIBRARY, computer=ME, now=T)
    blind = case_blind(root)  # here the folder step renames it too (decision 3 = B)
    made = [MOVE, TAGS, apply.FOLDER] if blind else [MOVE, TAGS]
    assert ran.stopped is None and [s.kind for s in ran.done] == made
    assert [f for _, f in tags] == [{"year": 2}] and (root / "ABBA" / "01.flac").exists()
    assert ("Abba" if blind else "ABBA") in os.listdir(root)


def one_folder_by_case(monkeypatch):
    """This disk modeled as one that sets case aside, for the folder step: two spellings of a
    name that are there are one folder (`samefile`)."""
    real = os.path.samefile

    def samefile(a, b):
        if os.path.normcase(a).casefold() == os.path.normcase(b).casefold():
            return os.path.lexists(a) or os.path.lexists(b)
        return real(a, b)

    monkeypatch.setattr(apply.os.path, "samefile", samefile)


@pytest.mark.realdisk
def test_the_folder_step_on_a_disk_that_tells_case_apart_does_nothing(tmp_path):
    """Two spellings that are two folders, or a new spelling that isn't there: nothing renamed,
    and recovery reads it as no folder step to finish."""
    root = a_root(tmp_path)
    if case_blind(root):
        pytest.skip("this disk sets case aside: two spellings are one folder here")
    write(root / "lumen drift" / "a.flac", "a")
    folder = a_folder(root)
    assert folder.respell("lumen drift", "Lumen Drift") is False  # no folder of that spelling
    write(root / "Lumen Drift" / "b.flac", "b")
    assert folder.respell("lumen drift", "Lumen Drift") is False  # two folders
    assert folder.respell("gone", "Gone") is False
    assert sorted(os.listdir(root)) == [".musikata", "Lumen Drift", "lumen drift"]
    assert folder.mend("lumen drift", "Lumen Drift") is None


@pytest.mark.realdisk
@pytest.mark.parametrize("keeps", [False, True], ids=["one rename", "through a half-way name"])
def test_the_folder_step_renames_case_only_on_a_disk_that_sets_it_aside(
    tmp_path, monkeypatch, keeps
):
    """The folder step on the folder edge, the disk modeled as setting case aside: one rename,
    or, where the filesystem keeps the old spelling after it, through a hidden half-way name."""
    root = a_root(tmp_path)
    write(root / "lumen drift" / "glass harbor" / "a.flac", "a")
    one_folder_by_case(monkeypatch)
    if keeps:  # the first rename made as nothing, as such a filesystem makes it
        real, calls = apply.rename_new, []

        def rename_new(src, dst):
            calls.append((os.path.basename(src), os.path.basename(dst)))
            if len(calls) > 1:
                real(src, dst)

        monkeypatch.setattr(apply, "rename_new", rename_new)
    folder = a_folder(root)
    assert folder.respell("lumen drift", "Lumen Drift") is True
    assert sorted(os.listdir(root)) == [".musikata", "Lumen Drift"]
    assert (root / "Lumen Drift" / "glass harbor" / "a.flac").read_text() == "a"
    if keeps:
        assert calls[1:] == [("lumen drift", ".lumen drift.musikata-case"),
                             (".lumen drift.musikata-case", "Lumen Drift")]  # fmt: skip
    assert folder.respell("Lumen Drift", "Lumen Drift") is True  # spelled so already


def case_blind_lookups(monkeypatch):
    """This disk's lookups modeled as APFS's where it tells case apart (Linux): a path not there
    as given is found whatever its parts' case, while a listing gives each name as the disk keeps
    it. Patched in os.path for the test alone."""
    lexists, isdir = os.path.lexists, os.path.isdir

    def found(p):
        p = os.fspath(p)
        if lexists(p):
            return p
        parent, name = os.path.split(p)
        up = found(parent) if parent and parent != p else None
        if up is None or not isdir(up):
            return None
        hit = next((n for n in os.listdir(up) if n.casefold() == name.casefold()), None)
        return None if hit is None else os.path.join(up, hit)

    monkeypatch.setattr(os.path, "lexists", lambda p: found(p) is not None)
    monkeypatch.setattr(os.path, "isdir", lambda p: (f := found(p)) is not None and isdir(f))


@pytest.mark.realdisk
def test_the_folder_says_how_it_spells_a_path(tmp_path, monkeypatch):
    """What the record holds a file or a folder by (decision 3's follow-up): each part as the disk
    lists it, a folder in the case it keeps, one in another Unicode form found as `full` finds
    it; nothing there, None. On a disk that sets case aside (APFS on CI's Mac, modeled here),
    another case finds the disk's, and a folder's own name is read afresh: renamed by hand since
    its folder was listed, the new spelling (the folder step's guard, A8.15), where the listing
    cached for the run (the folders above it) gave the old one."""
    root = a_root(tmp_path)
    nfd = unicodedata.normalize("NFD", "Café")
    write(root / "Lumen Drift" / nfd / "a.flac", "a")
    folder = a_folder(root)
    assert folder.spelling("Lumen Drift/Café/a.flac") == f"Lumen Drift/{nfd}/a.flac"
    assert folder.spelling("Lumen Drift") == "Lumen Drift"
    assert folder.spelling("Lumen Drift/none.flac") is None and folder.spelling("x/y") is None
    assert case_blind(root) or folder.spelling("lumen drift/Café") is None
    if not case_blind(root):
        case_blind_lookups(monkeypatch)
    assert folder.spelling("lumen drift/Café") == f"Lumen Drift/{nfd}"
    os.rename(root / "Lumen Drift", root / "LUMEN DRIFT")  # by hand, the root's listing cached
    assert folder.spelling("Lumen Drift") == "LUMEN DRIFT"
    folder.save_batch({"steps": []})  # a run begins: the folders above a path listed again
    assert folder.spelling("lumen drift/Café") == f"LUMEN DRIFT/{nfd}"


@pytest.mark.realdisk
def test_a_folder_step_a_crash_cut_short_is_finished_at_the_next_start(tmp_path, monkeypatch):
    root = a_root(tmp_path)
    write(root / "x" / ".lumen drift.musikata-case" / "a.flac", "a")
    folder = a_folder(root)
    assert folder.mend("x/lumen drift", "x/Lumen Drift") == "x/Lumen Drift"
    assert sorted(os.listdir(root / "x")) == ["Lumen Drift"]
    one_folder_by_case(monkeypatch)
    write(root / "y" / "lumen drift" / "b.flac", "b")
    assert folder.mend("y/lumen drift", "y/Lumen Drift") == "y/lumen drift"  # never renamed
    assert folder.mend("y/Lumen Drift", "y/lumen drift") == "y/lumen drift"  # spelled so


@pytest.mark.realdisk
def test_on_a_case_blind_disk_a_folder_spelled_otherwise_takes_the_librarys_spelling(tmp_path):
    """Decision 3 = B on a real disk that sets case aside (CI's macOS runner): the folder and the
    one inside it spelled otherwise are renamed in case only, parents first, and a file's own name
    in another case too; the record holds the disk's spelling, and the next plan has nothing."""
    root = a_root(tmp_path)
    if not case_blind(root):
        pytest.skip("this disk tells case apart: CI's macOS runner shows it")
    write_song(root / "lumen drift" / "glass harbor" / "01 tidewater.flac", "one", {"year": 1})
    write_song(root / "lumen drift" / "cover.flac", "two")
    f1 = merge.File(digest("one whole"), 3, digest("one"), {"year": 1}, added=1)
    f2 = merge.File(digest("two whole"), 3, digest("two"), added=2)
    library = Library({"Lumen Drift/Glass Harbor/01 Tidewater.flac": f1,
                       "Lumen Drift/cover.flac": f2})  # fmt: skip
    folder = a_folder(root)
    on_disk = ["lumen drift/glass harbor/01 tidewater.flac", "lumen drift/cover.flac"]
    mine = {p: dataclasses.replace(song_reader(str(root / p)), path=p, added=None) for p in on_disk}
    folder._read = song_reader
    p = apply.plan(mine, merge.land(library, []), rule=names.MACOS)
    assert [(s.path, s.to) for s in p.steps if s.kind == apply.FOLDER] == [
        ("lumen drift", "Lumen Drift"),
        ("Lumen Drift/glass harbor", "Lumen Drift/Glass Harbor"),
    ]
    ran = apply.run(p, folder, mine, asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None and ran.waiting == ()
    assert "Lumen Drift" in os.listdir(root) and "lumen drift" not in os.listdir(root)
    assert os.listdir(root / "Lumen Drift" / "Glass Harbor") == ["01 Tidewater.flac"]
    assert sorted(ran.rows) == sorted(library.files)
    assert apply.plan(ran.rows, merge.land(library, []), rule=names.MACOS).steps == ()


@pytest.mark.realdisk
def test_a_file_the_disk_names_in_nfd_is_changed_where_it_is_and_no_twin_folder_made(tmp_path):
    """On a disk that keeps names byte for byte (ext4, NTFS), a folder copied from a Mac holds
    NFD: a tags step acts at the row's own path, and a move into that folder goes into it, never
    into a second folder of the NFC spelling (every run stopped for a scan at the NFC path)."""
    nfc_path = "Café/01 Été.flac"
    nfd_path = unicodedata.normalize("NFD", nfc_path)
    root = a_root(tmp_path)
    if forms_one(root):
        pytest.skip("this disk opens NFC and NFD as one name: no twin folder can be made")
    write_song(root / nfd_path, "one", {"year": 2019})
    write_song(root / "Abba" / "02.flac", "two", {"year": 1})
    f1 = merge.File(digest("one whole"), 3, digest("one"), {"year": 2019})
    f2 = merge.File(digest("two whole"), 3, digest("two"), {"year": 1})
    base = Library({nfc_path: f1, "Abba/02.flac": f2})
    tags = []
    folder = apply.Folder(str(root), read=song_reader, trash=bool, waiting=lambda s: None,
                          write_tags=song_tags(tags))  # fmt: skip
    mine = {
        nfd_path: dataclasses.replace(rows(base)[nfc_path], path=nfd_path, sha256=None),
        "Abba/02.flac": dataclasses.replace(rows(base)["Abba/02.flac"], sha256=None),
    }
    es = [
        entry(B, 1, logs.TAGS, {"path": nfc_path, "hash": f1.hash, "fields": {"year": 2020}}),
        entry(B, 2, logs.MOVE, {"from": "Abba/02.flac", "to": "Café/02.flac", "hash": f2.hash}),
        entry(B, 3, logs.TAGS, {"path": "Café/02.flac", "hash": f2.hash, "fields": {"year": 2}}),
    ]
    p = apply.plan(mine, merge.land(base, es))
    ran = apply.run(p, folder, mine, asides.Aside(), library=LIBRARY, computer=ME, now=T)
    assert ran.stopped is None and len(ran.done) == 3
    assert sorted(n for n in os.listdir(root) if not n.startswith(".")) == [
        "Abba",
        unicodedata.normalize("NFD", "Café"),
    ]
    moved_to = unicodedata.normalize("NFD", "Café") + "/02.flac"  # recorded as the disk holds it
    assert sorted(ran.rows) == sorted([moved_to, nfd_path]) and len(ran.rows) == 2
    assert [f for f, _ in tags] == [
        str(root / nfd_path),
        str(root / unicodedata.normalize("NFD", "Café") / "02.flac"),
    ]


# ---------- the simulation: copies applying through the plan, crashing and starting again


def a_sim(copies, seed, base=None, **kw):
    from syncsim import PATHS, Sim

    sim = Sim(copies, seed=seed, duplicate=0.2, **{"skew_ms": 60_000} | kw)
    sim.found(0)
    for j in range(1, copies):
        sim.pair(0, j)
    sim.start(base or Library({PATHS[0]: song_file("a", year=1), PATHS[1]: song_file("b", year=2)}))
    sim.connect_all()
    sim.run()
    return sim


def landed(sim, i):
    """Copy `i`'s disk holds what its entries land: every file, at its path, as it is."""
    c = sim.copies[i]
    return contents(c.disk.files) == contents(c.outcome.library.files) and c.disk.batch is None


@pytest.mark.parametrize("copies", [2, 3, 4])
@pytest.mark.parametrize("seed", range(12))
def test_copies_crashing_between_any_two_steps_end_the_same_losing_nothing(copies, seed):
    """A8.20 with crashes: the seed's changes of every kind on every copy, copies cut off and
    joined, and each batch crashing before a step of the seed's choosing (or between its record
    saved and batch.json removed) a third of the time, then starting again from its files: every
    copy's disk the library its entries land, no file gone but into its trash by a rule, none
    renamed over another, no step made twice (nothing for a scan to log), no batch.json left."""
    from musikata_core.sync import merge as merge_

    sim = a_sim(copies, seed, drop=0.02, skew_ms=299_000, crash=0.33)
    for _ in range(4):
        sim.random_changes(4)
        if sim.rng.random() < 0.5:
            sim.cut(sim.rng.randrange(copies))
        if sim.rng.random() < 0.5:
            sim.join(sim.rng.randrange(copies))
        sim.connect_all()
    sim.heal()
    assert sim.crashes, sim.log
    outs = [(c.outcome.library, c.outcome.trashed) for c in sim.copies]
    assert all(o == outs[0] for o in outs), sim.log
    for i, c in enumerate(sim.copies):
        assert c.lost == [] and c.impossible == [] and c.disk.refused == 0, sim.log
        assert landed(sim, i), sim.log
        scan = record.difference(c.record.rows, dict(rows_of(c.disk.files)),
                                 whole=lambda q: None)  # fmt: skip
        assert scan.changes == (), sim.log
        assert all(merge_.name_key(p) for p in c.disk.files)


def many(n=25):
    return Library({f"Many/{i:02d}.flac": song_file(f"many {i}") for i in range(n)})


def trash_many(sim, i, n):
    files = sim.copies[i].folder.files
    return sim.change(
        i, logs.TRASH, [{"path": p, "hash": files[p].hash} for p in sorted(files)[:n]]
    )


def test_21_deletes_are_held_on_every_other_copy_and_settled_by_move_to_trash_on_one():
    sim = a_sim(3, 1, many())
    trash_many(sim, 1, 21)  # Laptop removes 21 songs: its own, made at once
    sim.heal()
    assert len(sim.copies[1].disk.files) == 4
    for i in (0, 2):
        c = sim.copies[i]
        assert len(c.disk.files) == 25 and len(c.held) == 1 and len(c.held[0].songs) == 21
    assert sim.copies[0].held[0].listing.id == sim.copies[2].held[0].listing.id  # one listing
    sim.change(2, logs.SETTLE, [apply.settle_change(sim.copies[2].held[0], "trash")])
    sim.heal()
    for i, c in enumerate(sim.copies):
        assert len(c.disk.files) == 4 and c.held == () and landed(sim, i) and c.lost == []
    assert len(sim.copies[0].trash) == 21


def test_keep_them_on_another_copy_sends_the_songs_back_to_every_copy():
    sim = a_sim(3, 2, many())
    trash_many(sim, 1, 21)
    sim.heal()
    (hold,) = sim.copies[0].held
    sim.change(0, logs.SETTLE, [apply.settle_change(hold, "keep")])
    kept = [r for r in sim.copies[0].record.rows.values() if (r.path, r.ident) in set(hold.songs)]
    assert len(kept) == 21
    sim.change(0, logs.FILE, apply.send_back(kept))  # the choosing copy sends them back
    sim.heal()
    for i, c in enumerate(sim.copies):
        assert len(c.disk.files) == 25 and c.held == () and landed(sim, i), (i, sim.log)
        assert c.lost == []


def test_deletes_counted_on_each_receiving_copy_20_here_and_21_on_another():
    """Laptop removes 21 songs while Desktop, apart, removes one of them too: they are 20 on
    Desktop (made) and 21 on Studio-PC (held, its row there); Studio-PC's choice then reaches
    every copy as any change does."""
    sim = a_sim(3, 3, many())
    sim.cut(0)
    trash_many(sim, 1, 21)
    sim.heal(without=(0,))
    (hold,) = sim.copies[2].held
    assert len(hold.songs) == 21 and len(sim.copies[2].disk.files) == 25
    sim.run(until=sim.now + 300_000)  # later, by every clock
    first = sorted(sim.copies[0].folder.files)[0]
    sim.change(0, logs.TRASH, [{"path": first, "hash": sim.copies[0].folder.files[first].hash}])
    sim.join(0)
    sim.heal()
    assert len(sim.copies[0].disk.files) == 4 and sim.copies[0].held == ()
    assert sim.copies[2].held[0].listing.id == hold.listing.id  # one trashed apart: the same
    sim.change(2, logs.SETTLE, [apply.settle_change(hold, "trash")])
    sim.heal()
    for i, c in enumerate(sim.copies):
        assert len(c.disk.files) == 4 and landed(sim, i) and c.lost == []


def test_a_change_set_aside_waits_with_the_songs_later_changes_while_others_flow():
    from syncsim import PATHS

    sim = a_sim(2, 4)
    disk = sim.copies[1].disk
    disk.fail[("tags", PATHS[0])] = OSError(errno.EBUSY, "playing")
    sim.edit(0, PATHS[0], year=5)
    sim.edit(0, PATHS[1], year=6)
    sim.heal()
    c = sim.copies[1]
    assert c.disk.files[PATHS[0]].fields["year"] == 1 and c.disk.files[PATHS[1]].fields["year"] == 6
    assert c.set_aside.changes.keys() == {(PATHS[0], song_file("a").hash)}
    sim.move(0, PATHS[0], "Elsewhere/a.flac")  # a later change of it waits behind it
    sim.heal()
    assert PATHS[0] in c.disk.files and "Elsewhere/a.flac" not in c.disk.files
    del disk.fail[("tags", PATHS[0])]
    sim.retry(1, asides.STOPPED, (PATHS[0],))  # it stops playing: tried again
    assert c.set_aside.changes == {} and landed(sim, 1)
    assert c.disk.files["Elsewhere/a.flac"].fields["year"] == 5


def test_a_received_file_whose_path_another_took_meanwhile_is_renamed_never_written_over():
    """Laptop adds a song at a path where, on Desktop, a file of its own came since its last
    scan: the batch stops for a scan, which logs Desktop's file, and the merge keeps both
    (the later renamed) on every copy."""
    sim = a_sim(2, 5)
    path = "New/Small Hours.flac"
    mine = song_file("desktop's own", title="Mine")
    sim.copies[0].disk.files[path] = mine  # put there by hand, not yet scanned
    sim.add(1, path, "laptop's", title="Theirs")
    sim.heal()
    c = sim.copies[0]
    assert c.disk.files[path] == mine and c.ran[-1].stopped == apply.RESCAN
    sim.scan(0, dict(c.disk.files))
    sim.heal()
    for i, x in enumerate(sim.copies):
        titles = sorted(
            f.fields.get("title") for p, f in x.disk.files.items() if p.startswith("New/")
        )
        assert titles == ["Mine", "Theirs"] and landed(sim, i) and x.disk.refused == 0


@pytest.mark.parametrize("path", ["AC:DC/x.flac", "CON.flac", "x./y.flac", "a" * 256])
def test_on_windows_a_name_windows_cant_make_is_refused_whatever_the_plans_rule(path):
    """A8.15: a stream's `:`, a device, a trailing dot, a name too long, refused as a name (set
    aside) before Windows takes it for another file; elsewhere the rule alone decides."""
    with pytest.raises(OSError) as e:
        apply.refused_here(path, "win32")
    assert e.value.errno == errno.EINVAL and asides.reason_of(e.value)[0] == asides.NAME
    apply.refused_here(path, "linux")
    apply.refused_here("Abba/x.flac", "win32")
