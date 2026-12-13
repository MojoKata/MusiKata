"""Which change wins (src/musikata_core/sync/merge.py; A8.11, R20.21): every pair of change kinds
(a tag edit, a rating, a move, a rename, a trash, a new file, replaced audio, a change outside
MusiKata's fields, an exclusion and its inclusion, a playlist's list, a smart rule, a dismissal and
its restore, a setting, a colour, a settle choosing a field's value, and kinds landed elsewhere:
a join, a missing song) made on two copies, on one song and on two, on one field and on two, apart
and one after seeing the other, the clocks tied (the tie by log identity) and apart either way:
the same outcome in either order and with either twice, nothing lost, and what lost listed; three
copies; before and after through the entries held (a copy that applied an entry before one it had
seen); the rename's every shape; two files at one path and the plain name coming back; a trash
against each kind that keeps a song and each that doesn't; playlists' whole lists and a list
written over a file's lines; an entry marked ahead; changes, and choices, that aren't their kind's
shape; and Hypothesis over random sets of entries in any order.

Why: every copy works out what lands from the entries alone, in whatever order they came. A rule
that depends on that order, or a value that loses without a listing, is a library that differs from
copy to copy or a change gone with no one told (A8.20; testing.md, "Shapes": `sync.merge`)."""

import dataclasses
import itertools
import posixpath
import random

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from syncsim import computer_id, digest, log_id, song_file

from musikata_core.sync import log as logs
from musikata_core.sync import merge
from musikata_core.sync.merge import (
    FILES,
    PLACE,
    TRASH,
    Causal,
    Library,
    land,
    renamed,
    suffix_name,
    write_list,
)

T = 1_765_465_200_000  # 2025-12-11 15:00 UTC
A, B, C, D = log_id(1), log_id(2), log_id(3), log_id(4)
PA, PB, PC, PD = computer_id(1), computer_id(2), computer_id(3), computer_id(4)
WHO = {A: (PA, "Desktop"), B: (PB, "Laptop"), C: (PC, "Studio-PC"), D: (PD, "Den")}
ONE, TWO = "Lumen Drift/Glass Harbor/01 Tidewater.flac", "Lumen Drift/Glass Harbor/02 Undertow.flac"
F1, F2 = song_file("one", year=2019, genre="Electronic"), song_file("two", year=2019)
BASE = Library({ONE: F1, TWO: F2}, {("setting", "tags.history_days"): 90})


def entry(log, n, time, kind, *changes, seen=None, name=None):
    """An entry of `log` numbered `n`, made at T + `time` ms, having seen `seen`."""
    computer, own = WHO[log]
    if name is None and kind in logs.PLACING:
        name = own
    prev = logs.NONE if n == 1 else digest(f"{log}{n - 1}")
    seen = dict(seen or {}) | ({log: n - 1} if n > 1 else {})
    record = {"kind": kind} if kind in logs.CLUSTER_KINDS else None
    return logs.make(
        log, n, prev, computer, T + time, seen, kind, kind, changes, name=name, record=record
    )


def song(path=ONE, f=F1):
    return {"path": path, "hash": f.hash}


def outcomes(base, entries, ahead=()):
    """The outcome in every order of `entries`, and with each twice: all one."""
    first = land(base, entries, ahead)
    for order in itertools.permutations(entries):
        assert land(base, order, ahead) == first
    assert land(base, [*entries, *entries], ahead) == first
    return first


def conflicts(out, name):
    return [c for c in out.conflicts if c.field == name]


# ---------- before and after


def test_entries_apart_and_one_after_the_other():
    a = entry(A, 1, 0, "tags", song())
    b = entry(B, 1, 0, "tags", song(), seen={A: 1})
    c = entry(C, 1, 0, "tags", song())
    causal = Causal([a, b, c])
    ra, rb, rc = (A, 1), (B, 1), (C, 1)
    assert causal.before(ra, rb) and not causal.before(rb, ra)
    assert causal.apart(ra, rc) and causal.apart(rb, rc) and not causal.apart(ra, rb)
    assert not causal.before(ra, ra) and not causal.apart(ra, ra)


def test_an_entry_comes_after_what_an_entry_it_had_seen_had_seen():
    """A8.10: a copy may apply B's entry before A's that B had seen; what it then makes came after
    A's all the same, through B's."""
    a = entry(A, 1, 0, "tags", song())
    b = entry(B, 1, 5, "tags", song(), seen={A: 1})
    c = entry(C, 1, 9, "tags", song(), seen={B: 1})  # C applied b, not yet a
    causal = Causal([a, b, c])
    assert causal.before((A, 1), (C, 1))
    assert causal.past((C, 1)) == {A: 1, B: 1, C: 0}


def test_a_seen_naming_an_entry_not_held_takes_the_nearest_held_below_it():
    b1 = entry(B, 1, 0, "tags", song(), seen={A: 1})
    c = entry(C, 1, 0, "tags", song(), seen={B: 5})  # B's 2 to 5 not here yet
    causal = Causal([b1, c])
    assert causal.past((C, 1)) == {A: 1, B: 5, C: 0}


def test_seen_vectors_claiming_each_other_end_and_land_the_same_in_any_order():
    """No true log makes two entries each after the other; entries that claim it still land."""
    a = entry(A, 1, 0, "tags", song() | {"fields": {"year": 1}}, seen={B: 1})
    b = entry(B, 1, 5, "tags", song() | {"fields": {"year": 2}}, seen={A: 1})
    out = outcomes(BASE, [a, b])
    assert out.library.files[ONE].fields["year"] in (1, 2)


def test_an_entrys_own_log_counts_up_to_it_whatever_its_seen_says():
    a1 = entry(A, 1, 0, "tags", song())
    a2 = logs.make(A, 2, a1.fingerprint, PA, T, {A: 7}, "tags", "", [])
    causal = Causal([a1, a2])
    assert causal.past((A, 2))[A] == 1


def test_a_fork_lands_one_of_its_entries_the_same_everywhere():
    a = entry(A, 1, 0, "tags", song() | {"fields": {"year": 1}})
    other = entry(A, 1, 0, "tags", song() | {"fields": {"year": 2}})
    out = outcomes(BASE, [a, other])
    assert len(out.passed) == 0 and out.library.files[ONE].fields["year"] in (1, 2)


def test_the_order_lands_every_entry_after_those_it_came_after_then_the_latest_last():
    a = entry(A, 1, 50, "tags", song())
    b = entry(B, 1, 10, "tags", song(), seen={A: 1})  # its clock behind, made after a
    c = entry(C, 1, 30, "tags", song())
    assert Causal([c, b, a]).order() == [(C, 1), (A, 1), (B, 1)]


# ---------- every pair of change kinds


KINDS = (
    "tags", "rating", "move", "rename", "trash", "file", "replace", "outside", "exclude",
    "include", "playlist", "rule", "dismiss", "restore", "settings", "colour", "introduction",
    "settle", "missing",
)  # fmt: skip
KEEPS = {"tags", "rating", "move", "rename", "replace", "outside"}
SONGS = {0: (ONE, F1), 1: (TWO, F2)}


def change(kind, author, path, f, variant):
    """A change of `kind` by `author` (0 or 1, its value its own) on the song at `path`, its field
    `variant` (0 or 1: year or genre, one place or another, one setting or another)."""
    stem = path.rsplit("/", 1)[1].removesuffix(".flac")
    named = song(path, f)
    match kind:
        case "tags":
            return named | {"fields": {("year", "genre")[variant]: f"{author}"}}
        case "rating":
            return named | {"stars": 3 + author}
        case "move":
            return {"from": path, "to": f"Moved {author}{variant}/{stem}.flac", "hash": f.hash}
        case "rename":
            return {"from": path, "to": f"Lumen Drift/Glass Harbor/{stem} {author}{variant}.flac",
                    "hash": f.hash}  # fmt: skip
        case "trash" | "missing":
            return named
        case "file":
            g = song_file(f"new {author} {stem}")
            return {"path": f"New/{stem} {variant}.flac", "sha256": g.sha256, "size": 3,
                    "hash": g.hash}  # fmt: skip
        case "replace":
            g = song_file(f"rip {author}")
            new = {"sha256": g.sha256, "size": 4, "hash": g.hash, "fields": {"year": author}}
            return named | {"new": new}
        case "outside":
            return named | {"sha256": digest(f"out {author}"), "nonsound": digest(f"{author}")}
        case "exclude" | "include":
            return {"path": f"Folder {variant}"}
        case "playlist":
            return {"path": f"List {variant}.m3u8", "lines": [[path, f.hash]] * (author + 1)}
        case "rule":
            return {"path": f"Smart {variant}.m3u8", "rule": {"rating": 3 + author}}
        case "dismiss" | "restore":
            return {"key": f"tags-from-path {stem} {variant}"}
        case "settings":
            return {"setting": ("tags.history_days", "tags.id3_version")[variant],
                    "value": author}  # fmt: skip
        case "colour":
            return {"computer": computer_id(variant), "colour": f"#00000{author}"}
        case "settle":  # a choice of a field's value, as a change of that field (keeping none)
            return {"field": ("year", "genre")[variant], "key": None, "songs": [named],
                    "value": f"{author}"}  # fmt: skip
    return named  # introduction, missing: other modules'


def sets(kind, author, path, variant):
    """What a change by `author` sets, each subject to its value, to tell two that disagree:
    a field of a song, a song's place or content, a path's files, a value beside the files."""
    c = change(kind, author, path, *SONGS[0 if path == ONE else 1][1:], variant)
    match kind:
        case "tags" | "settle":
            return {(path, ("year", "genre")[variant]): str(author)}
        case "rating":
            return {(path, "rating"): 3 + author}
        case "move" | "rename":
            return {(path, PLACE): c["to"]}
        case "replace":  # its year: unless a replace made apart makes it a file of its own
            return {(path, "year"): author, (path, "content"): c["new"]["sha256"]}
        case "outside":
            return {(path, "outside"): (c["sha256"], c["nonsound"])}
        case "file":
            return {("files", c["path"]): c["sha256"]}
        case "exclude" | "include" | "dismiss" | "restore" | "playlist" | "rule":
            family = {"include": "exclude", "restore": "dismiss"}.get(kind, kind)
            value = kind in ("exclude", "dismiss") or c.get("lines") or c.get("rule")
            return {(family, c.get("key") or c["path"]): value}
        case "settings" | "colour":
            return {(kind, variant): author}
    return {}


def a_pair(k1, k2, same_song, same_field, after, times):
    s1 = SONGS[0]
    s2 = SONGS[0] if same_song else SONGS[1]
    v2 = 0 if same_field else 1
    kind = {"rename": "move"}
    e1 = entry(A, 1, times[0], kind.get(k1, k1), change(k1, 0, *s1, 0))
    seen = {A: 1} if after else None
    e2 = entry(B, 1, times[1], kind.get(k2, k2), change(k2, 1, *s2, v2), seen=seen)
    return e1, e2, sets(k1, 0, s1[0], 0), sets(k2, 1, s2[0], v2)


def origins(base, entries):
    """Every file the base and the entries hold: none may leave but into the trash."""
    out = {f.origin for f in base.files.values()}
    for e in entries:
        for c in e.obj["changes"]:
            if e.kind == "file":
                out.add(c["sha256"])
            elif e.kind == "replace":
                out.add(c["new"]["sha256"])
    return out


def check_pair(k1, k2, same_song, same_field, after, times):
    e1, e2, set1, set2 = a_pair(k1, k2, same_song, same_field, after, times)
    out = outcomes(BASE, [e1, e2])
    kept = {f.origin for f in out.library.files.values()} | {f.origin for f in out.trashed}
    assert origins(BASE, [e1, e2]) <= kept  # nothing lost
    both = [c for c in out.conflicts if {(A, 1), (B, 1)} <= {i.ref for i in c.items}]
    later = e2 if after or (times[1], B) > (times[0], A) else e1
    if after:  # one after seeing the other: nothing listed between them (two files at one path
        # aside: a file added where the other's is, which no copy holding it would make)
        assert {c.field for c in both} <= {FILES}
        return
    trashes = {k1, k2} & {"trash"} and ({k1, k2} - {"trash"}) & KEEPS
    expected = set()
    if same_song and trashes:  # a trash against a change that keeps the song: the change
        expected.add(TRASH)
        assert len(out.library.files) == 2  # the song kept, wherever it is, whatever its audio
    if k1 == k2 == "replace":
        set1.pop((ONE, "year"), None)
    if same_song and {k1, k2} == {"replace", "outside"}:  # the old rip changed: both kept, the
        # old one placed when it was, the new one renamed
        assert len(out.library.files) == 3 and out.trashed == ()
        assert [c.field for c in out.conflicts if c.field == FILES] == [FILES]
    for key in set1.keys() & set2.keys():
        if merge.canonical(set1[key]) == merge.canonical(set2[key]):
            continue
        if key[1] == "content" or key[0] == "files":  # two files at one path: both, renamed
            expected.add(FILES)
            assert any(f"({WHO[later.log][1]})" in p for p in out.library.files)
        else:
            scopes = {"exclude": "excluded", "dismiss": "dismissed", "playlist": "list",
                      "settings": "setting"}  # fmt: skip
            name = key[1] if key[0] in (ONE, TWO) else scopes.get(key[0], key[0])
            expected.add(name)
            (c,) = [c for c in both if c.field == name]
            assert c.items[0].ref == (later.log, later.n)  # the latest landed
    assert {c.field for c in both} == expected


@pytest.mark.parametrize("k1, k2", list(itertools.product(KINDS, KINDS)))
def test_every_pair_of_change_kinds_lands_the_same_in_any_order_nothing_lost_and_listed(k1, k2):
    """R20.21's table, every pair of kinds: on one song and two, one field and two, made apart
    and one after seeing the other, the clocks tied (the greater log identity latest) and apart
    either way. Either order, either twice: one outcome; no file but into the trash; made apart
    and disagreeing, one listing holding both, the latest landed; one after the other, none."""
    for same_song, same_field, after in itertools.product((True, False), repeat=3):
        for times in ((0, 0), (0, 60_000), (60_000, 0)):
            check_pair(k1, k2, same_song, same_field, after, times)


# ---------- per field, the latest


def tags(log, n, time, path=ONE, f=F1, seen=None, **fields):
    return entry(log, n, time, "tags", song(path, f) | {"fields": fields}, seen=seen)


def test_different_fields_of_one_song_both_land_and_nothing_is_listed():
    out = outcomes(BASE, [tags(A, 1, 0, year=2020), tags(B, 1, 0, genre="Ambient")])
    assert out.library.files[ONE].fields == {"year": 2020, "genre": "Ambient"}
    assert out.conflicts == ()


def test_one_field_set_two_ways_the_latest_wins_and_both_are_listed():
    out = outcomes(BASE, [tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021)])
    assert out.library.files[ONE].fields["year"] == 2020
    (c,) = out.conflicts
    assert (c.field, c.song) == ("year", (ONE, F1.hash))
    assert [(i.value, i.computer) for i in c.items] == [(2020, PA), (2021, PB)]


def test_clocks_tied_the_greater_log_identity_is_latest():
    out = outcomes(BASE, [tags(A, 1, 0, year=2020), tags(B, 1, 0, year=2021)])
    assert out.library.files[ONE].fields["year"] == 2021  # B > A


def test_one_value_set_on_two_copies_apart_is_no_disagreement():
    out = outcomes(BASE, [tags(A, 1, 0, year=2020), tags(B, 1, 5, year=2020)])
    assert out.conflicts == ()


def test_a_value_set_after_seeing_another_replaces_it_unlisted():
    out = outcomes(BASE, [tags(A, 1, 9, year=2020), tags(B, 1, 3, year=2021, seen={A: 1})])
    assert out.library.files[ONE].fields["year"] == 2021 and out.conflicts == ()


def test_three_copies_apart_are_one_conflict_with_every_value():
    out = outcomes(BASE, [tags(A, 1, 1, year=1), tags(B, 1, 2, year=2), tags(C, 1, 3, year=3)])
    (c,) = out.conflicts
    assert [i.value for i in c.items] == [3, 2, 1]


def test_three_copies_one_replacing_another_after_seeing_it_leaves_two_values():
    """R20.21: a value an entry replaced after seeing it is in no listing."""
    a, b = tags(A, 1, 1, year=1), tags(B, 1, 2, year=2)
    c = tags(C, 1, 3, year=3, seen={A: 1})
    out = outcomes(BASE, [a, b, c])
    (x,) = out.conflicts
    assert [i.value for i in x.items] == [3, 2]


def test_a_cleared_field_lands_as_cleared():
    out = outcomes(BASE, [tags(A, 1, 0, genre=None)])
    assert "genre" not in out.library.files[ONE].fields


def test_a_rating_is_a_field_set_two_ways_too():
    a = entry(A, 1, 0, "rating", song() | {"stars": 5})
    b = entry(B, 1, 9, "rating", song() | {"stars": 2})
    out = outcomes(BASE, [a, b])
    assert out.library.files[ONE].fields["rating"] == 2
    assert [c.field for c in out.conflicts] == ["rating"]


def test_a_change_outside_musikatas_fields_lands_its_hash_and_fingerprint():
    a = entry(A, 1, 0, "outside", song() | {"sha256": "c" * 64, "nonsound": "d" * 64})
    out = outcomes(BASE, [a, tags(B, 1, 5, year=2000)])
    f = out.library.files[ONE]
    assert (f.sha256, f.nonsound, f.origin, f.fields["year"]) == (
        "c" * 64,
        "d" * 64,
        F1.sha256,
        2000,
    )


def test_values_beside_the_files_land_per_key_the_latest():
    s = [entry(log, 1, t, "settings", {"setting": "tags.history_days", "value": v})
         for log, t, v in ((A, 5, 30), (B, 1, 180))]  # fmt: skip
    out = outcomes(BASE, s)
    assert out.library.values[("setting", "tags.history_days")] == 30
    (c,) = out.conflicts
    assert (c.field, c.key, c.song) == ("setting", "tags.history_days", None)


@pytest.mark.parametrize(
    "kind, change, scope, key, value",
    [
        ("exclude", {"path": "Old"}, "excluded", "Old", True),
        ("include", {"path": "Old"}, "excluded", "Old", False),
        ("dismiss", {"key": "k"}, "dismissed", "k", True),
        ("restore", {"key": "k"}, "dismissed", "k", False),
        ("rule", {"path": "S.m3u8", "rule": {"rating": 4}}, "rule", "S.m3u8", {"rating": 4}),
        ("colour", {"computer": PA, "colour": "#112233"}, "colour", PA, "#112233"),
        ("playlist", {"path": "R.m3u8", "lines": [[ONE, F1.hash]]}, "list", "R.m3u8",
         [[ONE, F1.hash]]),
    ],
)  # fmt: skip
def test_each_value_beside_the_files_lands_under_its_scope_and_key(kind, change, scope, key, value):
    out = land(BASE, [entry(A, 1, 0, kind, change)])
    assert out.library.values[(scope, key)] == value


def test_the_same_two_saves_over_an_album_are_a_conflict_per_song():
    a = entry(
        A, 1, 0, "tags", song() | {"fields": {"year": 1}}, song(TWO, F2) | {"fields": {"year": 1}}
    )
    b = entry(B, 1, 9, "tags", song() | {"fields": {"year": 2}})
    out = outcomes(BASE, [a, b])
    assert out.library.files[TWO].fields["year"] == 1  # only one touched it: unlisted
    assert [c.song[0] for c in out.conflicts] == [ONE]


# ---------- moves and two files at one path


def move(log, n, time, to, path=ONE, f=F1, seen=None):
    return entry(log, n, time, "move", {"from": path, "to": to, "hash": f.hash}, seen=seen)


def add(log, n, time, path, content, seen=None, **fields):
    g = song_file(content)
    c = {"path": path, "sha256": g.sha256, "size": len(content), "hash": g.hash}
    return entry(log, n, time, "file", c | {"fields": fields}, seen=seen)


def test_moved_two_ways_the_latest_move_wins_and_the_places_are_listed():
    out = outcomes(BASE, [move(A, 1, 5, "X/a.flac"), move(B, 1, 1, "Y/b.flac")])
    assert "X/a.flac" in out.library.files and ONE not in out.library.files
    (c,) = out.conflicts
    assert (c.field, [i.value for i in c.items]) == (PLACE, ["X/a.flac", "Y/b.flac"])


def test_moved_to_one_place_on_two_copies_is_no_disagreement():
    out = outcomes(BASE, [move(A, 1, 5, "X/a.flac"), move(B, 1, 1, "X/a.flac")])
    assert "X/a.flac" in out.library.files and out.conflicts == ()


def test_an_edit_made_apart_from_a_move_finds_the_song_where_it_went():
    out = outcomes(BASE, [move(A, 1, 0, "X/a.flac"), tags(B, 1, 0, year=1999)])
    assert out.library.files["X/a.flac"].fields["year"] == 1999


def test_an_edit_after_a_replace_made_apart_finds_the_song_by_its_path():
    g = song_file("better")
    new = {"sha256": g.sha256, "size": 6, "hash": g.hash, "fields": {"genre": "Rock"}}
    r = entry(A, 1, 0, "replace", song() | {"new": new})
    out = outcomes(BASE, [r, tags(B, 1, 5, year=1999)])
    f = out.library.files[ONE]
    assert (f.hash, f.fields) == (g.hash, {"genre": "Rock", "year": 1999})
    assert [x.origin for x in out.trashed] == [F1.origin]


def test_two_files_added_at_one_path_both_stay_the_later_renamed():
    out = outcomes(BASE, [add(A, 1, 0, "New/x.flac", "a"), add(B, 1, 9, "New/x.flac", "b")])
    files = out.library.files
    assert files["New/x.flac"].hash == digest("a") and files["New/x (Laptop).flac"].hash == digest(
        "b"
    )
    (c,) = out.conflicts
    assert (c.field, c.song, c.landed) == (FILES, ("New/x.flac", None), False)
    assert sorted(i.value["path"] for i in c.items) == ["New/x (Laptop).flac", "New/x.flac"]


def test_the_same_file_added_at_one_path_twice_is_one_file_from_its_earliest_add():
    g = song_file("same")
    c1 = {"path": "N/x.flac", "sha256": g.sha256, "size": 4, "hash": g.hash,
          "added": logs.iso(T + 50)}  # fmt: skip
    c2 = c1 | {"added": logs.iso(T + 10)}
    out = outcomes(BASE, [entry(A, 1, 60, "file", c1), entry(B, 1, 70, "file", c2)])
    assert out.library.files["N/x.flac"].added == T + 10
    assert len(out.library.files) == 3 and out.conflicts == ()


def test_a_file_moved_onto_another_at_its_place_is_renamed_as_the_later():
    out = outcomes(BASE, [add(A, 1, 0, "X/a.flac", "a"), move(B, 1, 9, "X/a.flac")])
    assert set(out.library.files) == {TWO, "X/a.flac", "X/a (Laptop).flac"}
    assert out.library.files["X/a (Laptop).flac"].hash == F1.hash


def test_a_file_moved_onto_one_from_before_the_log_is_the_later():
    out = outcomes(BASE, [move(A, 1, 0, TWO)])
    assert out.library.files[TWO].hash == F2.hash
    assert out.library.files[TWO.replace(".flac", " (Desktop).flac")].hash == F1.hash


def test_two_replacements_made_apart_are_two_files_at_its_path():
    def rip(log, time, content):
        g = song_file(content)
        new = {"sha256": g.sha256, "size": 3, "hash": g.hash}
        return entry(log, 1, time, "replace", song() | {"new": new})

    out = outcomes(BASE, [rip(A, 0, "a"), rip(B, 9, "b")])
    files = out.library.files
    assert files[ONE].hash == digest("a")
    assert files[ONE.replace(".flac", " (Laptop).flac")].hash == digest("b")
    assert [c.field for c in out.conflicts] == [FILES]


def test_three_files_at_one_path_take_the_name_then_two_then_three():
    adds = [add(log, 1, t, "N/x.flac", log) for log, t in ((A, 0), (B, 5), (C, 9))]
    extra = add(C, 2, 20, "N/x.flac", "c2", seen={A: 1, B: 1})
    out = outcomes(BASE, [*adds, extra])
    assert sorted(p for p in out.library.files if p.startswith("N/")) == [
        "N/x (Laptop).flac", "N/x (Studio-PC 2).flac", "N/x (Studio-PC).flac", "N/x.flac",
    ]  # fmt: skip


def test_the_plain_name_comes_back_when_its_file_goes_to_the_trash():
    """R20.21: of several renamed files kept, the earliest added takes the plain name."""
    a = add(A, 1, 0, "N/x.flac", "a")
    b = add(
        B,
        1,
        9,
        "N/x.flac",
        "b",
    )
    c = add(C, 1, 12, "N/x.flac", "c")
    g = song_file("a")
    t = entry(A, 2, 30, "trash", {"path": "N/x.flac", "hash": g.hash}, seen={B: 1, C: 1})
    out = outcomes(BASE, [a, b, c, t])
    files = out.library.files
    assert files["N/x.flac"].hash == digest("b") and files["N/x (Studio-PC).flac"].hash == digest(
        "c"
    )
    assert [f.hash for f in out.trashed] == [g.hash]


# ---------- the trash


def trash(log, n, time, path=ONE, f=F1, seen=None):
    return entry(log, n, time, "trash", song(path, f), seen=seen)


@pytest.mark.parametrize("kind", ["tags", "rating", "move", "replace", "outside"])
@pytest.mark.parametrize("later", ["trash", "change"])
def test_a_trash_loses_to_each_change_that_keeps_a_song_made_apart(kind, later):
    k = entry(B, 1, 9 if later == "change" else 0, kind, change(kind, 1, ONE, F1, 0))
    out = outcomes(BASE, [trash(A, 1, 9 if later == "trash" else 0), k])
    assert len(out.library.files) == 2  # kept, wherever it is, whatever its audio
    (c,) = conflicts(out, TRASH)
    assert [i.value for i in c.items] == [kind, TRASH]
    assert [i.computer for i in c.items] == [PB, PA]


@pytest.mark.parametrize("kind", ["exclude", "dismiss", "playlist", "settings"])
def test_a_trash_beats_what_doesnt_keep_a_song(kind):
    k = entry(B, 1, 9, kind, change(kind, 1, ONE, F1, 0))
    out = outcomes(BASE, [trash(A, 1, 0), k])
    assert ONE not in out.library.files and [f.origin for f in out.trashed] == [F1.origin]
    assert conflicts(out, TRASH) == []


def test_a_trash_made_after_seeing_the_change_trashes_unlisted():
    out = outcomes(BASE, [tags(B, 1, 9, year=1), trash(A, 1, 0, seen={B: 1})])
    assert ONE not in out.library.files and out.conflicts == ()


def test_a_trash_after_one_change_but_apart_from_another_loses():
    k1, k2 = tags(B, 1, 0, year=1), tags(C, 1, 0, genre="x")
    out = outcomes(BASE, [k1, k2, trash(A, 1, 9, seen={B: 1})])
    assert ONE in out.library.files
    (c,) = conflicts(out, TRASH)
    assert [i.ref for i in c.items] == [(C, 1), (A, 1)]


def test_two_trashes_one_after_a_change_trash_it():
    k = tags(B, 1, 0, year=1)
    out = outcomes(BASE, [k, trash(A, 1, 9), trash(C, 1, 9, seen={B: 1})])
    assert ONE not in out.library.files


def test_a_song_moved_apart_from_its_trash_stays_at_its_new_place():
    out = outcomes(BASE, [trash(A, 1, 9), move(B, 1, 0, "X/a.flac")])
    assert "X/a.flac" in out.library.files and ONE not in out.library.files


def test_a_song_back_from_the_trash_at_a_name_taken_since_is_the_earlier():
    """The trash's author put a new file at the plain name after it; the song an edit kept comes
    back to its name, and the new file, the later, is renamed."""
    t = trash(A, 1, 0)
    new = add(A, 2, 5, ONE, "newer")
    out = outcomes(BASE, [t, new, tags(B, 1, 9, year=1)])
    assert out.library.files[ONE].hash == F1.hash
    assert out.library.files[ONE.replace(".flac", " (Desktop).flac")].hash == digest("newer")


# ---------- the rename


@pytest.mark.parametrize(
    "name, suffix",
    [
        ("Laptop", "Laptop"),
        ('a/b\\c:d*e?f"g<h>i|j', "a_b_c_d_e_f_g_h_i_j"),
        ("tab\there", "tab_here"),
        ("CON", "CON_"),
        ("lpt1.desk", "lpt1_.desk"),
        ("  Desk. ", "Desk"),
        ("...", merge.NO_NAME),
        ("", merge.NO_NAME),
        ("x" * 200, "x" * merge.NAME_MAX),
        ("Café", "Café"),
    ],
)
def test_the_name_added_is_cleaned_under_the_strictest_rule(name, suffix):
    assert suffix_name(name) == suffix
    assert renamed("A/01 x.flac", name, lambda key: False) == f"A/01 x ({suffix}).flac"


def test_a_name_taken_counts_on_case_set_aside():
    taken = {merge.name_key("A/x (laptop).flac"), merge.name_key("A/X (LAPTOP 2).flac")}
    assert renamed("A/x.flac", "Laptop", taken.__contains__) == "A/x (Laptop 3).flac"


def test_a_name_without_an_extension_and_a_long_one_cut_before_the_suffix():
    assert renamed("README", "Laptop", lambda k: False) == "README (Laptop)"
    long = "A/" + "é" * 119 + ".flac"
    out = renamed(long, "Laptop", lambda k: False)
    last = out.rsplit("/", 1)[1]
    assert last.endswith(" (Laptop).flac") and len(last) <= 120
    assert len(last.encode()) <= 255


def test_the_rename_takes_the_name_in_the_entry_not_the_one_now():
    """A computer renamed after placing a file, or removed since: its entry's name is used."""
    a = add(A, 1, 0, "N/x.flac", "a")
    b = entry(B, 1, 9, "file", {"path": "N/x.flac", "sha256": "e" * 64, "size": 1},
              name="Old Laptop")  # fmt: skip
    out = outcomes(BASE, [a, b])
    assert "N/x (Old Laptop).flac" in out.library.files


def test_two_renames_in_one_set_take_their_names_in_order():
    a = add(A, 1, 0, "N/x.flac", "a")
    b1 = add(B, 1, 5, "N/x.flac", "b1")
    b2 = add(B, 2, 6, "N/x.flac", "b2")
    files = outcomes(BASE, [a, b1, b2]).library.files
    assert files["N/x (Laptop).flac"].hash == digest("b1")
    assert files["N/x (Laptop 2).flac"].hash == digest("b2")


# ---------- playlists


def plist(log, n, time, lines, seen=None):
    return entry(log, n, time, "playlist", {"path": "Road Trip.m3u8", "lines": lines}, seen=seen)


def test_a_playlist_changed_on_two_copies_the_latest_whole_list_and_the_other_listed():
    a = plist(A, 1, 9, [[ONE, F1.hash], [TWO, F2.hash]])
    b = plist(B, 1, 0, [[TWO, F2.hash]])
    out = outcomes(BASE, [a, b])
    assert out.library.values[("list", "Road Trip.m3u8")] == [[ONE, F1.hash], [TWO, F2.hash]]
    (c,) = out.conflicts
    assert (c.field, c.key, [i.value for i in c.items][1]) == (
        "list",
        "Road Trip.m3u8",
        [[TWO, F2.hash]],
    )


def test_a_playlist_with_a_song_not_in_the_library_lands_as_listed():
    out = outcomes(BASE, [plist(A, 1, 0, [["Gone/x.flac", None]])])
    assert out.library.values[("list", "Road Trip.m3u8")] == [["Gone/x.flac", None]]


EXTINF = "#EXTINF:240,Lumen Drift - Tidewater"


def test_a_list_is_matched_to_the_files_lines_by_path_keeping_their_extinf():
    lines = [(ONE, "h1", [EXTINF]), (TWO, "h2", ["# a comment", "#EXTINF:1,x"])]
    out = write_list(lines, [(TWO, "h2"), (ONE, "h1")])
    assert out == [(TWO, "h2", ["# a comment", "#EXTINF:1,x"]), (ONE, "h1", [EXTINF])]


def test_a_song_moved_is_matched_by_its_hash():
    out = write_list([("Old/a.flac", "h1", [EXTINF])], [("New/a.flac", "h1")])
    assert out == [("New/a.flac", "h1", [EXTINF])]


def test_a_song_listed_twice_keeps_its_own_lines_in_their_order():
    lines = [(ONE, "h1", ["first"]), (TWO, "h2", None), (ONE, "h1", ["second"])]
    out = write_list(lines, [(ONE, "h1"), (ONE, "h1"), (TWO, "h2")])
    assert [x[2] for x in out] == [["first"], ["second"], None]


def test_a_line_new_to_the_list_or_one_without_a_hash_is_new():
    out = write_list([(ONE, "h1", ["kept"])], [("X.flac", None), (ONE.upper(), None)])
    assert out == [("X.flac", None, None), (ONE.upper(), None, None)]


def test_a_path_in_another_unicode_form_is_the_same_line():
    out = write_list([("Café.flac", None, ["x"])], [("Café.flac", None)])
    assert out == [("Café.flac", None, ["x"])]


# ---------- an entry marked ahead


def test_a_value_set_by_an_entry_marked_ahead_is_listed_with_the_value_it_replaced():
    a = tags(A, 1, 10 * 60_000, year=2030)
    out = outcomes(BASE, [a], ahead={(A, 1)})
    (c,) = out.conflicts
    assert c.ahead and [i.value for i in c.items] == [2030, 2019]
    assert outcomes(BASE, [a]).conflicts == ()  # on a copy whose clock it didn't run ahead of


def test_an_ahead_entry_over_a_value_set_since_lists_that_value():
    a = tags(A, 1, 0, year=2020)
    b = tags(B, 1, 10 * 60_000, year=2030, seen={A: 1})
    out = land(BASE, [a, b], {(B, 1)})
    (c,) = out.conflicts
    assert [i.value for i in c.items] == [2030, 2020]


def test_an_ahead_entry_setting_the_value_there_is_no_listing():
    out = land(BASE, [tags(A, 1, 0, year=2019)], {(A, 1)})
    assert out.conflicts == ()


def test_an_ahead_value_beside_the_files_lists_the_one_it_replaced():
    s = entry(A, 1, 0, "settings", {"setting": "tags.history_days", "value": 30})
    (c,) = land(BASE, [s], {(A, 1)}).conflicts
    assert c.ahead and [i.value for i in c.items] == [30, 90]


# ---------- what isn't a change of its kind


@pytest.mark.parametrize(
    "kind, change, why",
    [
        ("tags", "not a change", "not an object"),
        ("tags", {"hash": F1.hash}, "path isn't text"),
        ("tags", {"path": ONE, "hash": 7}, "hash isn't text"),
        ("tags", {"path": ONE, "fields": []}, "fields isn't an object"),
        ("tags", {"path": "Nowhere.flac", "hash": "f" * 64}, "names no song here"),
        ("rating", {"path": ONE, "stars": "5"}, "stars isn't a number"),
        ("move", {"from": ONE, "to": 5}, "to isn't text"),
        ("file", {"path": "N.flac"}, "sha256 isn't text"),
        ("file", {"path": "N.flac", "sha256": "e" * 64, "size": -1}, "size isn't a number"),
        ("file", {"path": "N.flac", "sha256": "e" * 64, "added": "Tuesday"}, "added isn't a time"),
        ("replace", {"path": ONE, "new": "x"}, "new isn't an object"),
        ("playlist", {"path": "L.m3u8", "lines": [["a"]]},
         "lines isn't a list of paths and hashes"),
        ("settings", {"value": 1}, "setting isn't text"),
    ],
)  # fmt: skip
def test_a_change_not_of_its_kinds_shape_is_passed_by_and_said(kind, change, why):
    out = land(BASE, [entry(A, 1, 0, kind, change)])
    assert [(p.ref, p.index, p.why) for p in out.passed] == [((A, 1), 0, why)]
    assert out.library == BASE


ROWS = [{"value": "trash", "computers": [PA], "entries": [[A, 1]]}]


@pytest.mark.parametrize(
    "kind, change, why",
    [
        ("settle", {"value": 1}, "field isn't text"),
        ("settle", {"field": "year"}, "value missing"),
        ("settle", {"field": "year", "key": "k", "songs": [song()], "value": 1},
         "a song's listing has no key"),
        ("settle", {"field": "year", "songs": [], "value": 1}, "songs isn't a list of songs"),
        ("settle", {"field": "year", "songs": "x", "value": 1}, "songs isn't a list of songs"),
        ("settle", {"field": "year", "songs": ["x"], "value": 1}, "a song isn't an object"),
        ("settle", {"field": "year", "songs": [{"path": "../x"}], "value": 1},
         "isn't a path under the root"),
        ("settle", {"field": "trash", "songs": [song()], "value": 1}, "value isn't a row's"),
        ("settle", {"field": "rating", "songs": [song()], "value": "5"}, "value isn't a rating"),
        ("settle", {"field": "rating", "songs": [song()], "value": True}, "value isn't a rating"),
        ("settle", {"field": "outside", "songs": [song()], "value": ["a"]},
         "value isn't a whole hash and a fingerprint"),
        ("settle", {"field": "place", "songs": [song()], "value": ".musikata/x.flac"},
         "isn't a path under the root"),
        ("settle", {"field": "files", "songs": [], "value": []}, "songs isn't the one path"),
        ("settle", {"field": "files", "songs": [{"path": ONE}], "value": []},
         "value isn't the files kept"),
        ("settle", {"field": "files", "songs": [{"path": ONE}], "value": [{"path": ONE}]},
         "sha256 isn't text"),
        ("settle", {"field": "setting", "value": 1}, "key isn't text"),
        ("settle", {"field": "list", "key": "R.m3u8", "value": [[1]]},
         "lines isn't a list of paths and hashes"),
        ("unsettle", {"field": "year", "songs": [song()]}, "rows isn't a list of rows"),
        ("unsettle", {"field": "year", "songs": [song()], "rows": ["x"]},
         "a row without its value"),
        ("unsettle", {"field": "year", "songs": [song()], "rows": [{"value": 1, "computers": [1]}]},
         "a row not of its shape"),
        ("unsettle", {"field": "year", "songs": [song()], "rows": [{"value": 1, "songs": "x"}]},
         "a row not of its shape"),
        ("unsettle", {"field": "year", "songs": [song()], "rows": [{"value": 1, "time": "Tue"}]},
         "a row's time isn't a time"),
        ("unsettle", {"field": "year", "songs": [song()],
                      "rows": [{"value": 1, "entries": [[A, 0]]}]},
         "isn't an entry: a log and a number"),
        ("unsettle", {"field": "trash", "songs": [song()], "rows": ROWS, "settle": "x"},
         "isn't an entry: a log and a number"),
        ("unsettle", {"field": "trash", "songs": [song()], "rows": ROWS, "settle": [A, 9]},
         "undoes a choice not held"),
    ],
)  # fmt: skip
def test_a_choice_not_of_its_shape_is_passed_by_and_said(kind, change, why):
    out = outcomes(BASE, [entry(C, 1, 0, kind, change)])
    assert [p.why for p in out.passed] == [why] and out.library == BASE


def test_a_choice_of_many_deletes_is_applys_and_a_song_named_that_isnt_here_is_passed_by():
    """The many-deletes hold's choice is `apply`'s (nothing lands here); a choice naming a song
    no file is lands on the others it names."""
    deletes = {"field": "deletes", "key": PB, "entries": [[B, 1]], "songs": [song()],
               "value": "keep"}  # fmt: skip
    nowhere = {"path": "Nowhere.flac", "hash": "f" * 64}
    year = {"field": "year", "key": None, "songs": [nowhere, song()], "value": 1999}
    out = outcomes(BASE, [entry(C, 1, 0, "settle", deletes), entry(C, 2, 1, "settle", year)])
    assert out.passed == () and out.library.files[ONE].fields["year"] == 1999


def test_a_choice_undone_after_its_values_were_dropped_lists_them_from_the_rows_it_carries():
    """The values a choice closed, their entries dropped once stable (A8.10, the base holding
    what landed), come back from the rows its Undo carries, each with its computers and time; a
    row naming other songs puts nothing back on this one."""
    base = Library({ONE: dataclasses.replace(F1, fields={**F1.fields, "year": 2021})})
    rows = [
        {"value": 2021, "computers": [PB], "entries": [[B, 1]], "time": logs.iso(T + 9),
         "songs": [song()]},
        {"value": 2020, "computers": [PA, PC], "entries": [[A, 1]], "time": logs.iso(T),
         "songs": [song()]},
        {"value": 1, "computers": [], "entries": [[C, 1]], "songs": [song()]},
        {"value": 7, "computers": [PA], "entries": [[A, 2]], "songs": [song(TWO, F2)]},
    ]  # fmt: skip
    undo = {"field": "year", "key": None, "songs": [song()], "settle": [C, 2], "rows": rows}
    out = outcomes(base, [entry(D, 1, 30, "unsettle", undo, seen={A: 2, B: 1, C: 2})])
    (c,) = out.conflicts
    assert [(i.ref, i.computer, i.time, i.value) for i in c.items] == [
        ((B, 1), PB, T + 9, 2021), ((A, 1), PA, T, 2020), ((C, 1), "", 0, 1),
    ]  # fmt: skip
    assert out.library.files[ONE].fields["year"] == 2021
    other = undo | {"rows": [rows[3]]}
    assert outcomes(base, [entry(D, 1, 30, "unsettle", other)]).conflicts == ()
    before = {"field": "setting", "key": "k", "settle": [C, 2], "rows": [{"value": 1}]}
    assert outcomes(base, [entry(D, 1, 30, "unsettle", before)]).library == base


@pytest.mark.parametrize("undone", [False, True])
def test_a_place_chosen_is_in_the_view_of_a_change_naming_audio_two_files_hold(undone):
    """Rule B over a choice: two files of one audio, one moved two ways apart and the losing
    place chosen (and that choice undone): a later edit naming the song by where its author saw
    it lands on that file, never the other of that audio."""
    x1 = merge.File(digest("X 1"), 40, digest("audio X"), {"title": "one"}, None, 2)
    x2 = merge.File(digest("X 2"), 41, digest("audio X"), {"title": "two"}, None, 3)
    base = Library({"a/1.flac": x1, "b/2.flac": x2})
    h = x1.hash
    a1 = entry(A, 1, 0, "move", {"from": "a/1.flac", "to": "X/1.flac", "hash": h})
    b1 = entry(B, 1, 9, "move", {"from": "a/1.flac", "to": "Y/1.flac", "hash": h})
    (c,) = land(base, [a1, b1]).conflicts
    rows = [{"value": i.value, "computers": [i.computer], "entries": [list(i.ref)],
             "songs": [{"path": "Y/1.flac", "hash": h}]} for i in c.items]  # fmt: skip
    chosen = {"field": "place", "key": None, "songs": [{"path": "Y/1.flac", "hash": h}],
              "value": "X/1.flac"}  # fmt: skip
    es = [a1, b1, entry(C, 1, 20, "settle", chosen, seen={A: 1, B: 1})]
    where = "X/1.flac"
    if undone:
        undo = {"field": "place", "key": None, "songs": [{"path": "Y/1.flac", "hash": h}],
                "settle": [C, 1], "rows": rows}  # fmt: skip
        es.append(entry(C, 2, 30, "unsettle", undo))
        where = "Y/1.flac"
    es.append(entry(C, len(es) - 1, 40, "tags", {"path": where, "hash": h,
                                                 "fields": {"title": "edited"}}))  # fmt: skip
    out = outcomes(base, es)
    assert out.library.files[where].fields["title"] == "edited"
    assert out.library.files["b/2.flac"].fields["title"] == "two"


def test_entries_of_kinds_landed_elsewhere_and_of_a_newer_format_change_nothing():
    newer = logs.read(logs.canonical(
        {"format": 2, "log": B, "n": 1, "prev": logs.NONE, "kind": "tags", "changes": [song()]}
    ))  # fmt: skip
    record = {"kind": "introduction"}
    join = logs.make(A, 1, logs.NONE, PA, T, {}, "introduction", "", [], record=record)
    out = land(BASE, [newer, join, entry(C, 1, 0, "later-kind", {"path": ONE})])
    assert out.library == BASE and out.passed == () and out.conflicts == ()


# ---------- properties


TWIN = "lumen drift/glass harbor/01 tidewater.flac"  # ONE but for case: another song
F3 = song_file("twin", year=2018)
COPY = "Copies/01 Tidewater.flac"  # another file of ONE's audio
F4 = merge.File(digest("one copy whole"), 2, F1.hash, {"year": 2017})
WIDE = Library({**BASE.files, TWIN: F3, COPY: F4}, BASE.values)  # the pool's base
POOL = {**SONGS, 2: (TWIN, F3), 3: (COPY, F4)}


def random_entries(seed, count, pool=SONGS):
    """`count` entries of three copies, each made after a random part of what the others made,
    each on a song of `pool`."""
    rng = random.Random(seed)
    made = {A: [], B: [], C: []}
    out = []
    for _ in range(count):
        log = rng.choice((A, B, C))
        seen = {k: rng.randint(0, len(v)) for k, v in made.items() if k != log and v}
        kind = rng.choice(KINDS[:10])
        path, f = pool[rng.randrange(len(pool))]
        name = rng.choice((None, "\U0001f600" * 64)) if kind in logs.PLACING else None
        e = entry(log, len(made[log]) + 1, rng.randint(0, 600_000), kind,
                  change(kind, rng.randrange(3), path, f, rng.randrange(2)), seen=seen,
                  name=name)  # fmt: skip
        made[log].append(e)
        out.append(e)
    return out


@settings(deadline=None)
@given(st.integers(0, 2**32), st.integers(1, 10), st.randoms(use_true_random=False))
def test_any_set_of_entries_lands_the_same_in_any_order_or_twice_and_loses_no_file(
    seed, count, rnd
):
    for base, pool in ((BASE, SONGS), (WIDE, POOL)):
        entries = random_entries(seed, count, pool)
        first = land(base, entries)
        shuffled = entries * 2
        rnd.shuffle(shuffled)
        assert land(base, shuffled) == first
        kept = {f.origin for f in first.library.files.values()} | {f.origin for f in first.trashed}
        assert origins(base, entries) <= kept


# ---------- the edges of one file found with another


def test_a_name_cut_to_its_bytes_keeps_whole_characters():
    out = renamed("A/" + "𝄞" * 119 + ".flac", "Laptop", lambda k: False)
    last = out.rsplit("/", 1)[1]
    assert last.endswith(" (Laptop).flac") and len(last.encode()) <= 255
    assert last.removesuffix(" (Laptop).flac") == "𝄞" * ((255 - 14) // 4)


def test_a_file_moved_onto_the_same_file_is_two_files_its_edits_and_names_going_with_each():
    """Finding 8: a copy of ONE added elsewhere, an album edit over both, then moved onto ONE: two
    files at one path, the moved one renamed, each with its edits and every name it was known by
    (a move never makes two files one: they may have been changed apart)."""
    y = "Copies/01 Tidewater.flac"
    c = {"path": y, "sha256": F1.sha256, "size": F1.size, "hash": F1.hash,
         "fields": dict(F1.fields), "added": logs.iso(T + 99)}  # fmt: skip
    a1 = entry(A, 1, 0, "file", c)
    both = [song(ONE) | {"fields": {"title": "T"}}, song(y) | {"fields": {"title": "T"}}]
    a2 = entry(A, 2, 1, "tags", *both)
    a3 = entry(A, 3, 2, "move", {"from": y, "to": ONE, "hash": F1.hash})
    out = outcomes(BASE, [a1, a2, a3])
    moved = "Lumen Drift/Glass Harbor/01 Tidewater (Desktop).flac"
    assert set(out.library.files) == {ONE, TWO, moved}
    assert [c.field for c in out.conflicts] == [FILES]
    assert out.library.files[ONE].fields["title"] == out.library.files[moved].fields["title"] == "T"
    assert (y, F1.hash) in out.names[moved] and out.library.files[moved].added == T + 99


def test_the_same_file_added_at_one_path_later_keeps_the_first_adds_time():
    g = song_file("same")
    c1 = {"path": "N/x.flac", "sha256": g.sha256, "size": 4, "hash": g.hash,
          "added": logs.iso(T + 10)}  # fmt: skip
    out = outcomes(BASE, [entry(A, 1, 60, "file", c1),
                          entry(B, 1, 70, "file", c1 | {"added": logs.iso(T + 50)})])  # fmt: skip
    assert out.library.files["N/x.flac"].added == T + 10


def test_a_move_made_apart_that_loses_moves_nothing():
    """B's move came after more entries than A's (so lands after it) but is earlier: A's stands."""
    b1 = entry(B, 1, 0, "settings", {"setting": "x", "value": 1})
    b2 = entry(B, 2, 1, "move", {"from": ONE, "to": "Y/b.flac", "hash": F1.hash})
    a = move(A, 1, 5, "X/a.flac")
    out = outcomes(BASE, [a, b1, b2])
    assert "X/a.flac" in out.library.files and "Y/b.flac" not in out.library.files
    assert [c.field for c in out.conflicts] == [PLACE]


def test_two_files_at_one_path_one_trashed_since_are_listed_no_more():
    a = add(A, 1, 0, "N/x.flac", "a")
    b = add(B, 1, 9, "N/x.flac", "b")
    g = song_file("b")
    t = entry(B, 2, 20, "trash", {"path": "N/x (Laptop).flac", "hash": g.hash}, seen={A: 1})
    out = outcomes(BASE, [a, b, t])
    assert "N/x (Laptop).flac" not in out.library.files and out.conflicts == ()


# ---------- the simulation: copies over a faulty network, each folder landed by the merge


def a_sim(copies, seed, **kw):
    """`copies` paired, their folders two songs, their clocks within a minute (unless `skew_ms`
    says otherwise)."""
    from syncsim import PATHS, Sim

    sim = Sim(copies, seed=seed, duplicate=0.2, **{"skew_ms": 60_000} | kw)
    sim.found(0)
    for j in range(1, copies):
        sim.pair(0, j)
    sim.start(Library({PATHS[0]: song_file("a", year=1), PATHS[1]: song_file("b", year=2)}))
    sim.connect_all()
    sim.run()
    return sim


def agreed(o):
    """What copies holding the same entries hold alike (an ahead mark is the receiver's own)."""
    return o.library, o.trashed, o.passed, [c for c in o.conflicts if not c.ahead]


def held(files):
    """What a folder's files hold, by path (when each was added is the index's, not the file's)."""
    return {p: (f.sha256, f.hash, merge.canonical(f.fields), f.nonsound) for p, f in files.items()}


def unlisted(sim, i):
    """The values copy `i` lost with no listing: each field a `tags`, `rating` or `replace` set on
    a song still in the folder (found by the name its entry gave, one place only), neither landed,
    replaced by an entry made after seeing it (on a song of that name), nor in a conflict of that
    field holding its entry."""
    c = sim.copies[i]
    out, applied = c.outcome, sim.applied(i)
    causal = Causal(applied)
    where = {}  # each name a song was known by: where it is now
    for path, names in out.names.items():
        for name in names:
            where.setdefault(name, set()).add(path)

    def sets(e):
        for ch in e.obj["changes"]:
            if not isinstance(ch, dict):
                continue
            name = (ch.get("path"), ch.get("hash"))
            paths = set() if name in out.gone else where.get(name, set())
            if e.kind == "tags":
                values = ch.get("fields", {})
            elif e.kind == "rating":
                values = {"rating": ch.get("stars")}
            elif e.kind == "replace":
                values = ch["new"].get("fields", {})
            else:
                continue
            for field_, value in values.items():
                yield paths, field_, value

    writes = [(e, paths, f, v) for e in applied for paths, f, v in sets(e)]
    missing = []
    for e, paths, name, value in writes:
        if len(paths) != 1:
            continue
        (path,) = paths
        if merge.canonical(out.library.files[path].fields.get(name)) == merge.canonical(value):
            continue
        if any(path in p and f == name and causal.before((e.log, e.n), (x.log, x.n))
               for x, p, f, _ in writes):  # fmt: skip
            continue
        if any(k.field == name and (e.log, e.n) in {it.ref for it in k.items}
               for k in out.conflicts):  # fmt: skip
            continue
        missing.append((e.log, e.n, path, name, value))
    return missing


@pytest.mark.slow  # whole scenarios over the simulated network: a second or two each
@pytest.mark.parametrize("copies", [2, 3, 4])
@settings(deadline=None)
@given(seed=st.integers(0, 2**32 - 1), drop=st.sampled_from([0.0, 0.02]))
@example(seed=194, drop=0.02)  # a row known by a name a trashed file of its audio had
@example(seed=111090798, drop=0.0)  # a row that is the file trashed, its name another's now
def test_copies_changing_apart_on_a_faulty_network_end_the_same_losing_nothing(copies, seed, drop):
    """A8.20's properties over the seed's own scenario (changes of every kind on every copy, from
    what each folder holds, copies cut off and joined, connections dropped, entries delivered
    twice), then every copy joined: every copy's folder, trash and listings the same; no file
    left a folder but into its trash, by a rule; every value that lost listed; the entries
    applied twice land as once."""
    sim = a_sim(copies, seed, drop=drop, skew_ms=299_000)
    sim.copies[-1].name = "\U0001f600" * 64  # a long name of four-byte characters: the rename fits
    for _ in range(4):
        sim.random_changes(4)
        if sim.rng.random() < 0.5:
            sim.cut(sim.rng.randrange(copies))
        if sim.rng.random() < 0.5:
            sim.join(sim.rng.randrange(copies))
        sim.connect_all()
    sim.heal()
    outs = [agreed(c.outcome) for c in sim.copies]
    assert all(o == outs[0] for o in outs), sim.log
    for i, c in enumerate(sim.copies):
        assert c.lost == [] and c.impossible == [], sim.log
        assert held(c.disk.files) == held(c.outcome.library.files), sim.log  # made on its disk
        assert c.disk.refused == 0, sim.log
        assert unlisted(sim, i) == [], sim.log
        applied = sim.applied(i)
        assert land(sim.base, applied * 2, sim.ahead(i)) == c.outcome


def test_a_copy_offline_while_the_others_change_ends_as_they_do():
    from syncsim import PATHS

    sim = a_sim(3, 5)
    sim.cut(2)
    sim.edit(0, PATHS[0], year=2020)
    sim.edit(2, PATHS[0], year=2021)  # offline: apart from 0's
    sim.move(1, PATHS[1], "Elsewhere/b.flac")
    sim.trash(2, PATHS[1])  # apart from the move: the move keeps it
    sim.run()
    sim.join(2)
    sim.heal()
    for c in sim.copies:
        assert "Elsewhere/b.flac" in c.folder.files and c.lost == []
        assert sorted(x.field for x in c.outcome.conflicts) == ["trash", "year"]
    assert agreed(sim.copies[0].outcome) == agreed(sim.copies[2].outcome)


def test_three_copies_each_pair_apart_make_one_listing_of_three_on_every_copy():
    from syncsim import PATHS

    sim = a_sim(3, 9)
    for i in range(3):
        sim.cut(i)
    for i in range(3):
        sim.edit(i, PATHS[0], year=2000 + i)
    for i in range(3):
        sim.join(i)
    sim.heal()
    for c in sim.copies:
        (x,) = worked_out_of(c)
        assert sorted(r.value for r in x.rows) == [2000, 2001, 2002]


def worked_out_of(c):
    from musikata_core.sync import listings

    return listings.worked_out(c.outcome.conflicts)


def test_two_files_added_at_one_path_apart_are_renamed_alike_on_every_copy():
    from syncsim import PATHS

    sim = a_sim(3, 11)
    sim.cut(1)
    sim.add(0, PATHS[2], "mine")
    sim.add(1, PATHS[2], "theirs")
    sim.join(1)
    sim.heal()
    names = [sorted(c.folder.files) for c in sim.copies]
    assert names[0] == names[1] == names[2]
    assert sum("(" in p for p in names[0]) == 1


def test_a_clock_run_ahead_lists_what_it_won_on_the_copies_it_ran_ahead_of():
    from syncsim import PATHS

    sim = a_sim(2, 3, skew_ms=0)
    sim.copies[1].clock.skew_ms = 10 * 60_000
    sim.edit(0, PATHS[0], year=2020)
    sim.run()
    sim.edit(1, PATHS[0], year=2030)
    sim.heal()
    here, there = sim.copies
    assert [x.ahead for x in here.outcome.conflicts] == [True]
    assert there.outcome.conflicts == ()
    assert (
        here.folder.files[PATHS[0]].fields["year"]
        == 2030
        == there.folder.files[PATHS[0]].fields["year"]
    )


# ---------- applied once what it had seen is


def test_an_entry_is_applied_once_every_entry_it_had_seen_is():
    """A copy holding C's entry, made after B's, before B's arrives: it waits, so no change lands
    before what its author saw, and a copy's `seen` is what its folder holds."""
    a = entry(A, 1, 0, "tags", song())
    b = entry(B, 1, 0, "tags", song(), seen={A: 1})
    c1 = entry(C, 1, 0, "tags", song(), seen={B: 1})
    c2 = entry(C, 2, 0, "tags", song())
    assert merge.ready({}, [c1, c2]) == {}
    assert merge.ready({}, [c1, c2, b]) == {}
    assert merge.ready({}, [c2, c1, b, a]) == {A: 1, B: 1, C: 2}
    assert merge.ready({A: 1}, [b, c1]) == {A: 1, B: 1, C: 1}


def test_an_entry_whose_past_was_dropped_here_is_applied():
    c = entry(C, 1, 0, "tags", song(), seen={B: 4})
    b6 = entry(B, 6, 0, "tags", song())
    assert merge.ready({}, [c], floor={B: 4}) == {C: 1}
    assert merge.ready({}, [b6], floor={B: 5}) == {B: 6}
    assert merge.ready({}, [b6]) == {}  # 1 to 5 not here: waits


# ---------- review findings (#204)


def test_case_twins_in_the_base_both_moved_and_one_added_beside_them_then_trashed():
    """Finding 1: two paths one name but for case (a folder from a filesystem that tells case
    apart) are two songs: both moved, each lands; a file added at one of their names is renamed
    as two files at one path are; both trashed then, nothing raises and nothing is lost."""
    x, y = song_file("x", title="X"), song_file("y", title="Y")
    twins = Library({"a/Song.flac": x, "a/song.flac": y})
    m1 = entry(A, 1, 0, "move", {"from": "a/Song.flac", "to": "b/1.flac", "hash": x.hash})
    m2 = entry(A, 2, 1, "move", {"from": "a/song.flac", "to": "b/2.flac", "hash": y.hash})
    out = outcomes(twins, [m1, m2])
    assert set(out.library.files) == {"b/1.flac", "b/2.flac"}
    one = Library({"a/Song.flac": x})
    f = {"path": "a/song.flac", "sha256": y.sha256, "size": 1, "hash": y.hash}
    added = entry(B, 1, 0, "file", f)
    assert set(outcomes(one, [added]).library.files) == {"a/Song.flac", "a/song (Laptop).flac"}
    gone = [
        added,
        entry(B, 2, 1, "trash", {"path": "a/song (Laptop).flac", "hash": y.hash}),
        entry(A, 1, 5, "trash", {"path": "a/Song.flac", "hash": x.hash}, seen={B: 2}),
    ]
    out = outcomes(one, gone)
    assert out.library.files == {} and {f.sha256 for f in out.trashed} == {x.sha256, y.sha256}


def test_a_rename_never_takes_the_name_of_a_case_twin_still_there():
    """Finding 1: one of two names one but for case moved away, the other still holds the name:
    a file renamed beside them takes the next free name, never the twin's path."""
    x, y, w, z = (song_file(c) for c in "xywz")
    base = Library({"a/S (Laptop).flac": x, "a/s (laptop).flac": y, "a/S.flac": w})
    m = entry(A, 1, 0, "move", {"from": "a/s (laptop).flac", "to": "b/away.flac", "hash": y.hash})
    f = entry(B, 1, 5, "file", {"path": "a/S.flac", "sha256": z.sha256, "size": 1, "hash": z.hash})
    out = outcomes(base, [m, f])
    files = out.library.files
    assert files["a/S (Laptop).flac"] == x and files["a/S (Laptop 2).flac"].sha256 == z.sha256
    assert set(files) == {"a/S (Laptop).flac", "a/S (Laptop 2).flac", "a/S.flac", "b/away.flac"}


@pytest.mark.parametrize("first", ["outside", "replace"])
def test_a_replace_and_an_outside_change_made_apart_keep_both_files_at_its_path(first):
    """Finding 2: a better rip put in on one copy, the old rip's ReplayGain changed on another
    apart: neither is lost, nor a file made of one's audio and the other's bytes. The two are
    two files at one path, the later placed renamed, whichever lands first; nothing to the trash."""
    x = song_file("x", title="X")
    rip = song_file("x better rip")
    base = Library({"a/X.flac": x})
    new = {"sha256": rip.sha256, "size": 9, "hash": rip.hash}
    gain = {"path": "a/X.flac", "hash": x.hash, "sha256": digest("x gain"), "nonsound": digest("g")}
    replace = {"path": "a/X.flac", "hash": x.hash, "new": new}
    if first == "outside":  # the replace comes after an entry more, so lands after
        lead = entry(A, 1, 0, "settings", {"setting": "s", "value": 1})
        r, o = entry(A, 2, 10, "replace", replace), entry(B, 1, 5, "outside", gain)
    else:
        lead = entry(B, 1, 0, "settings", {"setting": "s", "value": 1})
        r, o = entry(A, 1, 10, "replace", replace), entry(B, 2, 5, "outside", gain)
    out = outcomes(base, [lead, r, o])
    files = out.library.files
    assert set(files) == {"a/X.flac", "a/X (Desktop).flac"} and out.trashed == ()
    kept, renamed_ = files["a/X.flac"], files["a/X (Desktop).flac"]
    assert (kept.hash, kept.sha256, kept.nonsound) == (x.hash, digest("x gain"), digest("g"))
    assert (renamed_.hash, renamed_.sha256) == (rip.hash, rip.sha256)
    assert [c.field for c in out.conflicts] == [FILES]


def test_an_outside_change_naming_audio_the_song_never_had_is_passed_by():
    """Finding 2: an outside change is kept only while it names the song's audio."""
    o = entry(A, 1, 0, "outside", {"path": ONE, "hash": digest("other audio"),
                                   "sha256": digest("w"), "nonsound": digest("n")})  # fmt: skip
    out = outcomes(BASE, [o])
    assert out.library == BASE and [p.why for p in out.passed] == [
        "names audio the song doesn't hold"
    ]


@pytest.mark.parametrize(
    "path, name, last",
    [
        ("a/Song.flac", "😀" * 64, "Song (" + "😀" * 25 + ").flac"),
        ("a/x." + "й" * 124, "Laptop", None),
        ("a/1." + "長" * 83, "Laptop", None),
        ("a/x." + "e" * 250, "L", None),
        ("a/name.", "Laptop", "name (Laptop)"),
        ("a/x.flac ", "Laptop", "x (Laptop).flac"),
        ("a/x.tar.gz", "Laptop", "x.tar (Laptop).gz"),
    ],
)
def test_the_rename_returns_for_any_name_and_extension_within_the_strictest_lengths(
    path, name, last
):
    """Finding 3 (and 12's extension): a display name of four-byte characters, or an extension
    long or not Latin, left no room for the name, and the rename never returned on any copy. The
    name put in is cut to 100 bytes, an "extension" past 16 characters is the name's, a trailing
    dot or space dropped, and the result fits R12.1.1's 120 characters and 255 bytes."""
    out = renamed(path, name, lambda k: False)
    folder, got = out.rsplit("/", 1)
    assert folder == "a" and len(got) <= 120 and len(got.encode()) <= 255
    assert not got.endswith((" ", ".")) and f" ({suffix_name(name)})" in got
    if last is not None:
        assert got == last


@settings(deadline=None)
@given(
    st.lists(st.text(st.characters(exclude_categories=("Cs",), exclude_characters="/\x00"),
                     min_size=1, max_size=140), min_size=1, max_size=3),
    st.text(st.characters(exclude_categories=("Cs",)), max_size=255),
    st.integers(0, 3),
)  # fmt: skip
def test_any_path_and_name_rename_into_the_same_folder_within_the_lengths(parts, name, taken):
    """Finding 3: any path, any display name, any names taken: the rename returns, in the same
    folder, under 120 characters and 255 bytes, never a name taken, and the same every time."""
    path, held = "/".join(parts), set()
    for _ in range(taken):
        held.add(merge.name_key(renamed(path, name, held.__contains__)))
    out = renamed(path, name, held.__contains__)
    folder, last = posixpath.split(out)
    assert folder == posixpath.split(merge.nfc(path))[0]
    assert len(last) <= 120 and len(last.encode()) <= 255
    assert merge.name_key(out) not in held and out == renamed(path, name, held.__contains__)


X4 = song_file("x", title="X")
XD = merge.File(digest("x other whole"), 1, X4.hash, {"title": "X dup"})  # the same audio


def test_a_change_after_its_authors_losing_move_finds_the_song_by_where_it_moved_it():
    """Finding 4: Desktop renamed X (a move that lost to Laptop's later one made apart), moved the
    other file of X's audio, then trashed X by the name it gave it: X is found by that name (a
    losing move's `to` is a name of its song), never the other file of its audio. The trash,
    apart from Laptop's move, loses to it: X stays, listed; the other file is untouched."""
    base = Library({"a/X.flac": X4, "z/compilation/X.flac": XD})
    a1 = entry(A, 1, 0, "settings", {"setting": "s", "value": 1})
    a2 = entry(A, 2, 10, "move", {"from": "a/X.flac", "to": "a/X renamed.flac", "hash": X4.hash})
    a3 = entry(
        A, 3, 20, "move", {"from": "z/compilation/X.flac", "to": "z/c.flac", "hash": X4.hash}
    )
    a4 = entry(A, 4, 30, "trash", {"path": "a/X renamed.flac", "hash": X4.hash})
    b1 = entry(B, 1, 15, "move", {"from": "a/X.flac", "to": "b/X.flac", "hash": X4.hash})
    out = outcomes(base, [a1, a2, a3, a4, b1])
    assert out.library.files == {"b/X.flac": X4, "z/c.flac": XD} and out.trashed == ()
    assert [(c.field, c.song[0]) for c in out.conflicts if c.field == TRASH] == [
        (TRASH, "b/X.flac")
    ]


def test_a_change_made_apart_from_a_move_and_a_new_file_of_that_audio_finds_the_moved_song():
    """Finding 4: X moved away and another file of its audio put at its old path; a tag edit made
    apart, naming X at its old path, lands on X where it went, not on the newcomer there."""
    base = Library({"a/X.flac": X4})
    a1 = entry(A, 1, 0, "move", {"from": "a/X.flac", "to": "b/X.flac", "hash": X4.hash})
    a2 = entry(A, 2, 1, "file", {"path": "a/X.flac", "sha256": XD.sha256, "size": 1,
                                 "hash": XD.hash, "fields": {"title": "X dup"}})  # fmt: skip
    b0 = entry(B, 1, 40, "settings", {"setting": "s", "value": 1})  # so B's edit lands last
    b1 = entry(B, 2, 50, "tags", {"path": "a/X.flac", "hash": X4.hash, "fields": {"title": "B"}})
    out = outcomes(base, [a1, a2, b0, b1])
    files = out.library.files
    assert files["b/X.flac"].fields["title"] == "B" and files["a/X.flac"].fields["title"] == "X dup"


def test_a_change_found_only_by_audio_several_files_hold_is_passed_by_not_guessed():
    """Finding 4: a song named by a path no file was ever known by, and an audio hash two files
    hold: which one is meant can't be told, so the change is passed by (couldn't apply), the
    same on every copy and whatever order the base's paths sort in."""
    nfd = "é/X.flac"
    trash = entry(A, 1, 0, "trash", {"path": "gone/elsewhere.flac", "hash": X4.hash})
    for base in (Library({"f/X.flac": X4, "é/X.flac": XD}), Library({"f/X.flac": X4, nfd: XD})):
        out = outcomes(base, [trash])
        assert set(out.library.files) == {"f/X.flac", "é/X.flac"} and out.trashed == ()
        assert [p.why for p in out.passed] == ["names audio several files hold: which is unknown"]
    one = outcomes(Library({"f/X.flac": X4}), [trash])  # one file of that audio: found
    assert one.library.files == {} and [t.sha256 for t in one.trashed] == [X4.sha256]


def test_a_name_two_files_held_is_the_one_its_author_saw_there():
    """Finding 4: X moved to b/2 on Desktop and another file of X's audio added there apart on
    Laptop: two files at one path, Laptop's renamed. A third copy that saw both edits X by its
    name, b/2: its view had X there, so X takes the edit, though Laptop's file was named b/2 by
    a later entry. A junk change and a newer format's entry in its past change nothing."""
    base = Library({"a/1.flac": X4})
    a1 = entry(A, 1, 10, "move", {"from": "a/1.flac", "to": "b/2.flac", "hash": X4.hash})
    newer = logs.read(logs.canonical(
        {"format": 2, "log": B, "n": 1, "prev": logs.NONE, "kind": "tags", "changes": []}
    ))  # fmt: skip
    b2 = logs.make(B, 2, newer.fingerprint, PB, T + 20, {B: 1}, "file", "", [
        "junk", {"path": "b/2.flac", "sha256": XD.sha256, "size": 1, "hash": XD.hash}
    ], name="Laptop")  # fmt: skip
    c1 = entry(C, 1, 30, "tags", {"path": "b/2.flac", "hash": X4.hash, "fields": {"title": "C"}},
               seen={A: 1, B: 2})  # fmt: skip
    out = land(base, [a1, newer, b2, c1])
    assert out.library.files["b/2.flac"].fields["title"] == "C"
    assert out.library.files["b/2 (Laptop).flac"].sha256 == XD.sha256


def test_a_name_no_file_holds_in_its_authors_view_is_the_latest_known_by_it():
    """Finding 4: two files were known by one name and both moved away before the author named
    it: its own view holds none there, so the latest known by that name is taken."""
    base = Library({"q.flac": X4})
    a1 = entry(A, 1, 0, "move", {"from": "q.flac", "to": "r.flac", "hash": X4.hash})
    b1 = entry(B, 1, 5, "file", {"path": "q.flac", "sha256": XD.sha256, "size": 1,
                                 "hash": XD.hash}, seen={A: 1})  # fmt: skip
    b2 = entry(B, 2, 6, "move", {"from": "q.flac", "to": "s.flac", "hash": XD.hash})
    c1 = entry(C, 1, 9, "tags", {"path": "q.flac", "hash": X4.hash, "fields": {"title": "C"}},
               seen={A: 1, B: 2})  # fmt: skip
    out = outcomes(base, [a1, b1, b2, c1])
    assert out.library.files["s.flac"].fields["title"] == "C"


def test_a_file_moved_off_its_renamed_name_stays_where_it_went_when_the_plain_one_goes():
    """Finding 5: Laptop's file at a/S.flac, renamed "(Laptop)" beside the one there, moved away
    by Studio-PC, which then trashed the plain one: the moved file stays where it went, and the
    two are no longer files at one path."""
    x, y = song_file("x"), song_file("y")
    base = Library({"a/S.flac": x})
    b1 = entry(
        B, 1, 10, "file", {"path": "a/S.flac", "sha256": y.sha256, "size": 1, "hash": y.hash}
    )
    c1 = entry(C, 1, 20, "move", {"from": "a/S (Laptop).flac", "to": "elsewhere/Mine.flac",
                                  "hash": y.hash}, seen={B: 1})  # fmt: skip
    c2 = entry(C, 2, 30, "trash", {"path": "a/S.flac", "hash": x.hash}, seen={B: 1})
    out = outcomes(base, [b1, c1])
    assert set(out.library.files) == {"a/S.flac", "elsewhere/Mine.flac"}
    assert [c.field for c in out.conflicts] == []
    out = outcomes(base, [b1, c1, c2])
    assert set(out.library.files) == {"elsewhere/Mine.flac"}
    assert [(t.path, t.sha256) for t in out.trashed] == [("a/S.flac", x.sha256)]


@pytest.mark.parametrize(
    "to",
    [
        "../../outside.flac", "/etc/cron.d/x", "a/../../up.flac", "C:/Windows/x.flac",
        "c:x.flac", "a\\b.flac", "a//b.flac", "a/./b.flac", "a/x.flac/", "a/\x00b.flac",
        ".musikata/sync/cluster.json", ".MusiKata/x.flac", ".musikata./x.flac",
        ".musikata /x.flac", ".MUSIKATA. ./x.flac", ".musikata. /x",
    ],
)  # fmt: skip
def test_a_change_naming_a_path_not_under_the_root_or_in_musikatas_own_is_passed_by(to):
    """Finding 6: a path an entry names outside the root, or under its `.musikata`, is never
    landed (a move, a new file, a value's key): passed by as couldn't apply."""
    y = song_file("y")
    changes = [
        entry(A, 1, 0, "move", {"from": ONE, "to": to, "hash": F1.hash}),
        entry(B, 1, 0, "file", {"path": to, "sha256": y.sha256, "size": 1, "hash": y.hash}),
        entry(C, 1, 0, "exclude", {"path": to}),
    ]
    out = outcomes(BASE, changes)
    assert out.library == BASE
    assert [p.why for p in out.passed] == ["isn't a path under the root"] * 3


def test_an_exact_duplicate_trashed_is_reported_trashed_at_its_path():
    """Finding 8: of two copies of one file, the one trashed is in the trash, by its path, though
    a file of its bytes stays."""
    base = Library({"a/X.flac": X4, "b/X copy.flac": X4})
    out = outcomes(base, [entry(A, 1, 0, "trash", {"path": "b/X copy.flac", "hash": X4.hash})])
    assert out.library.files == {"a/X.flac": X4}
    assert out.trashed == (merge.Trashed(**X4.__dict__, path="b/X copy.flac"),)


def test_two_copies_tagged_apart_and_moved_to_one_path_on_two_computers_stay_two():
    """Finding 8: two exact copies of one file, each tagged since, moved to one path by two
    computers apart: two files, each keeping its tags; none lost unlisted."""
    base = Library({"album/S.flac": X4, "best of/S.flac": X4})
    e1 = entry(A, 1, 0, "tags", {"path": "album/S.flac", "hash": X4.hash,
                                 "fields": {"album": "Album", "rating": 5}})  # fmt: skip
    e2 = entry(A, 2, 1, "tags", {"path": "best of/S.flac", "hash": X4.hash,
                                 "fields": {"album": "Best Of", "rating": 2}})  # fmt: skip
    m1 = entry(A, 3, 10, "move", {"from": "album/S.flac", "to": "all/S.flac", "hash": X4.hash})
    m2 = entry(B, 1, 20, "move", {"from": "best of/S.flac", "to": "all/S.flac", "hash": X4.hash},
               seen={A: 2})  # fmt: skip
    out = outcomes(base, [e1, e2, m1, m2])
    files = out.library.files
    assert set(files) == {"all/S.flac", "all/S (Laptop).flac"} and out.trashed == ()
    assert {f.fields["album"] for f in files.values()} == {"Album", "Best Of"}


def test_the_same_file_added_twice_with_other_kept_values_is_one_file_and_each_value_listed():
    """Findings 8 and 11: one file added at one path on two computers is one file (a file entry
    on a file unchanged since); where their values kept beside it differ (a rating), the latest
    lands and both are listed. A file entry on a file changed since is a second file."""
    n = "a/N.flac"
    add_n = {"path": n, "sha256": X4.sha256, "size": 1, "hash": X4.hash}
    fa = entry(A, 1, 10, "file", add_n | {"fields": {"rating": 5, "title": "N"}})
    fb = entry(B, 1, 20, "file", add_n | {"fields": {"rating": 1, "title": "N"}})
    out = outcomes(Library(), [fa, fb])
    assert set(out.library.files) == {n} and out.library.files[n].fields["rating"] == 1
    (c,) = out.conflicts
    assert (c.field, [i.value for i in c.items]) == ("rating", [1, 5])
    base = Library({n: X4})
    edited = entry(A, 1, 0, "tags", {"path": n, "hash": X4.hash, "fields": {"title": "Edited"}})
    again = entry(B, 1, 5, "file", add_n | {"fields": dict(X4.fields)})
    out = outcomes(base, [edited, again])
    assert set(out.library.files) == {n, "a/N (Laptop).flac"}


def test_one_entry_setting_a_field_twice_lands_its_later_change():
    twice = entry(
        A, 1, 0, "tags", song() | {"fields": {"year": 1}}, song() | {"fields": {"year": 2}}
    )
    out = outcomes(BASE, [twice])
    assert out.library.files[ONE].fields["year"] == 2 and out.conflicts == ()


def test_a_file_added_on_one_from_before_the_log_with_another_kept_value_sets_it():
    """Finding 8: a file entry joining a file from before the log, the same bytes, gives its own
    kept values (a rating), as a change of them would."""
    base = Library({"a/N.flac": X4})
    add_n = {"path": "a/N.flac", "sha256": X4.sha256, "size": 1, "hash": X4.hash}
    out = outcomes(base, [entry(A, 1, 0, "file", add_n | {"fields": {"title": "X", "rating": 4}})])
    assert set(out.library.files) == {"a/N.flac"}
    assert out.library.files["a/N.flac"].fields == {"title": "X", "rating": 4}


def test_a_move_that_loses_still_moves_the_song_to_the_winner_where_it_left_it():
    """Laptop moved X to b (late clock), Desktop apart to d, and Studio-PC, after its own b, on
    to e with a slow clock: the latest move apart is Desktop's d. The song is at d, wherever the
    move that landed last had left it."""
    base = Library({"a/X.flac": X4})
    c1 = entry(C, 1, 50, "move", {"from": "a/X.flac", "to": "b/X.flac", "hash": X4.hash})
    a1 = entry(A, 1, 10, "move", {"from": "a/X.flac", "to": "d/X.flac", "hash": X4.hash})
    c2 = entry(C, 2, 5, "move", {"from": "b/X.flac", "to": "e/X.flac", "hash": X4.hash})
    out = outcomes(base, [c1, a1, c2])
    assert set(out.library.files) == {"d/X.flac"}
    (c,) = out.conflicts
    assert (c.field, [i.value for i in c.items]) == (PLACE, ["d/X.flac", "e/X.flac"])


def test_one_entrys_moves_land_as_a_set_a_swap_and_a_chain():
    """Finding 12: Organize swapping two names, or numbering a run of songs up by one, in one save:
    the moves land together, no file colliding with one about to leave."""
    x, y, w = song_file("x"), song_file("y"), song_file("w")
    base = Library({"a/01.flac": x, "a/02.flac": y})
    swap = entry(A, 1, 0, "move", {"from": "a/01.flac", "to": "a/02.flac", "hash": x.hash},
                 {"from": "a/02.flac", "to": "a/01.flac", "hash": y.hash})  # fmt: skip
    out = outcomes(base, [swap])
    assert out.library.files == {"a/01.flac": y, "a/02.flac": x} and out.conflicts == ()
    base = Library({"a/01.flac": x, "a/02.flac": y, "a/03.flac": w})
    chain = entry(A, 1, 0, "move", *(
        {"from": f"a/0{i}.flac", "to": f"a/0{i + 1}.flac", "hash": f.hash}
        for i, f in ((1, x), (2, y), (3, w))
    ))  # fmt: skip
    out = outcomes(base, [chain])
    assert out.library.files == {"a/02.flac": x, "a/03.flac": y, "a/04.flac": w}


RIP = song_file("x rip")
RIP_NEW = {"sha256": RIP.sha256, "size": 1, "hash": RIP.hash}


def test_a_replacement_split_off_a_song_trashed_since_keeps_only_the_new_file():
    """Finding 2, the split: an outside change and then a trash made after seeing it, and apart
    from both a replacement: the old file, changed and trashed by one who saw it so, goes to the
    trash; the new rip, which no trash saw, stays at the path."""
    rip = RIP
    base = Library({"a/X.flac": X4})
    gain = {"path": "a/X.flac", "hash": X4.hash, "sha256": digest("g"), "nonsound": digest("n")}
    a1 = entry(A, 1, 5, "outside", gain)
    b1 = entry(B, 1, 10, "trash", {"path": "a/X.flac", "hash": X4.hash}, seen={A: 1})
    c1 = entry(C, 1, 0, "settings", {"setting": "s", "value": 1})
    c2 = entry(C, 2, 1, "settings", {"setting": "s", "value": 2})
    c3 = entry(C, 3, 20, "replace", {"path": "a/X.flac", "hash": X4.hash, "new": RIP_NEW})
    out = outcomes(base, [a1, b1, c1, c2, c3])
    assert {p: f.sha256 for p, f in out.library.files.items()} == {"a/X.flac": rip.sha256}
    assert [(t.path, t.sha256) for t in out.trashed] == [("a/X.flac", digest("g"))]


def test_a_change_made_apart_from_the_replacement_that_split_a_song_lands_on_both_files():
    """The owner's decision A (A8.11): once a replacement and an outside change made apart left
    two files, an edit naming the old audio made without seeing the replacement lands on the old
    file and on the new rip alike (it reached only the old file)."""
    rip = RIP
    base = Library({"a/X.flac": X4})
    a1 = entry(A, 1, 10, "replace", {"path": "a/X.flac", "hash": X4.hash, "new": RIP_NEW})
    b1 = entry(B, 1, 0, "settings", {"setting": "s", "value": 1})
    b2 = entry(B, 2, 5, "outside", {"path": "a/X.flac", "hash": X4.hash, "sha256": digest("g"),
                                    "nonsound": digest("n")})  # fmt: skip
    b3 = entry(B, 3, 6, "tags", {"path": "a/X.flac", "hash": X4.hash, "fields": {"title": "B"}})
    out = outcomes(base, [a1, b1, b2, b3])
    by_audio = {f.hash: f for f in out.library.files.values()}
    assert by_audio[X4.hash].fields["title"] == "B" and by_audio[rip.hash].fields["title"] == "B"
    seen = entry(B, 4, 30, "tags", {"path": "a/X.flac", "hash": X4.hash, "fields": {"year": 1}},
                 seen={A: 1})  # after seeing the split: on the file it names only  # fmt: skip
    out = outcomes(base, [a1, b1, b2, b3, seen])
    by_audio = {f.hash: f for f in out.library.files.values()}
    assert by_audio[X4.hash].fields["year"] == 1 and "year" not in by_audio[rip.hash].fields


def test_a_renamed_song_split_in_two_puts_the_second_file_beside_the_plain_name():
    """Finding 2, the split: a song renamed beside another at its path, then split by changes made
    apart, adds its second file at the plain name (renamed " (Desktop 2)"), never a rename of a
    rename."""
    w = song_file("w")
    base = Library({"p.flac": w, "q.flac": X4})
    a1 = entry(A, 1, 0, "move", {"from": "q.flac", "to": "p.flac", "hash": X4.hash})
    a2 = entry(A, 2, 10, "replace", {"path": "p (Desktop).flac", "hash": X4.hash, "new": RIP_NEW})
    b1 = entry(B, 1, 5, "outside", {"path": "q.flac", "hash": X4.hash, "sha256": digest("g"),
                                    "nonsound": digest("n")})  # fmt: skip
    out = outcomes(base, [a1, a2, b1])
    assert set(out.library.files) == {"p.flac", "p (Desktop).flac", "p (Desktop 2).flac"}


def test_two_outside_changes_made_apart_send_the_losers_file_to_the_trash_and_list_both():
    """Finding 11: ReplayGain on one copy, another program's frames on another, apart: the latest
    lands, and the other's file, overwritten on its copy, goes to the trash there (as a replaced
    file does), both listed."""
    oa = entry(A, 1, 10, "outside", song() | {"sha256": digest("A gain"), "nonsound": digest("a")})
    ob = entry(B, 1, 5, "outside", song() | {"sha256": digest("B frames"), "nonsound": digest("b")})
    out = outcomes(BASE, [oa, ob])
    assert out.library.files[ONE].sha256 == digest("A gain")
    assert [(t.path, t.sha256, t.hash) for t in out.trashed] == [(ONE, digest("B frames"), F1.hash)]
    assert [c.field for c in out.conflicts] == [merge.OUTSIDE]


def test_a_trashed_songs_listings_say_it_was_trashed():
    """Finding 11: a year set two ways, then the song trashed by a copy that saw both, and another
    file put at its path: the year's listing says its song was trashed, not the file there now."""
    y = song_file("y")
    c1 = tags(A, 1, 0, year=1)
    c2 = tags(B, 1, 1, year=2)
    c3 = entry(C, 1, 5, "trash", song(), seen={A: 1, B: 1})
    c4 = entry(C, 2, 6, "file", {"path": ONE, "sha256": y.sha256, "size": 1, "hash": y.hash})
    out = outcomes(BASE, [c1, c2, c3, c4])
    (c,) = out.conflicts
    assert c.field == "year" and c.trashed and c.song == (ONE, F1.hash)
    assert out.library.files[ONE].sha256 == y.sha256


def test_a_value_kept_under_a_path_in_another_unicode_form_is_one_value():
    """Finding 12: the base's exclusion of a folder named in NFD (as macOS scans it) and an entry
    including it named in NFC are one value."""
    nfd = "e\u0301/Live"
    base = Library({}, {("excluded", nfd): True})
    out = outcomes(base, [entry(A, 1, 0, "include", {"path": "\u00e9/Live"})])
    assert out.library.values == {("excluded", "\u00e9/Live"): False}


def test_ready_never_moves_what_was_applied_back():
    """Finding 12: an entry held at or below what a copy applied, its log's floor above it,
    leaves what was applied as it was."""
    es = [entry(A, n, 0, "tags") for n in range(1, 12)]
    assert merge.ready({A: 10}, [es[2]], {A: 5}) == {A: 10}
    assert merge.ready({A: 10}, [es[5]], {A: 5}) == {A: 10}
    assert merge.ready({A: 2}, [es[5], es[6]], {A: 5}) == {A: 7}


def test_a_line_keeps_its_extinf_by_path_and_hash_before_either_alone():
    """Finding 12: a song moved P to Q and another now at P: the moved song's line keeps its
    #EXTINF (path and hash first, then hash, then path), not the song now at its old path."""
    lines = [("P", "hx", "#EXTINF:215,Lumen Drift - Tidewater")]
    assert write_list(lines, [("Q", "hx"), ("P", "hy")]) == [
        ("Q", "hx", "#EXTINF:215,Lumen Drift - Tidewater"),
        ("P", "hy", None),
    ]
    two = [("P", "hx", "x1"), ("P", "hy", "y1")]
    assert write_list(two, [("P", "hy"), ("P", "hx")]) == [("P", "hy", "y1"), ("P", "hx", "x1")]


# ---------- the work landing does (finding 7): counted, not timed


class _Counted(dict):
    """A song table that counts walks over every song."""

    walks = 0

    def values(self):
        _Counted.walks += 1
        return super().values()


def test_trashing_many_songs_never_walks_every_song_per_trash(monkeypatch):
    """Finding 7: a save trashing 500 of 2,000 songs: the plain name's return looks up the files
    renamed from a path, never walking every song per trash (a walk per trash was 23 s for 5,000
    over 50,000)."""
    init = merge._Landing.__init__

    def counted(self, *a, **k):
        init(self, *a, **k)
        self.songs = _Counted(self.songs)

    monkeypatch.setattr(merge._Landing, "__init__", counted)
    base = Library({f"a/{i:04}.flac": song_file(str(i)) for i in range(2000)})
    paths = sorted(base.files)[:500]
    _Counted.walks = 0
    out = land(base, [entry(A, 1, 0, "trash", *({"path": p, "hash": base.files[p].hash}
                                                  for p in paths))])  # fmt: skip
    assert len(out.trashed) == 500 and _Counted.walks < 10


def test_many_edits_of_one_song_and_trashes_made_apart_cost_in_proportion(monkeypatch):
    """Finding 7: 3,000 edits of one song and 3 trashes made apart: the trash rule and the names
    the song is known by ask before-and-after a few times per entry, never once per pair."""
    calls = 0
    before = merge.Causal.before

    def counted(self, a, b):
        nonlocal calls
        calls += 1
        return before(self, a, b)

    monkeypatch.setattr(merge.Causal, "before", counted)
    k = 3000
    es = [tags(A, n, n, year=n) for n in range(1, k + 1)]
    es += [entry(B, n, n, "trash", song()) for n in range(1, 4)]
    out = land(Library({ONE: F1}), es)
    assert out.library.files[ONE].fields["year"] == k and calls < 20 * k


def test_ready_over_two_logs_taking_turns_reads_each_entry_a_few_times():
    """Finding 7: 4,000 entries of two logs, each having seen the other's last: each entry looked
    at a few times, not once per pass over every entry held (16,000 were 13.8 s)."""

    class Held:
        reads = 0

        def __init__(self, log, n, seen):
            self.log, self._n, self.seen = log, n, seen

        @property
        def n(self):
            Held.reads += 1
            return self._n

    es = [Held((A, B)[n % 2], (n + 1) // 2, {(B, A)[n % 2]: n // 2} if n > 1 else {})
          for n in range(1, 4001)]  # fmt: skip
    assert merge.ready({}, es) == {A: 2000, B: 2000} and Held.reads < 10 * 4000


def test_write_list_looks_each_line_up(monkeypatch):
    """Finding 7: a list of 2,000 lines written over 2,000 others, reversed: each path made NFC a
    few times, never once per pair of lines (10,000 against 10,000 others was 11 s)."""
    calls = 0
    nfc = merge.nfc

    def counted(path):
        nonlocal calls
        calls += 1
        return nfc(path)

    monkeypatch.setattr(merge, "nfc", counted)
    lines = [(f"p{i}.flac", digest(str(i)), f"#EXTINF {i}") for i in range(2000)]
    out = write_list(lines, [(p, h) for p, h, _ in reversed(lines)])
    assert out == list(reversed(lines)) and calls < 10 * 2000


def test_a_change_naming_audio_a_split_off_file_replaced_since_finds_that_file():
    """Finding 2, the split: Studio-PC put in a rip; Laptop, apart, changed the old file's
    frames (splitting it off) and then put in its own rip over that; Desktop, having seen only
    Laptop's frames, changed them again. Desktop's change lands on the old audio Laptop's rip
    took off, kept beside it: nothing is passed by and no rip is lost."""
    r1, r2 = song_file("rip one"), song_file("rip two")
    base = Library({"a/X.flac": X4})
    c1 = entry(C, 1, 45, "replace", {"path": "a/X.flac", "hash": X4.hash, "new": {
        "sha256": r1.sha256, "size": 1, "hash": r1.hash}})  # fmt: skip
    b1 = entry(B, 1, 0, "settings", {"setting": "s", "value": 1})
    gain = {"path": "a/X.flac", "hash": X4.hash, "nonsound": digest("n")}
    b2 = entry(B, 2, 45, "outside", gain | {"sha256": digest("B gain")})
    b3 = entry(B, 3, 95, "replace", {"path": "a/X.flac", "hash": X4.hash, "new": {
        "sha256": r2.sha256, "size": 1, "hash": r2.hash}})  # fmt: skip
    a1 = entry(A, 1, 100, "outside", gain | {"sha256": digest("A gain")}, seen={B: 2})
    out = outcomes(base, [c1, b1, b2, b3, a1])
    assert out.passed == ()
    shas = {f.sha256 for f in out.library.files.values()}
    assert {r1.sha256, r2.sha256, digest("A gain")} <= shas


def test_a_name_only_its_authors_view_held_is_found_there_not_passed_by():
    """Finding 4: Desktop moved one file of X's audio onto another, renamed " (Desktop)" beside
    it; Laptop, having seen that, rated it by that name. Apart, Studio-PC had trashed the other,
    so where every copy lands it the name was never made, and two files hold the audio: Laptop's
    own view says which (the hash alone would not), and the rating lands there."""
    base = Library({"a/1.flac": X4, "a/2.flac": XD})
    c1 = entry(C, 1, 0, "trash", {"path": "a/1.flac", "hash": X4.hash})
    a1 = entry(A, 1, 10, "move", {"from": "a/2.flac", "to": "a/1.flac", "hash": XD.hash})
    b1 = entry(B, 1, 20, "rating", {"path": "a/1 (Desktop).flac", "hash": XD.hash, "stars": 4},
               seen={A: 1})  # fmt: skip
    out = outcomes(base, [c1, a1, b1])
    assert out.passed == () and out.library.files["a/1.flac"].fields["rating"] == 4


def test_a_name_only_a_change_made_apart_gave_finds_that_song_all_the_same():
    """Desktop tags a song by a name nothing it had seen gave (path and audio), which Laptop's
    move made apart gave: the one song so known, as no view of Desktop's holds it."""
    b1 = entry(B, 1, 10, "move", {"from": ONE, "to": "x/1.flac", "hash": F1.hash})
    a1 = entry(A, 1, 20, "tags", {"path": "x/1.flac", "hash": F1.hash, "fields": {"year": 7}})
    out = outcomes(BASE, [b1, a1])
    assert out.passed == () and out.library.files["x/1.flac"].fields["year"] == 7


# ---------- the authors' views: built once each, over what their entries can touch


def _count_views(monkeypatch):
    """Counts the views worked out (`_view_of`) and the base files each landing starts from."""
    seen = {"views": 0, "files": []}
    view_of = merge._Landing._view_of
    init = merge._Landing.__init__

    def counted_view(self, ref):
        seen["views"] += 1
        return view_of(self, ref)

    def counted_init(self, base, *a, **k):
        seen["files"].append(len(base.files))
        init(self, base, *a, **k)

    monkeypatch.setattr(merge._Landing, "_view_of", counted_view)
    monkeypatch.setattr(merge._Landing, "__init__", counted_init)
    return seen


def test_each_authors_view_is_worked_out_once_however_deep(monkeypatch):
    """Two files of one audio: one moved away from a path and the other moved to it, then 24
    edits of the song at that path, each needing its author's view, and each view the views of
    the edits before it: one view per entry, shared by the landing and every view in it (one
    each per landing was 2^k: 16 edits 65,535 views)."""
    seen = _count_views(monkeypatch)
    x1 = merge.File(digest("X album copy"), 40, X4.hash, {"title": "album copy"}, None, 2)
    x2 = merge.File(digest("X compilation copy"), 41, X4.hash, {"title": "compilation"}, None, 3)
    base = Library({"a/1.flac": x1, "b/2.flac": x2})
    es = [
        entry(A, 1, 10, "move", {"from": "a/1.flac", "to": "c/1.flac", "hash": X4.hash}),
        entry(A, 2, 20, "move", {"from": "b/2.flac", "to": "a/1.flac", "hash": X4.hash}),
    ]
    k = 24
    es += [
        entry(A, 3 + i, 30 + i, "tags", {"path": "a/1.flac", "hash": X4.hash, "fields": {
            "title": f"edit {i}"}}) for i in range(k)
    ]  # fmt: skip
    out = land(base, es)
    assert out.library.files["a/1.flac"].fields["title"] == f"edit {k - 1}"
    assert out.library.files["c/1.flac"].fields["title"] == "album copy"
    assert seen["views"] <= k + 2


def test_a_view_lands_only_the_files_and_entries_joined_to_what_its_entry_names(monkeypatch):
    """2,000 songs in folders of 100, and 30 pairs of one audio (an album's copy and a
    compilation's, each compilation in a folder of its own), each pair swapped by one computer
    and then edited: every edit needs its author's view, and each view starts from the files of
    its own pair's two folders, never the whole library (each view of all 2,000 was 175 s for 10
    pairs at 50,000 songs)."""
    seen = _count_views(monkeypatch)
    files = {f"a{i // 100:02}/{i:04}.flac": song_file(f"s {i}", title=str(i)) for i in range(2000)}
    k = 30
    pairs = []
    for j in range(k):
        album = f"a{j * 50 // 100:02}/{j * 50:04}.flac"
        comp = f"comp{j}/{j * 50:04}.flac"
        files[comp] = merge.File(digest(f"comp {j}"), 1, files[album].hash, {"title": "comp"})
        pairs.append((album, comp, files[album].hash))
    base = Library(files)
    es, n = [], 0
    for album, comp, h in pairs:
        n += 1
        es.append(entry(A, n, n, "move", {"from": album, "to": comp, "hash": h},
                        {"from": comp, "to": album, "hash": h}))  # fmt: skip
    for album, _, h in pairs:
        n += 1
        es.append(entry(A, n, n, "tags", {"path": album, "hash": h, "fields": {"title": "e"}}))
    out = land(base, es)
    assert all(out.library.files[album].fields["title"] == "e" for album, _, _ in pairs)
    assert all(
        out.library.files[comp].fields["title"] == str(int(album[-9:-5]))
        for album, comp, _ in pairs
    )  # the album's copy, swapped there
    assert 0 < seen["views"] <= 2 * k
    whole, *views = seen["files"]
    assert whole == len(files) and max(views) <= 2 * 100 + 1


# ---------- rule B: a file named by the entry that put its bytes there


@pytest.mark.parametrize("last", ["tags", "trash"])
def test_a_change_on_audio_several_files_hold_lands_on_the_file_its_author_meant(last):
    """Studio-PC trashes p/Y, then moves an album's copy and a compilation's copy of one audio
    there (the second renamed "(Studio-PC)"), then changes the compilation copy by that name;
    Laptop, apart, edits Y, which keeps it at p/Y: every rename shifts by one, and the name its
    author gave now names the album copy on every copy. Rule B finds the file in its author's view
    and then by the entry that put its bytes there: the compilation copy takes the change."""
    y = merge.File(digest("Y whole"), 30, digest("audio Y"), {"title": "Y"}, None, 1)
    x1 = merge.File(digest("X album copy"), 40, digest("audio X"), {"title": "album"}, None, 2)
    x2 = merge.File(digest("X comp copy"), 41, digest("audio X"), {"title": "comp"}, None, 3)
    base = Library({"p/Y.flac": y, "a/1.flac": x1, "a/2.flac": x2})
    h = x1.hash
    c1 = entry(C, 1, 10, "trash", {"path": "p/Y.flac", "hash": y.hash})
    c2 = entry(C, 2, 20, "move", {"from": "a/1.flac", "to": "p/Y.flac", "hash": h})
    c3 = entry(C, 3, 30, "move", {"from": "a/2.flac", "to": "p/Y.flac", "hash": h})
    mine = land(base, [c1, c2, c3])
    assert mine.library.files["p/Y (Studio-PC).flac"].origin == x2.sha256
    named = {"path": "p/Y (Studio-PC).flac", "hash": h}
    fields = {"fields": {"title": "edited"}} if last == "tags" else {}
    c4 = entry(C, 4, 40, last, named | fields)
    b1 = entry(B, 1, 15, "tags", {"path": "p/Y.flac", "hash": y.hash, "fields": {"title": "kept"}})
    out = outcomes(base, [c1, c2, c3, c4, b1])
    album = [f for f in out.library.files.values() if f.origin == x1.sha256]
    assert album and album[0].fields["title"] == "album"
    if last == "tags":
        (comp,) = [f for f in out.library.files.values() if f.origin == x2.sha256]
        assert comp.fields["title"] == "edited"
    else:
        assert [t.origin for t in out.trashed] == [x2.sha256]


def test_a_change_made_apart_from_a_replacement_of_shared_audio_finds_the_replaced_song():
    """Two files of one audio; Laptop replaces the first's audio, Desktop apart edits it by the
    audio it knew: rule B finds the file Desktop meant by the entry that put its bytes there,
    replaced since (the new rip at its path), never the other file of that audio."""
    x1 = merge.File(digest("X 1"), 40, digest("audio X"), {"title": "one"}, None, 2)
    x2 = merge.File(digest("X 2"), 41, digest("audio X"), {"title": "two"}, None, 3)
    base = Library({"a/1.flac": x1, "b/2.flac": x2})
    rip = {"sha256": digest("rip"), "size": 5, "hash": digest("audio rip")}
    b1 = entry(B, 1, 10, "replace", {"path": "a/1.flac", "hash": x1.hash, "new": rip})
    a1 = entry(A, 1, 20, "tags", {"path": "a/1.flac", "hash": x1.hash, "fields": {"year": 9}})
    out = outcomes(base, [b1, a1])
    assert out.library.files["b/2.flac"].fields == {"title": "two"}
    assert out.library.files["a/1.flac"].fields["year"] == 9


# ---------- a song a replacement split in two (the owner's decision A)


def _split_world():
    x = merge.File(digest("X whole"), 40, digest("audio X"), {"title": "X", "year": 1999}, None, 1)
    named = {"path": "a/X.flac", "hash": x.hash}
    rip = {"sha256": digest("rip whole"), "size": 50, "hash": digest("rip audio")}
    return Library({"a/X.flac": x}), x, named, rip


def test_a_trash_made_apart_from_the_replacement_that_split_a_song_is_listed():
    """Laptop changes the song outside MusiKata's fields (ReplayGain) and sets its year; Desktop,
    having seen both, trashes it; Studio-PC replaced its audio apart from all three. The old file
    goes to the trash (its trash came after its own changes), the new rip stays, holding Laptop's
    year, and the trash that lost to the replacement is listed (it was listed nowhere, and the
    year never reached the rip)."""
    base, x, named, rip = _split_world()
    b1 = entry(B, 1, 10, "outside", named | {"sha256": digest("X gain"), "nonsound": digest("g")})
    b2 = entry(B, 2, 20, "tags", named | {"fields": {"year": 2001}})
    a1 = entry(A, 1, 30, "trash", named, seen={B: 2})
    c1 = entry(C, 1, 40, "replace", named | {"new": rip})
    out = outcomes(base, [b1, b2, a1, c1])
    (kept,) = out.library.files.values()
    assert kept.hash == rip["hash"] and kept.fields["year"] == 2001
    assert [t.hash for t in out.trashed] == [x.hash]
    (listing,) = conflicts(out, TRASH)
    assert {(i.ref, i.kind) for i in listing.items} == {((C, 1), "replace"), ((A, 1), "trash")}


def test_a_trash_of_one_rip_made_apart_from_another_replacement_lands_on_both_and_is_listed():
    """Desktop replaces the audio and then trashes its rip; Studio-PC replaced it apart: Desktop's
    rip goes, Studio-PC's stays, and the trash that lost to Studio-PC's replacement is listed."""
    base, x, named, rip = _split_world()
    rip2 = {"sha256": digest("rip 2 whole"), "size": 51, "hash": digest("rip 2 audio")}
    a1 = entry(A, 1, 10, "replace", named | {"new": rip})
    a2 = entry(A, 2, 20, "trash", {"path": "a/X.flac", "hash": rip["hash"]})
    c1 = entry(C, 1, 15, "replace", named | {"new": rip2})
    out = outcomes(base, [a1, a2, c1])
    assert [f.hash for f in out.library.files.values()] == [rip2["hash"]]
    assert sorted(t.hash for t in out.trashed) == sorted([x.hash, rip["hash"]])
    assert [(i.ref, i.kind) for c in conflicts(out, TRASH) for i in c.items] == [
        ((C, 1), "replace"), ((A, 2), "trash")]  # fmt: skip


def test_a_file_found_one_with_another_goes_to_the_trash_never_out_of_the_folder():
    """Laptop adds the same bytes twice where another file is ("(Laptop)", "(Laptop 2)"); Desktop
    trashes that file apart: the first takes the plain name back and the second is the same file
    there, one with it. The second, a file on Laptop's disk, is reported in the trash (it left
    the folder in neither)."""
    p = "a/Tidewater.flac"
    base = Library({p: song_file("tidewater", year=1)})
    rip = song_file("another song")
    new = {"path": p, "sha256": rip.sha256, "size": rip.size, "hash": rip.hash, "fields": {}}
    f1, f2 = entry(B, 1, 10, "file", new), entry(B, 2, 20, "file", new)
    tr = entry(A, 1, 15, "trash", {"path": p, "hash": base.files[p].hash})
    laptop = land(base, [f1, f2])
    assert len(laptop.library.files) == 3
    out = outcomes(base, [f1, f2, tr])
    assert list(out.library.files) == [p]
    assert len(out.library.files) + len(out.trashed) == len(laptop.library.files)
    assert {t.sha256 for t in out.trashed} == {base.files[p].sha256, rip.sha256}


def test_a_trash_reaches_every_file_of_a_song_split_by_a_replacement_it_never_saw():
    """Laptop replaces the audio and trashes its rip; Studio-PC changed the old file outside
    MusiKata's fields apart (the old file kept beside the rip), and Desktop replaced that old
    file apart from all of it: Laptop's trash never saw Desktop's replacement, so it lands on
    Desktop's rip too, which the replacement keeps, and is listed (it was listed nowhere)."""
    base, x, named, rip = _split_world()
    rip2 = {"sha256": digest("rip 2 whole"), "size": 51, "hash": digest("rip 2 audio")}
    b1 = entry(B, 1, 10, "replace", named | {"new": rip})
    b2 = entry(B, 2, 60, "trash", {"path": "a/X.flac", "hash": rip["hash"]})
    c1 = entry(C, 1, 55, "outside", named | {"sha256": digest("X gain"), "nonsound": digest("g")})
    a1 = entry(A, 1, 60, "replace", named | {"new": rip2})
    out = outcomes(base, [b1, b2, c1, a1])
    assert rip2["hash"] in {f.hash for f in out.library.files.values()}
    assert rip["hash"] in {t.hash for t in out.trashed}
    assert any((A, 1) in {i.ref for i in c.items} and (B, 2) in {i.ref for i in c.items}
               for c in conflicts(out, TRASH))  # fmt: skip


def test_a_renamed_file_back_from_the_trash_beside_its_taken_name_is_renamed_from_the_plain():
    """Laptop moves a file onto p/Y ("(Laptop)"), trashes it, and moves another there, which
    takes "(Laptop)"; Desktop's edit apart brings the first back: beside the plain name, " (Laptop
    2)", never "(Laptop) (Laptop)"."""
    y = merge.File(digest("Y"), 40, digest("audio Y"), {"title": "Y"}, None, 1)
    x1 = merge.File(digest("X1"), 40, digest("audio X1"), {"title": "X1"}, None, 2)
    x2 = merge.File(digest("X2"), 40, digest("audio X2"), {"title": "X2"}, None, 3)
    base = Library({"p/Y.flac": y, "a/1.flac": x1, "a/2.flac": x2})
    es = [
        entry(B, 1, 10, "move", {"from": "a/1.flac", "to": "p/Y.flac", "hash": x1.hash}),
        entry(B, 2, 20, "trash", {"path": "p/Y (Laptop).flac", "hash": x1.hash}),
        entry(B, 3, 30, "move", {"from": "a/2.flac", "to": "p/Y.flac", "hash": x2.hash}),
        entry(A, 1, 1, "settings", {"setting": "s", "value": 1}),
        entry(A, 2, 2, "settings", {"setting": "s", "value": 2}),
        entry(A, 3, 35, "tags", {"path": "a/1.flac", "hash": x1.hash, "fields": {"title": "e"}}),
    ]
    out = land(base, es)
    assert set(out.library.files) == {"p/Y.flac", "p/Y (Laptop).flac", "p/Y (Laptop 2).flac"}
    assert out.library.files["p/Y (Laptop 2).flac"].fields["title"] == "e"


def test_one_file_added_on_two_computers_and_trashed_on_one_is_listed():
    """Desktop adds N; Laptop, apart, adds the same file at the same path and trashes it: one
    file, in the trash (an add isn't a change that keeps a song, A8.11), and the trash listed
    against Desktop's add made apart from it (it went everywhere unlisted)."""
    n = song_file("N", title="N")
    add = {"path": "new/N.flac", "sha256": n.sha256, "size": n.size, "hash": n.hash,
           "fields": {"title": "N"}}  # fmt: skip
    es = [entry(A, 1, 10, "file", add), entry(B, 1, 20, "file", add),
          entry(B, 2, 30, "trash", {"path": "new/N.flac", "hash": n.hash})]  # fmt: skip
    out = outcomes(Library(), es)
    assert out.library.files == {} and {t.sha256 for t in out.trashed} == {n.sha256}
    (listing,) = conflicts(out, TRASH)
    assert listing.trashed and [(i.ref, i.kind) for i in listing.items] == [
        ((B, 2), "trash"), ((A, 1), "file")]  # fmt: skip
    alone = outcomes(Library(), [entry(B, 1, 20, "file", add), es[2]])
    assert alone.library.files == {} and not conflicts(alone, TRASH)


# ---------- the stricter oracle: which change landed on which file, from the outcomes alone

# what a split song (a replacement made apart from another change) still leaves: a trash some of
# its files keep against unlisted, or a file of it in the trash by a rule the oracle reads otherwise
OPEN = frozenset({"SPLIT-TRASH-UNLISTED", "TRASH-UNLISTED", "TRASH-RULE", "WRONG-TRASH"})


@pytest.mark.slow
@pytest.mark.parametrize(
    ("kinds", "kw"),
    [
        ("no replace/outside", {}),
        ("no replace/outside", {"twins": True}),
        ("all kinds", {"unique_outside": True}),
        ("all kinds", {"twins": True, "unique_outside": True}),
        ("edit outside replace sync", {}),
    ],
)
@settings(deadline=None)
@given(seed=st.integers(0, 100_000))
def test_three_copies_changing_apart_put_every_change_on_the_file_its_author_meant(seed, kinds, kw):
    """The stricter oracle (`tests/mergeoracle.py`): every file carries a token only it holds and
    every change a value no other sets, so which change landed on which file is read from the
    outcomes alone, against the file its author changed. Three copies change and sync at random:
    no wrong song, no file lost, no value lost unlisted, no copy different, every field the latest
    and every place the latest move's; without replacements, no problem at all."""
    import mergeoracle

    w = mergeoracle.run(seed, mergeoracle.KINDSETS[kinds], **kw)
    found = {cls for cls, _ in w.problems}
    allowed = OPEN if "replace" in mergeoracle.KINDSETS[kinds] else frozenset()
    assert found <= allowed, (found, [p for p in w.problems if p[0] not in allowed][:3], w.trail)
