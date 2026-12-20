"""Two libraries that become one (src/musikata_core/sync/compare.py; R20.22, A8.12): what the copy
that joins logs of the comparison, as plain data, and what every copy of the library then holds and
lists, over the copies in memory (`replicas.World`): what agrees, what either side alone has, what
differs held until it is settled, by a choice, by hand, all at once, and undone.

Why: it is the first thing a person does with sync, with two libraries of years behind it; a value
taken over the other unasked, or a song lost, is lost on both computers at once."""

import pytest
from replicas import World
from syncsim import song_file

from musikata_core.sync import aside as asides
from musikata_core.sync import compare, listings, merge, record
from musikata_core.sync import log as logs
from musikata_core.sync.record import Held, Row

A, B, C = "LD/01 Tidewater.flac", "LD/02 Neap.flac", "LD/03 Gull.flac"
OTHER = "desktop"


def row(path, sound="h" * 64, sha="5" * 64, nonsound="n", lines=None, **fields):
    return Row(path, 10, sound, sha, nonsound if sound else None, fields, 7, lines)


def plan(*held, here=()):
    return record.Plan((), (), held, tuple(here), False)


# ---------- what is logged ----------


def test_a_song_that_differs_holds_both_values_of_each_field_that_does():
    h = Held(row(A, title="Neap Tide", year=2021, genres=["X"]),
             row(A, title="Neap tide", year=2021), "tags")  # fmt: skip
    assert compare.differing(h, OTHER, {}) == {
        "path": A, "hash": "h" * 64, "with": OTHER,
        "fields": {"genres": [["X"], None], "title": ["Neap Tide", "Neap tide"]},
    }  # fmt: skip
    moved = compare.differing(Held(row(A), row("New/x.flac"), "place"), OTHER, {})
    assert moved["place"] == [A, "New/x.flac"] and "fields" not in moved
    frames = compare.differing(Held(row(A), row(A, nonsound="m", sha="6" * 64), "tags"), OTHER, {})
    assert frames["outside"] == [["5" * 64, "n"], ["6" * 64, "m"]]
    assert compare.differing(Held(row(A), row(A, sha="6" * 64), "tags"), OTHER, {}) is None


def test_a_playlist_differs_by_its_lists_and_another_file_by_its_bytes():
    lines = (("a.flac", "h"),)
    mine = row("P.m3u8", None, "6" * 64, lines=lines)
    there = {"P.m3u8": [["b.flac", "h"]]}
    out = compare.differing(Held(row("P.m3u8", None), mine, "file"), OTHER, there)
    assert out["lines"] == [[["b.flac", "h"]], [["a.flac", "h"]]] and "outside" not in out
    same = compare.differing(
        Held(row("P.m3u8", None), mine, "file"), OTHER, {"P.m3u8": [["a.flac", "h"]]}
    )
    assert same is None
    cover = compare.differing(
        Held(row("c.jpg", None), row("c.jpg", None, "6" * 64), "file"), OTHER, {}
    )
    assert cover["outside"] == [["5" * 64, None], ["6" * 64, None]]


def test_files_only_here_are_sent_but_by_a_copy_compared_back_in_each_with_its_whole_hash():
    unread, known = row("new.flac", sha=None), row("b.flac")
    two_songs = Held(row(A), row(A, "i" * 64, sha=None), "file")
    p = plan(two_songs, Held(row(B), None, "name"), here=[unread, known])
    assert compare.needed(p, False) == [A, "new.flac"] and compare.needed(p, True) == [A]
    hashes = {"new.flac": "7" * 64, A: "8" * 64}
    made = compare.logged(p, hashes.get, OTHER)
    assert [(f["path"], f["sha256"][0]) for f in made.files] == [
        (A, "8"),
        ("b.flac", "5"),
        ("new.flac", "7"),
    ]
    assert made.differs == ()
    back = compare.logged(p, {A: "8" * 64}.get, OTHER, back_in=True)
    assert [f["path"] for f in back.files] == [A]
    assert [f["path"] for f in compare.logged(p, lambda q: None, OTHER).files] == ["b.flac"]


def test_the_changes_are_split_into_parts_an_entry_can_hold():
    many = [{"path": f"{i:04}", "x": "y" * 100} for i in range(50)]
    parts = list(compare.split(many, 1000))
    assert [c for p in parts for c in p] == many and all(0 < len(p) < 10 for p in parts)
    assert list(compare.split([])) == []
    assert len(list(compare.split([{"x": "y" * 5000}] * 2, 1000))) == 2  # each past it, alone


# ---------- the two become one ----------

THEIRS = {
    A: song_file("a", title="Tidewater", year=2019, rating=3),
    B: song_file("b", title="Neap"),
    C: song_file("c", title="Gull"),
    "Only/Desktop.flac": song_file("d"),
}
MINE = {
    A: song_file("a", title="Tide water", year=2019, rating=5),
    B: song_file("b", title="Neap"),
    "New/Gull.flac": song_file("c", title="Gull"),
    "Only/Laptop.flac": song_file("e"),
}


def joined(seed=1, mine=MINE, third=True):
    """Desktop's library, Laptop's other one joined to it, and Media-PC's empty folder."""
    w = World(3, seed)
    w.found(0, THEIRS)
    w.empty(1, mine)
    w.connect(0, 1)
    w.settle()
    if third:
        w.empty(2)
        w.connect_all()
        w.settle()
    return w


def kept(w, i):
    return {(x.field, x.songs[0][0] if x.songs else x.key): x for x in w.copy(i).replica.kept}


def fields(w, i, path):
    return w.copy(i).disk.files[path].fields


def test_what_agrees_and_what_one_side_has_sync_and_what_differs_stays_and_is_listed_everywhere():
    w = joined()
    for i in range(3):
        files = set(w.copy(i).disk.files)
        assert {"Only/Desktop.flac", "Only/Laptop.flac", A, B} <= files
        assert w.copy(i).disk.trashed == []
    assert fields(w, 0, A)["title"] == "Tidewater" and fields(w, 1, A)["title"] == "Tide water"
    assert "New/Gull.flac" in w.copy(1).disk.files and C in w.copy(0).disk.files
    assert fields(w, 2, A)["title"] == "Tidewater"  # the library kept is Desktop's
    ids = [{k: x.id for k, x in kept(w, i).items()} for i in range(3)]
    assert ids[0] == ids[1] == ids[2] and {k[0] for k in ids[0]} == {"title", "rating", "place"}
    title = kept(w, 2)["title", A]
    assert listings.differs(title) and not any(r.landed for r in title.rows)
    assert {(r.value, r.computers) for r in title.rows} == {
        ("Tidewater", (w.copy(0).computer,)), ("Tide water", (w.copy(1).computer,))}  # fmt: skip


@pytest.mark.parametrize("by", [0, 1, 2])
@pytest.mark.parametrize("which", [0, 1])
def test_a_choice_of_either_value_on_any_copy_ends_the_same_on_all(by, which):
    w = joined(2)
    for x in list(kept(w, by).values()):
        r = next(r for r in x.rows if r.computers == (w.copy(which).computer,))
        w.says(by, logs.SETTLE, listings.settle_change(x, r.value))
        w.settle()
    assert w.disk(0) == w.disk(1) == w.disk(2)
    assert fields(w, 0, A)["title"] == ("Tidewater", "Tide water")[which]
    assert fields(w, 0, A)["rating"] == (3, 5)[which]
    assert (C in w.copy(2).disk.files) is (which == 0)
    assert all(kept(w, i) == {} for i in range(3))
    assert not any(c.reason == asides.LISTING for c in w.copy(1).replica.aside.changes.values())


def test_an_edit_by_hand_settles_its_field_and_the_song_waits_for_the_rest():
    """R20.22: a third title typed on any copy settles the title's row; the rating still waits."""
    w = joined(3)
    w.edit(0, A, title="Tidewaters")
    w.scan(0)
    w.settle()
    assert all(("title", A) not in kept(w, i) and ("rating", A) in kept(w, i) for i in range(3))
    assert fields(w, 2, A)["title"] == "Tidewaters"
    assert fields(w, 1, A)["title"] == "Tide water"  # its own version until the song is settled
    x = kept(w, 1)["rating", A]
    w.says(1, logs.SETTLE, listings.settle_change(x, 5))
    w.settle()
    assert [dict(fields(w, i, A)) for i in range(3)] == [
        {"title": "Tidewaters", "year": 2019, "rating": 5}] * 3  # fmt: skip


def test_a_choice_undone_lists_both_values_again_each_with_its_computer():
    w = joined(4)
    x = kept(w, 0)["title", A]
    e = w.says(0, logs.SETTLE, listings.settle_change(x, "Tide water"))
    w.settle()
    assert ("title", A) not in kept(w, 2)
    w.says(0, logs.UNSETTLE, listings.unsettle_change((e.log, e.n), x))
    w.settle()
    for i in range(3):
        again = kept(w, i)["title", A]
        assert {(r.value, r.computers) for r in again.rows} == {
            (r.value, r.computers) for r in x.rows
        }


def test_it_waits_still_once_its_entry_is_dropped_and_an_edit_then_settles_it():
    """Why: the entry goes once every copy has it, long before a person looks."""
    w = joined(5)
    for i in range(3):  # each copy says something since, so the entry is known held by all
        w.edit(i, B, year=1990 + i)
        w.scan(i)
        w.settle()
        w.drop()
        w.settle()
    own = w.copy(1).replica.log.own
    assert all(w.copy(i).replica.log.chain(own).base > 0 for i in (0, 2))
    assert w.copy(1).replica.log.chain(own).base == 0  # a step waits there: its log is kept
    assert all(("title", A) in kept(w, i) for i in range(3))
    assert fields(w, 1, A)["title"] == "Tide water"
    for field_, value in (("title", "Third"), ("rating", 1)):
        w.edit(2, A, **{field_: value})
        w.scan(2)
        w.settle()
    assert all(not {k for k in kept(w, i) if k[1] == A} for i in range(3))
    assert fields(w, 1, A)["title"] == fields(w, 0, A)["title"] == "Third"


def test_two_songs_at_one_path_are_both_kept_one_renamed():
    w = joined(6, {A: song_file("quite another", title="Other")}, third=False)
    for i in range(2):
        held = {f.hash for f in w.copy(i).disk.files.values()}
        assert {THEIRS[A].hash, song_file("quite another").hash} <= held
        assert w.copy(i).disk.trashed == []
    assert w.disk(0) == w.disk(1)
    assert {x.field for x in w.copy(0).replica.kept} == {merge.FILES}


def test_a_crash_before_it_is_logged_compares_again_and_loses_nothing():
    w = World(2, 7)
    w.found(0, THEIRS)
    w.empty(1, MINE)
    w.copy(1).crash = 0  # as the fill's batch begins: the plan was made, nothing logged
    w.connect(0, 1)
    w.settle()
    assert w.crashes == 1
    w.connect_all()
    w.scan(1)
    w.settle()
    assert "Only/Laptop.flac" in w.copy(0).disk.files and ("title", A) in kept(w, 0)
    assert w.copy(1).replica.base.fill is None


def test_one_row_stands_over_all_that_differs_between_two_computers():
    w = joined(8)
    found = list(w.copy(2).replica.kept)
    (over,) = listings.pairings(found)
    assert over.field == listings.PAIRING and len(over.songs) == 2  # Tidewater and Gull
    assert [r.value for r in over.rows] == sorted((w.copy(0).computer, w.copy(1).computer))
    assert listings.pairings(found[:1]) == [] and listings.pairings([]) == []
