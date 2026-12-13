"""The engine's pure core (src/musikata_core/sync/replica.py; A8.1, A8.10, A8.12 to A8.14, A8.19):
copies of one library driven through it over the simulation's fakes (`replicas.World`): founding,
an empty folder filled from a snapshot, changes both ways, a crash mid-batch recovered, the values
kept beside the files written into each copy's own stores; and its plain functions alone.

Why: the engine joins every mechanism for one folder, and what it decides (what to send, when a
batch is made, what the record keeps) is here, testable without a socket, a thread or a disk;
the engine's own tests then only show the edges carry it (testing.md, "Sync")."""

from hypothesis import given, settings
from hypothesis import strategies as st
from replicas import World
from replicas import song as song_file

from musikata_core.sync import merge, replica
from musikata_core.sync.record import Row

A, B, C = (
    "Lumen Drift/Glass Harbor/01 Tidewater.flac",
    "Lumen Drift/Glass Harbor/02 Neap.flac",
    "Other/03 Gull.flac",
)
SONGS = {
    A: song_file("a", title="Tidewater"),
    B: song_file("b", title="Neap"),
    C: song_file("c", title="Gull"),
}


def two(seed=0, **kw):
    w = World(2, seed, **kw)
    w.found(0, SONGS)
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    return w


def test_an_empty_folder_fills_from_the_founders_snapshot():
    """A8.10, R20.18: the newcomer takes the founder's merge base and fetches every file."""
    w = two()
    assert w.disk(1) == w.disk(0)
    assert len(w.disk(1)) == 3
    assert w.copy(1).plans and not w.copy(1).plans[0].held
    assert w.copy(1).replica.shown().snapshot == ""


def test_an_edit_goes_both_ways():
    w = two(1)
    w.edit(1, A, year=2001)
    w.scan(1)
    w.settle()
    assert w.disk(0)[A][1]["year"] == 2001
    w.edit(0, B, title="Neap Tide")
    w.scan(0)
    w.settle()
    assert w.disk(1)[B][1]["title"] == "Neap Tide"
    assert w.disk(0) == w.disk(1)
    assert any("From Laptop" in e.description for e in w.copy(0).history)
    assert any("Found on Desktop" in e.description for e in w.copy(0).history)


def test_a_move_a_trash_and_a_new_file_go_across():
    w = two(2)
    w.move(0, A, "Moved/01 Tidewater.flac")
    w.add(0, "New/04 Ebb.flac", song_file("d", title="Ebb"))
    w.scan(0)
    w.to_trash(0, C)
    w.settle()
    assert w.disk(1) == w.disk(0)
    assert set(w.disk(1)) == {"Moved/01 Tidewater.flac", B, "New/04 Ebb.flac"}
    assert [p for p, _ in w.copy(1).disk.trashed] == [C]


def test_a_crash_mid_batch_is_recovered_at_the_next_start():
    w = two(3)
    w.edit(0, A, year=1999)
    w.move(0, B, "Moved/02 Neap.flac")
    w.scan(0)
    w.copy(1).crash = 2  # batch.json written, then one step, then dead
    w.settle()
    assert w.crashes == 1
    w.connect_all()
    w.settle()
    assert w.disk(1) == w.disk(0)
    assert w.copy(1).disk.batch is None


def test_a_change_made_apart_on_both_lands_alike_and_is_listed():
    w = two(4)
    c = w.conns[0]
    w.cut(c)
    w.edit(0, A, year=1990)
    w.scan(0)
    w.clock.ms += 5
    w.edit(1, A, year=2020)
    w.scan(1)
    w.connect(0, 1)
    w.settle()
    assert w.disk(0) == w.disk(1)
    assert w.disk(0)[A][1]["year"] == 2020
    assert w.copy(0).replica.shown().kept and w.copy(1).replica.shown().kept


def test_the_values_beside_the_files_reach_the_other_copys_stores():
    """The values kept beside the files are written into the receiving copy's own stores, each
    kind once (a setting, an exclusion and its inclusion, a smart rule, a colour, a list)."""
    w = two(5)
    w.value(0, "settings", {"setting": "tags.history_days", "value": 30})
    w.value(0, "exclude", {"path": "Live"})
    w.value(0, "rule", {"path": "Best.m3u8", "rule": {"format": 1, "rating": 4}})
    w.value(0, "colour", {"computer": w.copy(0).computer, "colour": "teal"})
    w.value(0, "playlist", {"path": "Mix.m3u8", "lines": [[A, SONGS[A].hash]]})
    w.settle()
    got = w.copy(1).values
    assert got[merge.SETTING, "tags.history_days"] == 30
    assert got[merge.EXCLUDED, "Live"] is True
    assert got[merge.RULE, "Best.m3u8"] == {"format": 1, "rating": 4}
    assert got[merge.COLOUR, w.copy(0).computer] == "teal"
    assert got[merge.LIST, "Mix.m3u8"]
    w.value(0, "include", {"path": "Live"})
    w.settle()
    assert w.copy(1).values[merge.EXCLUDED, "Live"] is False
    assert replica.written_values(w.copy(1).replica.record)[merge.EXCLUDED, "Live"] is False


# ---------- the plain functions


def row(path, ident="x", **fields):
    return Row(path, 1, ident, None, "n", fields)


def test_the_runs_rows_but_where_a_save_changed_a_path_meanwhile():
    before = {"a": row("a"), "b": row("b"), "c": row("c")}
    ran = {"a": row("a", year=1), "b2": row("b2"), "c": row("c")}
    now = {"a": row("a"), "b": row("b"), "c": row("c", title="saved"), "d": row("d")}
    got = replica.rows_merged(before, ran, now)
    assert got == {
        "a": row("a", year=1),
        "b2": row("b2"),
        "c": row("c", title="saved"),
        "d": row("d"),
    }
    assert replica.rows_merged(before, ran, {"a": row("a"), "b": row("b")}) == {
        "a": row("a", year=1),
        "b2": row("b2"),
    }


def test_the_values_due_are_those_changed_since_written_of_the_scopes_sync_writes():
    landed = {
        (merge.SETTING, "x"): 1,
        (merge.DISMISSED, "k"): True,
        (merge.LIST, "p"): [["a", "h"]],
        (merge.COLOUR, "c"): "red",
    }
    written = {(merge.SETTING, "x"): 1, (merge.LIST, "p"): [["a", "g"]]}
    assert replica.values_due(landed, written) == {
        (merge.LIST, "p"): [["a", "h"]],
        (merge.COLOUR, "c"): "red",
    }


def test_what_members_said_of_a_log_and_what_one_lacks():
    assert replica.heard_of([], "L") is None
    assert replica.heard_of([{"M": (3, "f")}], "L") == {}
    assert replica.heard_of([{"L": (3, "f")}, {"L": (2, "e")}], "L") == {3: "f", 2: "e"}


def test_a_base_written_and_read_back():
    lib = replica.library_of(
        {"a.flac": Row("a.flac", 3, "a" * 64, "b" * 64, "c" * 64, {"title": "A"})},
        {(merge.SETTING, "x"): 1},
    )
    base = replica.Base(lib, {"0" * 8 + "-0000-4000-8000-" + "0" * 12: (2, "f" * 64)})
    lid = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
    doc = replica.base_to_file(lid, base)
    assert replica.base_from_file(doc, lid) == base
    assert replica.base_from_file(doc, "1" + lid[1:]) is None
    assert replica.base_from_file(None, lid) is None
    assert replica.base_from_file({**doc, "songs": [{"path": "x"}]}, lid) is None


# ---------- properties over the copies


@settings(deadline=None)
@given(st.integers(0, 2**32 - 1), st.integers(5, 30))
def test_any_scenario_leaves_every_copy_with_the_same_folder(seed, count):
    """A8.20: whatever each copy changes, whatever is cut and crashes, once healed every copy's
    folder is the same, with nothing placed unchecked."""
    w = World(3, seed)
    w.found(0, SONGS)
    w.empty(1)
    w.empty(2)
    w.connect_all()
    w.settle()
    w.random(count)
    w.heal()
    assert w.disk(0) == w.disk(1) == w.disk(2)
    assert not any(w.copy(i).disk.unchecked for i in range(3))
