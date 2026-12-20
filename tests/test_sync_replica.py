"""The engine's pure core (src/musikata_core/sync/replica.py; A8.1, A8.10, A8.12 to A8.14, A8.19):
copies of one library driven through it over the simulation's fakes (`replicas.World`): founding,
an empty folder filled from a snapshot, changes both ways, a crash mid-batch recovered, the values
kept beside the files written into each copy's own stores; and its plain functions alone.

Why: the engine joins every mechanism for one folder, and what it decides (what to send, when a
batch is made, what the record keeps) is here, testable without a socket, a thread or a disk;
the engine's own tests then only show the edges carry it (testing.md, "Sync")."""

import dataclasses

import pytest
import replicas
from hypothesis import example, given, settings
from hypothesis import strategies as st
from replicas import World
from replicas import song as song_file

from musikata_core.sync import apply, claim, listings, merge, names, record, replica
from musikata_core.sync import aside as asides
from musikata_core.sync import log as logs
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


def test_fields_and_other_frames_changed_together_reach_the_other_copy_both():
    """A8.12 (decision 1 of Dec 12): MusiKata's fields and another program's frames edited in
    one go log both, and the other copy ends with both; neither copy plans an outside change
    again after it."""
    w = World(2, 41)
    w.found(0, {p: dataclasses.replace(f, nonsound=replicas.digest(f"{p} frames"))
                for p, f in SONGS.items()})  # fmt: skip
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    w.edit(1, A, year=2002)
    w.other_frames(1, A, "replaygain")
    w.scan(1)
    w.settle()
    mine, theirs = w.copy(1).disk.files[A], w.copy(0).disk.files[A]
    assert theirs.fields["year"] == 2002 and theirs.nonsound == mine.nonsound
    kinds = [e.kind for (_, _), data in sorted(w.copy(1).keeper.entries.items())
             for e in [logs.read(data)]]  # fmt: skip
    assert kinds.count(logs.OUTSIDE) == 1 and logs.TAGS in kinds
    held = [len(w.copy(i).keeper.entries) for i in (0, 1)]
    files = [dict(w.copy(i).disk.files) for i in (0, 1)]
    for i in (0, 1):
        w.scan(i)
    w.settle()
    assert [len(w.copy(i).keeper.entries) for i in (0, 1)] == held  # nothing logged again
    assert [dict(w.copy(i).disk.files) for i in (0, 1)] == files  # nor written again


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
    kind once (a setting, an exclusion and its inclusion, a smart rule, a color, a list)."""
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
    assert got[merge.COLOR, w.copy(0).computer] == "teal"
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
        (merge.COLOR, "c"): "red",
    }
    written = {(merge.SETTING, "x"): 1, (merge.LIST, "p"): [["a", "g"]]}
    assert replica.values_due(landed, written) == {
        (merge.LIST, "p"): [["a", "h"]],
        (merge.COLOR, "c"): "red",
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


@pytest.mark.slow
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
    landed = w.copy(0).replica.outcome.library.values
    for i in range(3):  # each copy's stores hold the values that landed, the same everywhere
        assert {k: v for k, v in w.copy(i).values.items() if k in landed} == dict(landed)
        assert w.copy(i).replica.outcome.library.values == landed
    w.drop()  # healed: what every copy applied dropped, the bases moved over it
    w.settle()
    w.drop()
    if w.copy(1).disk.files:
        w.edit(1, min(w.copy(1).disk.files), title="After the drop")
    w.add(1, "New/After the drop.flac", song_file("after the drop"))
    w.scan(1)
    w.settle()
    assert w.disk(0) == w.disk(1) == w.disk(2)


# ---------- the states, as tables (A8.19, R20.6, R20.7)


def line(**kw):
    return replica.Line("c", **{"connected": True, **kw})


@pytest.mark.parametrize(
    "the_line, online, paused, clock_off, newer, state",
    [
        (line(), True, False, False, False, replica.SYNCED),
        (line(syncing=True), True, False, False, False, replica.SYNCING),
        (line(syncing=True), True, True, False, False, replica.PAUSED),
        (line(), True, False, True, False, replica.PAUSED),
        (line(), False, False, False, False, replica.AWAY),
        (None, True, False, False, False, replica.AWAY),
        (line(connected=False), True, False, False, False, replica.AWAY),
        (line(far=True), True, False, False, False, replica.FAR),
        (line(far=True), False, True, False, False, replica.FAR),
        (line(newer=True), True, False, False, False, replica.NEWER),
        (None, False, False, False, True, replica.NEWER),
    ],
)
def test_each_copys_state(the_line, online, paused, clock_off, newer, state):
    """A copy's line, by precedence: a newer format, too far behind, away, paused (here, or
    its clock off), syncing, else synced."""
    got = replica.copy_state(
        the_line, online=online, paused=paused, clock_off=clock_off, newer=newer
    )
    assert got == state


@pytest.mark.parametrize(
    "shown, claimed_by, reachable, state",
    [
        (replica.Shown(lines=(line(),)), "", True, replica.SYNCED),
        (replica.Shown(lines=(line(),)), "studio", True, replica.CLAIMED),
        (replica.Shown(lines=(line(),), paused=True), "", True, replica.PAUSED),
        (replica.Shown(lines=(line(),), room_short=9), "", True, replica.ROOM),
        (replica.Shown(lines=(line(),), newer=("Desktop",)), "", True, replica.NEWER),
        (replica.Shown(snapshot=replica.FILL), "", True, replica.FILLING),
        (replica.Shown(snapshot=replica.BACK), "", True, replica.BACK_IN),
        (replica.Shown(lines=(line(),), files_left=3), "", True, replica.RECEIVING),
        (replica.Shown(lines=(line(to_send=2),)), "", True, replica.SENDING),
        (replica.Shown(lines=(line(sending=True),)), "", True, replica.SENDING),
        (replica.Shown(lines=(line(connected=False, to_send=2),)), "", True, replica.ALONE),
        (replica.Shown(), "", True, replica.ALONE),
        (replica.Shown(lines=(line(),)), "", False, replica.ALONE),
    ],
)
def test_the_folders_state(shown, claimed_by, reachable, state):
    """The card's state, by precedence: another sharer's claim, paused, room, a newer format,
    a fill, files coming, entries going, no copy reachable, else fully synced."""
    assert replica.folder_state(shown, claimed_by=claimed_by, reachable=reachable) == state


# ---------- each leftover of the slices before (S9's brief)


def test_a_scan_begun_before_the_record_was_written_is_dropped_and_done_again():
    """record.stale (#209): a batch closed while the scan ran."""
    w = two(6)
    r = w.copy(1).replica
    out = r.scanned(replica.Scan(r.written_ms - 1, dict(r.record.rows)))
    assert out.scan and not out.batch


def test_a_record_behind_its_own_log_is_brought_up_logging_nothing_again():
    """record.check UP: a crash between logging and writing record.json (bring_up)."""
    w = two(7)
    r = w.copy(1).replica
    old = r.record
    w.edit(1, A, year=1971)
    w.scan(1)
    n = r.log.highest(r.log.own)
    r.record = old  # record.json as it was before the crash
    w.scan(1)
    assert r.log.highest(r.log.own) == n and r.record.n == n
    assert r.record.rows[A].fields["year"] == 1971


def test_a_folder_never_synced_here_takes_a_fresh_identity_and_is_compared_back_in():
    """record.check FRESH (a copied folder, A8.12): a new log identity, then a snapshot asked
    as compared back in; what only it holds is listed on it alone."""
    w = two(8)
    c = w.copy(1)
    old = c.replica.log.own
    c.saved["synced"] = "11111111-1111-4111-8111-111111111111"  # its index names another
    w.add(1, "Only/Here.flac", song_file("here"))
    w.scan(1)
    assert c.replica.log.own != old and c.replica.record.compare
    w.settle()
    assert c.replica.want == "" and not c.replica.record.compare
    assert [x.songs[0][0] for x in of(c, "alone")] == ["Only/Here.flac"]
    assert c.plans[-1].back_in


def test_a_record_waiting_on_its_comparison_asks_for_a_snapshot():
    w = two(9)
    r = w.copy(1).replica
    r.record = r.record.__class__(**{**r.record.__dict__, "compare": True})
    w.scan(1)
    assert r.want == replica.BACK
    w.settle()
    assert not r.record.compare


def test_a_sharers_saves_are_logged_as_its_own_and_their_paths_taken_as_made():
    """claim (S7): the claimer reads each sharer's file before a scan and logs its saves as that
    computer's entries; the paths they touched aren't logged again."""
    w = two(10)
    c = w.copy(0)
    sharer = "0000000a-0000-4000-8000-00000000000a"
    w.edit(0, A, year=1980)  # the sharer's save, on the shared folder
    saves = claim.saved(
        claim.Saves(sharer),
        "tags",
        w.clock.ms + replicas.T0_MS,
        "Year",
        [{"path": A, "hash": SONGS[A].hash, "fields": {"year": 1980}}],
    )
    rows = dict(replicas.rows_of(c.disk.files))
    c.replica.scanned(replica.Scan(c.replica.written_ms + 1, rows, saves={sharer: saves}))
    mine = [
        c.replica.entry(c.replica.log.own, n)
        for n in range(1, c.replica.log.highest(c.replica.log.own) + 1)
    ]
    assert [e.computer for e in mine if e.kind == "tags"] == [sharer]
    assert c.replica.record.shared[sharer] == 1


def test_bytes_no_copy_holds_set_the_song_aside_as_couldnt_apply():
    """transfer.Unheld (S6): every member says it holds none."""
    w = two(11)
    r = w.copy(0).replica
    ghost = song_file("ghost")
    e = r.log.make(
        w.copy(0).computer,
        w.clock.ms + replicas.T0_MS,
        "file",
        "a file",
        [
            {
                "path": "Ghost.flac",
                "sha256": ghost.sha256,
                "size": ghost.size,
                "hash": ghost.hash,
                "fields": {},
                "added": logs.iso(0),
            }
        ],
        name="Desktop",
    )
    assert r._kept(e)
    r.due = True
    w._take(0, r.pump())
    w.settle()
    shown = w.copy(1).replica.shown()
    assert [x.reason for x in shown.listed] == [asides.UNHELD]


def test_a_linked_folder_away_is_shown_and_its_steps_wait():
    """Ran.away (S5): a linked folder whose drive is away gets no writes."""
    w = two(12)
    w.copy(1).disk.away_links = {"Other"}
    w.edit(0, C, year=1960)
    w.scan(0)
    w.settle()
    assert w.copy(1).replica.shown().away == ("Other",)
    assert w.disk(1)[C][1].get("year") is None


def test_a_step_that_fails_is_set_aside_and_tried_again_on_retry():
    """aside (S5): set aside with why; Retry tries it again."""
    w = two(13)
    d = w.copy(1).disk
    d.fail[("tags", A)] = PermissionError(13, "read-only", A)
    w.edit(0, A, year=1950)
    w.scan(0)
    w.settle()
    r = w.copy(1).replica
    assert r.shown().aside == 1 and w.disk(1)[A][1].get("year") is None
    d.fail.clear()
    r.retry_now(asides.RETRY)
    w.settle()
    assert r.shown().aside == 0 and w.disk(1)[A][1]["year"] == 1950


def test_pause_stops_asking_and_resume_goes_on():
    """R20.19: paused, nothing is fetched; resumed, it comes."""
    w = World(2, 14)
    w.found(0, SONGS)
    w.empty(1)
    w._take(1, w.copy(1).replica.set_paused(True))
    w.connect(0, 1)
    w.settle()
    assert w.copy(1).replica.shown().paused and len(w.disk(1)) == 0
    w._take(1, w.copy(1).replica.set_limit(1_000_000))
    w._take(1, w.copy(1).replica.set_paused(False))
    w.settle()
    assert w.disk(1) == w.disk(0)


def test_a_copy_with_no_base_yet_says_none_and_is_asked_again_later():
    """The snapshot: a newcomer asking another newcomer is told none, and asks again."""
    w = World(3, 15)
    w.empty(1)
    w.empty(2)
    w.connect(1, 2)
    w.step(1000)  # each tells the other it has none: asked again every 30 seconds
    assert all(w.copy(i).replica.want == replica.FILL for i in (1, 2))
    assert w.copy(1).replica.deadline() is not None
    w.found(0, SONGS)
    w.connect_all()
    w.settle()
    assert w.disk(1) == w.disk(2) == w.disk(0)


def test_an_entry_that_cant_be_kept_closes_the_connection():
    """log.Broken: the other moved past it; the next connection sends it again."""
    w = two(16)
    w.copy(1).keeper.fail.add("keep")
    w.edit(0, A, year=1940)
    w.scan(0)
    w.settle()
    assert not any(c.open for c in w.conns)
    w.copy(1).keeper.fail.clear()
    w.connect(0, 1)
    w.settle()
    assert w.disk(1)[A][1]["year"] == 1940


def test_too_far_behind_and_a_newer_format_are_on_the_copys_line_and_behind_asks_back_in():
    w = two(17)
    r = w.copy(0).replica
    conn = w.conns[0]
    lk = r.links[conn]
    out = replica.Out()
    r._log_out(out, conn, lk, logs.Out(events=[logs.TooFar("x", 1), logs.Stuck("x", 2, "y")]))
    assert r.shown().lines[0].far
    r._log_out(out, conn, lk, logs.Out(events=[logs.Behind("x", 5)]))
    assert r.want == replica.BACK
    w.cut(conn)
    r.want = ""
    w._take(0, r.connect(conn, w.copy(1).computer, newer=True))
    assert r.shown().lines[0].newer


def test_the_names_some_copy_cant_make_are_listed():
    """names (S7): a copy whose folders refuse `:` says so in its `allow`; a song named with one
    is written nowhere and listed."""
    w = two(18)
    w._take(1, w.copy(1).replica.allow(names.WINDOWS_NTFS))
    w._take(1, w.copy(1).replica.allow(names.WINDOWS_NTFS))  # the same again: nothing logged
    w.settle()
    w.add(0, "AC:DC/Back.flac", song_file("back"))
    w.scan(0)
    w.settle()
    assert w.copy(1).replica.shown().unnamed and "AC:DC/Back.flac" not in w.disk(1)
    assert w.copy(0).replica.shown().unnamed


def test_a_value_that_couldnt_be_written_is_tried_again_by_the_next_batch():
    w = two(19)
    fails = []

    def write(c, scope, key, value):
        if c.n == 1:
            fails.append(key)
        if fails == [key]:
            return None
        c.values[scope, key] = value
        return []

    replicas._write, old = write, replicas._write
    try:
        w.value(0, "settings", {"setting": "x.y", "value": 1})
        w.settle()
        assert (merge.SETTING, "x.y") not in w.copy(1).values
        w.value(0, "settings", {"setting": "x.z", "value": 2})
        w.settle()
    finally:
        replicas._write = old
    assert w.copy(1).values[merge.SETTING, "x.y"] == 1


def test_a_batch_json_that_cant_be_read_is_a_cut_and_the_folder_takes_a_fresh_identity():
    """#209: a batch.json that can't be read leads to a fresh comparison."""
    w = two(20)
    r = w.copy(1).replica
    old = r.log.own
    assert not r.recover({"nonsense": 1}, w.copy(1).disk.look)
    w.scan(1)
    assert r.log.own != old and r.want == replica.BACK
    assert r.recover(None, w.copy(1).disk.look)


def test_what_couldnt_be_saved_or_made_is_said_and_sync_goes_on(caplog):
    w = World(2, 22)
    c = w._make(0, SONGS, True)
    r = c.replica
    kept = r.save_record_
    r.save_record_ = lambda rec: False
    r.save_base = lambda b: False
    r.history = lambda e: (_ for _ in ()).throw(OSError("full"))
    w.scan(0)
    assert "couldn't be written" in caplog.text
    r.save_record_ = kept  # a record not written holds the batches (M5): written now
    w.empty(1).replica.history = r.history
    w.connect(0, 1)
    w.settle()
    w.edit(1, A, year=1930)
    w.scan(1)
    w.settle()
    assert w.disk(0)[A][1]["year"] == 1930 and "history entry" in caplog.text
    assert "the scan's history entry" in caplog.text
    c.keeper.fail.add("keep")
    w.edit(0, A, year=1931)
    w.scan(0)
    assert "couldn't be kept" in caplog.text


def test_the_values_written_read_back_passing_by_what_isnt_one():
    rec = replica.with_values(two(23).copy(0).replica.record, {(merge.SETTING, "x"): 1})
    rec = rec.__class__(**{**rec.__dict__, "extra": {replica.VALUES: [["a", "b", 1], ["a"], 3]}})
    assert replica.written_values(rec) == {("a", "b"): 1}
    assert replica.written_values(None) == {}


def test_a_batch_on_a_folder_not_this_librarys_writes_nothing():
    """apply's ROOT: root.json isn't the paired library's (an empty mount point)."""
    w = two(24)
    w.copy(1).disk.root_id = "another"
    w.edit(0, A, year=1920)
    w.scan(0)
    w.value(0, "settings", {"setting": "a.b", "value": 1})
    w.settle()
    r = w.copy(1).replica
    assert r.shown().stopped == "root" and (merge.SETTING, "a.b") not in w.copy(1).values
    job = r.batch() or None
    assert job is None or job.run(w.copy(1).disk).ran.stopped == "root"


def test_short_of_room_nothing_more_is_asked_and_the_card_says_so():
    """R20.19, A8.16: the room looked at again each minute while short."""
    w = World(2, 25)
    w.found(0, SONGS)
    c = w.empty(1)
    c.disk.size, c.disk.free = 1000, 10
    w.connect(0, 1)
    for _ in range(5):
        w.step(1000)
        w.clock.ms += 61_000
        w._take(1, c.replica.pump())
        w._take(0, w.copy(0).replica.pump())
    shown = c.replica.shown()
    assert shown.room_short and replica.folder_state(shown) == replica.ROOM
    c.disk.free = 10_000_000
    w.settle()
    assert w.disk(1) == w.disk(0)


def test_a_founder_with_entries_before_the_newcomer_is_filled_once_it_has_them():
    """The fill waits until the entries its sender had applied are applied (caught_up)."""
    w = World(2, 26)
    w.found(0, SONGS)
    w.empty(1)
    w.connect(0, 1)
    w.step(1)
    w.cut(w.conns[0])
    w.edit(0, A, year=1910)
    w.scan(0)  # waits for a member's word: logged once one is heard
    w.connect(0, 1)
    w.settle()
    assert w.disk(1) == w.disk(0) and w.disk(1)[A][1]["year"] == 1910


def test_a_newcomers_own_files_are_held_where_they_differ_and_sent_where_only_it_has_them():
    """record.plan (A8.12): a file at a path the library holds otherwise is held for the
    comparison; two of the library's names one name here held; one only here sent (R20.22)."""
    files = {**SONGS, "x/Twin.flac": song_file("twin"), "x/twin.flac": song_file("twin 2")}
    w = World(2, 27)
    w.found(0, files)
    w.empty(1, {A: song_file("a", title="Not Tidewater"), "Mine.flac": song_file("mine")})
    w.connect(0, 1)
    w.settle()
    r = w.copy(1).replica
    held = w.copy(1).plans[0].held
    assert {h.how for h in held} >= {"tags", "name"}
    assert r.shown().alone == () and "Mine.flac" in w.copy(0).disk.files
    assert any(c.reason == asides.LISTING for c in r.aside.changes.values())


def test_the_snapshots_odd_asks_and_parts_are_passed_by():
    w = two(28)
    r, conn = w.copy(0).replica, w.conns[0]
    lk = r.links[conn]
    assert not r.receive(conn, {"type": replica.ASK, "part": -1}, False).send
    assert r.receive(conn, {"type": replica.ASK, "part": 5}, False).send == {}
    lk.snap = None
    assert r.receive(conn, {"type": replica.ASK, "part": 1}, False).send == {}  # one part only
    assert not r.receive(conn, {"type": record.TYPE, "part": 0}, False).send  # not asked
    assert not r.receive(object(), {"type": "x"}, False).send  # no such connection
    r.want = replica.BACK  # wanting one itself: it gives none
    assert "none" in r.receive(conn, {"type": replica.ASK, "part": 0}, False).send[conn][0]
    r.want = ""
    lk.closed = True
    assert not r.pump().send.get(conn)


def test_a_snapshot_of_another_library_or_crossing_a_log_held_is_said_and_passed_by(caplog):
    w = two(29)
    r = w.copy(1).replica
    other = record.Snapshot("1" * 8 + "-1111-4111-8111-" + "1" * 12, r.log.own, {}, {})
    r.took(other)
    assert "another library" in caplog.text
    w.edit(0, A, year=1880)
    w.scan(0)
    w.settle()
    own0 = w.copy(0).replica.log.own
    crossing = record.Snapshot(replicas.LIBRARY, own0, {own0: (1, "f" * 64)}, {})
    r.took(crossing)
    assert "the snapshot:" in caplog.text


def test_a_second_behind_while_compared_back_in_asks_nothing_more():
    w = two(30)
    r, conn = w.copy(0).replica, w.conns[0]
    out = replica.Out()
    r._log_out(out, conn, r.links[conn], logs.Out(events=[logs.Behind("x", 5)] * 2))
    assert r.want == replica.BACK


def test_a_scan_when_another_sharer_syncs_the_folder_logs_nothing():
    w = two(31)
    r = w.copy(1).replica
    r.theirs = True
    w.edit(1, A, year=1900)
    n = r.log.highest(r.log.own)
    w.scan(1)
    assert r.log.highest(r.log.own) == n and r.batch() is None


def test_a_scan_whose_own_log_is_cut_logs_nothing_and_says_so(caplog):
    """log.OwnLogCut: this copy holds less of its own log than it made."""
    w = two(32)
    r = w.copy(1).replica
    r.log.applied[r.log.own] = r.log.highest(r.log.own) + 5
    w.edit(1, A, year=1890)
    w.scan(1)
    assert "wasn't logged whole" in caplog.text
    assert not r.allow(names.WINDOWS_NTFS).batch
    assert "wasn't logged" in caplog.text


def test_recovery_before_any_record_and_an_allow_that_cant_be_kept():
    w = World(2, 33)
    c = w._make(1, {}, False)
    assert c.replica.recover(apply.batch_doc([], c.computer, 0), c.disk.look)
    c.keeper.fail.add("keep")
    assert not c.replica.allow(names.WINDOWS_NTFS).batch


def test_a_large_entry_goes_in_data_frames():
    """A8.10: an entry past a message streamed and checked by its fingerprint."""
    w = two(35)
    lines = [[f"Songs/{i:05}-{'x' * 80}.flac", "a" * 64] for i in range(9000)]
    w.value(0, "playlist", {"path": "Big.m3u8", "lines": lines})
    w.settle()
    assert len(w.copy(1).values[merge.LIST, "Big.m3u8"]) == 9000


def test_a_fill_waits_for_the_entries_its_sender_had_applied():
    """record.caught_up: planned only once applied as far as the snapshot's sender had."""
    w = two(36)
    w.edit(0, A, year=1860)
    w.scan(0)
    w.settle()
    r = w.copy(1).replica
    r.save_base = lambda b: False
    own0 = w.copy(0).replica.log.own
    ahead = record.Snapshot(replicas.LIBRARY, own0, {}, {}, upto={own0: (9, "f" * 64)})
    r.took(ahead)
    assert r.batch() is None and r.filling is ahead


def test_a_batch_run_without_a_reader_keeps_the_runs_rows():
    w = two(37)
    w.edit(0, A, year=1870)
    w.scan(0)
    w.step(10_000)
    r = w.copy(1).replica
    r.due, r.planned_sign = True, None  # planned again, whatever changed
    job = r.batch()
    done = job.run(w.copy(1).disk)
    assert done.rows == {}
    w._take(1, r.ran(job, done))
    assert r.record.rows[A].fields["year"] == 1870


@pytest.mark.slow
def test_a_snapshot_past_a_message_goes_part_by_part_each_asked_in_turn():
    """A8.10: the receiver asks each part once the one before came, so little waits to go."""
    w = World(2, 38)
    w.found(0, SONGS)
    big = {
        f"Many/{i:05} {'y' * 120}.flac": Row(
            f"Many/{i:05} {'y' * 120}.flac", 9, "a" * 64, f"{i:064x}", "b" * 64, {"title": "x" * 40}
        )
        for i in range(9000)
    }
    w.copy(0).replica.base = replica.Base(replica.library_of(big))
    w.empty(1)
    w.connect(0, 1)
    for _ in range(200):
        w.step(50)
        if w.copy(1).replica.base is not None:
            break
    assert len(w.copy(1).replica.base.library.files) == 9000


def test_a_snapshot_that_cant_be_made_or_a_part_that_isnt_one_is_said(caplog):
    w = two(39)
    r0, r1, conn = w.copy(0).replica, w.copy(1).replica, w.conns[0]
    huge = {"x.flac": Row("x.flac", 1, "a" * 64, "c" * 64, "b" * 64, {"title": "z" * (2 << 20)})}
    r0.base = replica.Base(replica.library_of(huge))
    assert "none" in r0.receive(conn, {"type": replica.ASK, "part": 0}, False).send[conn][0]
    assert "couldn't be made" in caplog.text
    r1.want = replica.BACK
    r1.links[conn].gather = record.Assembler()
    out = r1.receive(conn, {"type": record.TYPE, "part": 3, "parts": 2}, False)
    assert "refused" in caplog.text and r1.links[conn].gather is None and not out.send


def test_an_edit_made_here_meanwhile_stops_the_batch_for_a_scan_and_is_logged():
    """A8.13: a file changed must still be what the record says; else a scan first, and the
    edit made here is logged, never written over."""
    w = two(40)
    w.edit(1, A, title="Here")  # on Laptop's disk, its scan not yet run
    w.edit(0, A, year=1850)
    w.scan(0)
    w.settle()
    assert w.disk(0) == w.disk(1)
    assert w.disk(1)[A][1] == {"title": "Here", "year": 1850}


def test_what_a_run_couldnt_write_or_read_back_and_a_fill_plans_taker_failing(caplog):
    w = World(2, 41)
    w.found(0, SONGS)
    c = w.empty(1)

    def failing(plan):
        raise RuntimeError("the comparison isn't there")

    c.replica.on_plan = failing
    w.connect(0, 1)
    w.settle()
    assert "couldn't be handed on" in caplog.text
    r = c.replica
    w.value(0, "settings", {"setting": "q.r", "value": 1})
    w.step(10_000)
    r.due = True
    job = dataclasses.replace(r.batch(), values={(merge.SETTING, "q.r"): 1})

    def write(scope, key, value):
        raise OSError("read-only")

    done = job.run(c.disk, write, lambda p: None)
    assert "read-only" in caplog.text and not done.values
    gone = replica.Done(done.ran, {}, {A: None})
    w._take(1, r.ran(job, gone))
    assert A not in r.record.rows


def test_the_values_this_copys_own_saves_put_in_its_stores():
    """Its stores hold them whatever lands, until a batch writes another."""
    w = two(42)
    r = w.copy(0).replica
    me = w.copy(0).computer

    def entry(kind, changes, n_time=0):
        e = r.log.make(me, w.clock.ms + replicas.T0_MS, kind, "v", changes)
        assert r._kept(e)
        return e

    es = [
        entry("settings", [{"setting": "a.b", "value": 1}, "not a change", {"setting": 3}]),
        entry("playlist", [{"path": "L.m3u8", "lines": []}, {"path": 4}]),
        entry("tags", [{"path": A, "hash": SONGS[A].hash, "fields": {"year": 1}}]),
    ]
    got, last = replica.own_values(es, r.log.own, 0)
    assert got == {(merge.SETTING, "a.b"): 1, (merge.LIST, "L.m3u8"): []}
    assert last == es[-1].n
    assert replica.own_values(es, r.log.own, last) == ({}, last)
    assert replica.own_values(es, "another", 0) == ({}, 0)


def test_a_batch_whose_files_keep_nothing_undo_could_put_back_writes_no_history(monkeypatch):
    w = two(43)
    before = list(w.copy(1).history)
    monkeypatch.setattr(replica.journal, "received_entry", lambda *a: None)
    w.edit(0, A, year=1840)
    w.scan(0)
    w.settle()
    assert w.copy(1).history == before and "From Desktop" in w.copy(1).replica.shown().last


def test_a_value_written_into_a_file_has_that_file_read_again():
    w = two(44)
    r = w.copy(1).replica
    w.value(0, "playlist", {"path": "L.m3u8", "lines": []})
    w.step(10_000)
    r.due = True
    job = dataclasses.replace(r.batch(), values={(merge.LIST, "L.m3u8"): []})
    done = job.run(w.copy(1).disk, lambda scope, key, value: [key], lambda p: None)
    assert done.rows == {"L.m3u8": None} and done.values


def test_a_listing_kept_after_its_entries_were_dropped_closes_when_a_choice_of_it_lands():
    """A listing kept once its entries were dropped (stable, its values nowhere else) stays until
    a choice of it lands; then every copy's replica closes it (`listings.closed`, A8.11)."""
    from musikata_core.sync import listings

    w = two(6)
    hash_ = SONGS[A].hash
    gone = [
        ("0" * 8 + "-1111-4000-8000-000000000009", 1),
        ("0" * 8 + "-1111-4000-8000-00000000000a", 1),
    ]
    rows = tuple(
        listings.Row(year, ("pc",), (ref,), None, ((A, hash_),), year == 2020)
        for year, ref in ((2020, gone[0]), (2019, gone[1]))
    )
    x = listings.Listing(listings.listing_id("year", None, gone), "year", rows, ((A, hash_),))
    for i in (0, 1):
        w.copy(i).replica.kept = (x,)
    w.edit(0, B, year=1)  # a batch with no choice: kept
    w.scan(0)
    w.settle()
    assert all(w.copy(i).replica.kept == (x,) for i in (0, 1))
    c, r = w.copy(1), w.copy(1).replica
    e = r.log.make(c.computer, w.clock.ms + replicas.T0_MS, logs.SETTLE, "a choice",
                   [listings.settle_change(x, 2020)])  # fmt: skip
    assert r._kept(e)  # logged as its save would, and sent
    w._take(1, r.pump())
    r.due = True
    w.settle()
    assert all(w.copy(i).replica.kept == () for i in (0, 1))


# ---------- dropping entries (A8.10, decision 3 of Dec 12)


def _held(w, i):
    """What copy `i` keeps of each log: its first entry still held and its highest."""
    r = w.copy(i).replica
    return {k: (c.base, c.highest) for k, c in r.log.chains.items()}


def _files(w, i):
    return sorted(k for k in w.copy(i).keeper.entries)


@pytest.mark.parametrize("n", [2, 3])
def test_entries_every_copy_applied_are_dropped_and_the_base_moves_over_them(n):
    """A8.10's drop rule wired: once every member has applied an entry (and this copy applied
    what each then had), it is dropped on each copy, its file gone, and the merge base (base.json)
    holds what it changed; the log carries on past it, and a member that hasn't applied the
    latest keeps it from being dropped."""
    w = World(n, 50 + n)
    w.found(0, SONGS)
    for i in range(1, n):
        w.empty(i)
    w.connect_all()
    w.settle()
    w.edit(1, A, year=2001)
    w.scan(1)
    w.edit(0, B, title="Neap Tide")
    w.scan(0)
    w.settle()
    w.drop()
    w.settle()
    w.drop()  # each copy's witnesses of the others' last `have`
    for i in range(n):
        r = w.copy(i).replica
        assert all(base == top for base, top in _held(w, i).values()), i
        assert _files(w, i) == [], i
        assert r.base is w.copy(i).saved["base"]  # base.json written
        assert r.base.library.files[A].fields["year"] == 2001
        assert r.base.library.files[B].fields["title"] == "Neap Tide"
        assert {k: p for k, (p, _) in r.base.seen.items()} == {
            k: t for k, (_, t) in _held(w, i).items()
        }
    # the log carries on past the base
    w.edit(n - 1, C, year=1999)
    w.scan(n - 1)
    w.settle()
    assert all(w.disk(i) == w.disk(0) for i in range(n)) and w.disk(0)[C][1]["year"] == 1999
    if n == 3:  # a member away: what it hasn't applied stays
        for conn in [c for c in w.conns if c.open and 2 in (c.a, c.b)]:
            w.cut(conn)
        w.edit(0, A, year=2002)
        w.scan(0)
        w.settle()
        w.drop()
        assert any(base < top for base, top in _held(w, 0).values())
        w.connect_all()
        w.settle()
        w.drop()
        w.settle()
        w.drop()
        assert all(base == top for base, top in _held(w, 0).values())
        assert w.disk(2)[A][1]["year"] == 2002
    assert all(w.disk(i) == w.disk(0) for i in range(n))


def test_a_newcomer_fills_from_a_base_moved_forward():
    """After a drop the snapshot is the moved base, its positions past the dropped entries: a
    folder joining then fills to the same library."""
    w = World(3, 60)
    w.found(0, SONGS)
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    w.copy(0).replica.members = lambda: [replicas.computer_id(1)]  # 2 not paired yet
    w.copy(1).replica.members = lambda: [replicas.computer_id(0)]
    w.edit(0, A, year=1977)
    w.scan(0)
    w.settle()
    w.drop()
    w.settle()
    w.drop()
    assert _files(w, 0) == [] and w.copy(0).replica.base.library.files[A].fields["year"] == 1977
    w.empty(2)
    w.connect_all()
    w.settle()
    assert w.disk(2) == w.disk(0)


def test_a_member_away_a_year_is_compared_back_in():
    """The year rule: entries stored here a year ago that a member holds are dropped though a
    member away hasn't applied them; that member is then too far behind (its line says so) and
    is compared back in from the moved base: what agrees stays, and the song that changed while
    it was away is held for the comparison (#180's), never written over."""
    w = World(3, 61)
    w.found(0, SONGS)
    w.empty(1)
    w.empty(2)
    w.connect_all()
    w.settle()
    for conn in [c for c in w.conns if c.open and 2 in (c.a, c.b)]:
        w.cut(conn)
    w.edit(0, A, year=1988)
    w.scan(0)
    w.settle()
    w.drop()
    assert any(base < top for base, top in _held(w, 0).values())  # not stable: 2 is away
    w.clock.ms += logs.YEAR_MS + logs.DAY_MS
    w.drop()
    assert all(base == top for base, top in _held(w, 0).values())  # the year rule
    far = []
    w.connect(0, 2)
    for _ in range(2000):
        w.step(1)
        far += [x.far for x in w.copy(0).replica.shown().lines if x.computer == w.copy(2).computer]
    w.connect_all()
    w.settle()
    assert any(far)
    plan = w.copy(2).plans[-1]
    assert plan.back_in and [h.mine.path for h in plan.held] == [A]
    assert {r.path for r, _ in plan.agree} == {B, C} and not plan.fetch
    assert "year" not in w.disk(2)[A][1]  # held, not written over
    assert {p: v for p, v in w.disk(2).items() if p != A} == {
        p: v for p, v in w.disk(0).items() if p != A
    }


@pytest.mark.parametrize("at", ["crash marks", "drop"])
def test_a_crash_mid_drop_lands_nothing_twice_and_the_next_drop_finishes_it(at):
    """Crash-safe: base.json is written before the log's marks and files. A crash after it
    (before the marks, or between the marks and the files) leaves entries the base holds: at the
    next start none lands again, and the next drop takes their files."""
    w = two(62)
    w.edit(1, A, year=2003)
    w.scan(1)
    w.settle()
    w.drop(1)
    w.settle()
    c = w.copy(0)
    c.keeper.fail.add(at)
    w.drop(0)  # the crash, then the start again
    c.keeper.fail.discard(at)
    assert w.crashes == 1
    r = c.replica
    assert r.base.library.files[A].fields["year"] == 2003  # base.json moved
    floor = {k: p for k, (p, _) in r.base.seen.items()}
    landed = r.applied_entries(r.ready())
    assert all(e.n > floor.get(e.log, 0) for e in landed)  # nothing at or below the base again
    assert _files(w, 0)  # their files still here
    w.drop(0)
    assert all(n > floor.get(k, 0) for k, n in _files(w, 0))
    assert {k: b for k, (b, _) in _held(w, 0).items()} == {k: floor.get(k, 0) for k in floor}
    w.edit(0, B, year=1966)
    w.scan(0)
    w.connect_all()  # the start dropped its connections
    w.settle()
    assert w.disk(1) == w.disk(0) and w.disk(1)[B][1]["year"] == 1966


def test_the_drop_waits_on_a_batch_a_snapshot_and_no_members_and_on_base_json():
    w = two(63)
    r = w.copy(0).replica
    r.members = lambda: []
    assert r.drop() == replica.Out()
    r.members = lambda: [replicas.computer_id(1)]
    r.busy = True
    assert r.drop() == replica.Out()
    r.busy = False
    w.edit(1, A, year=2004)
    w.scan(1)
    w.settle()
    w.drop(1)
    w.settle()
    r.save_base = lambda b: False
    before = _held(w, 0)
    r.drop()
    assert _held(w, 0) == before  # base.json not written: nothing dropped


def test_what_is_dropped_holds_everything_its_entries_had_seen():
    """`closed`: an entry the year rule would drop whose past (an entry of another log it had
    seen) isn't dropped waits for it, and so does each after it in its log; and an entry kept
    made apart from one that would drop holds that one back (a trash folded into the base
    would lose to no edit made apart from it)."""

    class E:
        def __init__(self, seen):
            self.seen = seen

    seen = {("a", 1): {}, ("a", 2): {"b": 1}, ("a", 3): {}, ("b", 1): {"a": 1}}
    entry = lambda k, n: E(seen[k, n])  # noqa: E731
    assert replica.closed({"a": 3}, {}, entry) == {"a": 1}
    assert replica.closed({"a": 3, "b": 1}, {}, entry) == {"a": 3, "b": 1}
    assert replica.closed({"a": 3}, {"b": 1}, entry) == {"a": 3}  # b's 1 in the base already
    assert replica.closed({"a": 1}, {"a": 1}, entry) == {}
    # an entry kept that hadn't seen what would drop (made apart from it) holds it back
    seen[("b", 2)] = {"a": 1}
    assert replica.closed({"a": 3, "b": 1}, {}, entry, {"a": 3, "b": 2}) == {
        "a": 1
    }  # a 3 apart from b 1
    seen[("b", 2)] = {"a": 3}
    assert replica.closed({"a": 3, "b": 1}, {}, entry, {"a": 3, "b": 2}) == {"a": 3, "b": 1}


# ---------- the S9 review's findings (Dec 12)


def test_a_value_saved_while_a_batch_writes_an_older_one_is_written_again():
    """H3: a setting saved here while a batch carrying an older value of it runs (the engine
    plans under the lock and runs without it): the store ends with the value that landed."""
    w = World(2, 3)
    w.found(0, {"a.flac": song_file("a")})
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    key = "tags.history_days"
    w.value(0, "settings", {"setting": key, "value": 5})
    while w._deliver():
        pass
    c1 = w.copy(1)
    job = c1.replica.batch()
    assert dict(job.values) == {(merge.SETTING, key): 5}
    w.clock.ms += 1000
    w.value(1, "settings", {"setting": key, "value": 9})  # saved while the batch runs
    done = job.run(c1.disk, lambda s, k, v: replicas._write(c1, s, k, v), c1.disk.look)
    w._take(1, c1.replica.ran(job, done))
    w.settle()
    w.heal()
    for i in (0, 1):
        c = w.copy(i)
        assert c.replica.outcome.library.values[merge.SETTING, key] == 9
        assert c.values[merge.SETTING, key] == 9, i


def _newcomer_with_its_own(seed=1):
    """A founder and a newcomer whose folder holds songs of its own: the same audio as the
    founder's a.flac with its own tags, another file at b.flac, c's audio at another place, and
    a file only it holds."""
    w = World(2, seed)
    a = song_file("a", title="founder's")
    w.found(0, {"a.flac": a, "b.flac": song_file("b"), "c.flac": song_file("c", title="C")})
    mine_a = dataclasses.replace(a, fields={"title": "newcomer's"}, sha256="1" * 64)
    w.empty(1, {"a.flac": mine_a, "b.flac": song_file("other b", title="newcomer's b"),
                "elsewhere/c.flac": song_file("c", title="C"),
                "own.flac": song_file("own")})  # fmt: skip
    return w


def _until_taken(w):
    w.connect(0, 1)
    c = w.copy(1)
    for _ in range(10_000):
        if c.replica.filling is not None:
            break
        w._deliver()
    assert c.replica.filling is not None and c.saved["base"].fill is not None


@pytest.mark.parametrize("restart", [False, True])
def test_a_newcomer_restarting_mid_fill_still_has_its_folder_compared(restart):
    """H1: base.json keeps the fill under way (its sender's positions), so a newcomer that
    stops between taking the snapshot and the fill's plan still plans it at its next start:
    nothing of its own is written over or moved, the plan goes to the comparison."""
    w = _newcomer_with_its_own()
    _until_taken(w)
    if restart:
        w.restart(1)
        w.scan(1)
        w.connect(0, 1)
    w.settle()
    w.heal()
    c = w.copy(1)
    assert len(c.plans) == 1 and {h.mine.path for h in c.plans[0].held} >= {"a.flac", "b.flac"}
    titles = {p: v[1].get("title") for p, v in w.disk(1).items()}
    assert titles["a.flac"] == "newcomer's" and "elsewhere/c.flac" in titles
    assert c.saved["base"].fill is None and c.replica.shown().snapshot == ""


def test_a_fill_whose_plan_isnt_marked_done_is_planned_again_at_start():
    """H1's second case: the holds are kept before the record, and the fill is marked done in
    base.json last: a start between plans it again, to the same holds."""
    w = _newcomer_with_its_own(2)
    _until_taken(w)
    c = w.copy(1)
    kept = c.replica.save_base
    c.replica.save_base = lambda b: b.fill is not None and kept(b)  # the last write lost
    w.settle()
    first = sorted(c.replica.aside.changes)
    assert first and c.saved["base"].fill is not None
    w.restart(1)
    c.replica.save_base = kept
    w.scan(1)
    w.connect(0, 1)
    w.settle()
    assert len(c.plans) == 2 and sorted(c.replica.aside.changes) == first
    assert c.saved["base"].fill is None


def test_a_file_renamed_beside_another_holds_the_drop_until_it_takes_its_name_back():
    """Two files moved apart to one path: the later is renamed with its computer's name (A8.11),
    and the entries that renamed it stay (nothing is dropped) while it has that name, as only
    they say it takes the plain name back once the other goes; then the drop goes on."""
    w = two(64)
    w.move(0, A, "Moved/x.flac")
    w.move(1, B, "Moved/x.flac")
    w.scan(0)
    w.scan(1)
    w.settle()
    assert any("(" in p for p in w.disk(0))  # one renamed
    w.drop()
    w.settle()
    w.drop()
    assert all(base < top for base, top in _held(w, 0).values() if top)
    w.to_trash(0, "Moved/x.flac")
    w.settle()
    assert "Moved/x.flac" in w.disk(0) and w.disk(0) == w.disk(1)  # the plain name back
    w.drop()
    w.settle()
    w.drop()
    assert all(base == top for base, top in _held(w, 0).values())
    w.edit(1, C, year=1950)
    w.scan(1)
    w.settle()
    assert w.disk(0) == w.disk(1)


def test_a_run_stopped_for_a_scan_at_a_file_the_scan_doesnt_read_sets_it_aside_and_goes_on():
    """H2: a newcomer keeps a folder of its own out of its library (.musikataignore) holding a
    file at a name the library places: the run stops for a scan there, the scan logs nothing,
    and the next run, told the scan looked there, sets that song aside; the rest arrive, and a
    later edit too."""
    w = World(2, 2)
    files = {"Live/1.flac": song_file("live 1"), "Z/9.flac": song_file("z")}
    w.found(0, {**files, **{f"B/{i}.flac": song_file(f"b{i}") for i in range(3)}})
    w.empty(1, {"Live/1.flac": song_file("Laptop's own live take")})
    w.copy(1).ignored.add("Live")
    w.scan(1)
    w.connect(0, 1)
    w.settle()
    c = w.copy(1)
    assert "Z/9.flac" in c.disk.files and len(c.replica.aside.changes) == 1
    assert c.disk.files["Live/1.flac"].hash == song_file("Laptop's own live take").hash
    w.edit(0, "B/0.flac", year=1999)
    w.scan(0)
    w.settle()
    assert c.disk.files["B/0.flac"].fields["year"] == 1999


def test_an_excluded_folder_is_left_out_everywhere_and_never_logged_missing():
    """H2, M1 (decided Dec 12): an exclusion travels to every copy; what the library holds under
    the folder is neither placed nor trashed anywhere, the scans that then pass the folder by log
    nothing of it, and sync goes on past it."""
    w = World(2, 4)
    w.found(0, {"Live/1.flac": song_file("live 1"), "Live/2.flac": song_file("live 2"),
                "B/0.flac": song_file("b0")})  # fmt: skip
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    w.value(0, "exclude", {"path": "Live"})  # Desktop's Ignore this folder
    w.settle()
    w.scan(1)
    w.add(1, "Zed/new.flac", song_file("new"))
    w.add(1, "A first/new.flac", song_file("new first"))
    w.scan(1)
    w.edit(0, "B/0.flac", year=1999)
    w.scan(0)
    w.settle()
    for i in (0, 1):
        c = w.copy(i)
        assert c.ignored == {"Live"} and {"Live/1.flac", "Live/2.flac"} <= set(c.disk.files)
        assert {"Zed/new.flac", "A first/new.flac"} <= set(c.disk.files)
        assert c.disk.files["B/0.flac"].fields["year"] == 1999
        assert c.replica.shown().stopped == "" and not c.disk.trashed
        kinds = {logs.read(d).kind for (k, _), d in c.keeper.entries.items()}
        assert logs.MISSING not in kinds


@pytest.mark.parametrize("n", [2, 3])
def test_a_playlists_list_landing_rewrites_its_file_and_nothing_puts_the_old_one_back(n):
    """M2: an ordinary playlist's list lands as its store writes it (the file rewritten, other
    bytes); the library still names the file by its first bytes, but a playlist its list or rule
    keeps is the same file at its path, so no copy plans its old bytes back, none is set aside
    and nothing stays to fetch, a copy away and back (n = 3) included."""
    plain = merge.File(replicas.digest("mix v1"), 100, None, {}, None, 0)
    w = World(n, 5)
    w.found(0, {"a.flac": song_file("a"), "Mix.m3u8": plain})
    for i in range(1, n):
        w.empty(i)
    w.connect_all()
    w.settle()
    if n == 3:
        for conn in [c for c in w.conns if c.open and 2 in (c.a, c.b)]:
            w.cut(conn)
    lines = [["a.flac", song_file("a").hash]]
    c0 = w.copy(0)  # Desktop's own edit: the file rewritten, its row brought up with its list
    replicas._write(c0, merge.LIST, "Mix.m3u8", lines)  # (the journal's `rows_after`), logged
    row = dataclasses.replace(c0.disk.look("Mix.m3u8"), lines=tuple(map(tuple, lines)))
    r0 = c0.replica
    r0.keep_record(dataclasses.replace(r0.record, rows={**r0.record.rows, "Mix.m3u8": row}))
    w.value(0, "playlist", {"path": "Mix.m3u8", "lines": lines})
    w.settle()
    w.heal()
    for i in range(n):
        c = w.copy(i)
        s = c.replica.shown()
        assert (s.files_left, s.waiting, len(c.replica.aside.changes)) == (0, 0, 0), i
        assert c.values[merge.LIST, "Mix.m3u8"] == lines
        assert not any(st.dest == "Mix.m3u8" for st in c.replica.plan.steps), i


def test_a_run_that_raises_leaves_nothing_stuck_and_the_next_scan_plans_again():
    """M3: a batch whose run raised (a store refusing a value of a newer shape, a bug) clears
    `busy`, says why, and the next scan plans it again; a value writer raising is a value not
    written (tried next batch), never a run that raises."""
    w = two(70)
    r = w.copy(1).replica
    w.value(0, "settings", {"setting": "tags.history_days", "value": 3})
    while w._deliver():
        pass
    job = r.batch()
    assert job is not None and r.busy and r.batch() is None

    def refusing(scope, key, value):
        raise TypeError("set_root() got multiple values for argument 'root'")

    done = job.run(w.copy(1).disk, refusing, w.copy(1).disk.look)
    assert dict(done.values) == {}
    r.failed(job)
    assert not r.busy and r.shown().stopped == replica.RAISED and r.batch() is None
    w.scan(1)
    assert r.batch() is not None


@pytest.mark.parametrize(
    "path, row, there, why",
    [
        ("Mix.m3u8", Row("Mix.m3u8", 3, None, "a" * 64), Row("Mix.m3u8", 3, None, "a" * 64), ""),
        ("Mix.m3u8", None, None, ""),  # nothing there yet: made
        ("Mix.M3U", Row("Mix.M3U", 3, None, "a" * 64), Row("Mix.M3U", 3, None, "a" * 64), ""),
        ("a.flac", Row("a.flac", 3, "h" * 64, None), Row("a.flac", 3, "h" * 64, None),
         "not a playlist's name"),
        ("x.m3u8", Row("x.m3u8", 3, "h" * 64, None), None, "a song is there"),
        ("Mix.m3u8", Row("Mix.m3u8", 3, None, "a" * 64), Row("Mix.m3u8", 4, None, "b" * 64),
         replica.CHANGED),
        ("Mix.m3u8", None, Row("Mix.m3u8", 4, None, "b" * 64), replica.CHANGED),
        ("Mix.m3u8", Row("Mix.m3u8", 3, None, "a" * 64), None, replica.CHANGED),
    ],
)  # fmt: skip
def test_a_playlists_list_or_rule_is_written_only_over_the_playlist_the_record_holds(
    path, row, there, why
):
    """L4 and H3 of the S9 review: never over a song, nor over a playlist changed outside since
    the record (the scan logs that first, so none of its lines is lost unseen)."""
    assert replica.playlist_unfit(path, row, lambda p: there) == why


def test_a_save_between_a_batchs_run_and_its_end_keeps_the_saves_row():
    """L1: the batch read a file again after its step; a save here wrote it before the batch's
    end reached the sync thread: the record keeps the save's row, so the next scan logs nothing
    of it again."""
    w = World(2, 4)
    w.found(0, {"a.flac": song_file("a", title="T")})
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    w.edit(0, "a.flac", year=1999)
    w.scan(0)
    while w._deliver():
        pass
    c1 = w.copy(1)
    r = c1.replica
    job = r.batch()
    done = job.run(c1.disk, lambda s, k, v: [], c1.disk.look)
    w.edit(1, "a.flac", title="Saved here")  # the journal, under the lock
    saved = dataclasses.replace(c1.disk.look("a.flac"), nonsound=r.record.rows["a.flac"].nonsound)
    r.keep_record(dataclasses.replace(r.record, rows={**r.record.rows, "a.flac": saved}))
    w._take(1, r.ran(job, done))
    assert r.record.rows["a.flac"].fields["title"] == "Saved here"
    n = r.log.highest(r.log.own)
    w.scan(1)
    assert r.log.highest(r.log.own) == n


def test_a_record_that_cant_be_written_keeps_batch_json_and_holds_the_batches():
    """M5: record.json not written when a batch ends: batch.json stays (so a start takes the
    batch's changes as sync's, never logging them as this computer's), no batch is made, and
    once the record is written batch.json goes and the batches go on."""
    w = World(2, 1)
    w.found(0, {"a.flac": song_file("a")})
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    w.edit(0, "a.flac", year=1991)
    w.scan(0)
    while w._deliver():
        pass
    c1 = w.copy(1)
    r = c1.replica
    full = [True]
    kept = r.save_record_
    r.save_record_ = lambda rec: not full[0] and kept(rec)
    job = r.batch()
    w._take(1, r.ran(job, job.run(c1.disk, lambda s, k, v: [], c1.disk.look)))
    assert c1.disk.batch is not None and r.unwritten  # batch.json kept
    w.restart(1)  # a start then: the batch's change is sync's, logged by nobody
    r = c1.replica
    r.save_record_ = lambda rec: not full[0] and kept(rec)
    w.scan(1)
    assert all(logs.read(d).kind != logs.TAGS for (k, _), d in c1.keeper.entries.items()
               if k == r.log.own)  # fmt: skip
    w.edit(0, "a.flac", year=1992)
    w.scan(0)
    w.connect(0, 1)
    w.settle()
    assert c1.disk.files["a.flac"].fields["year"] == 1991 and r.batch() is None  # held
    full[0] = False
    r.due = True
    w.settle()
    assert c1.disk.files["a.flac"].fields["year"] == 1992 and c1.disk.batch is None


def test_a_founder_that_lost_its_base_is_compared_back_in_from_a_members():
    """M4 (decided Dec 12): a founder with its record and no base.json asks a member for a
    snapshot, compared back in, and syncs again."""
    w = two(71)
    c0 = w.copy(0)
    del c0.saved["base"]
    w.restart(0)
    assert c0.replica.want == replica.BACK
    w.scan(0)
    w.connect(0, 1)
    w.settle()
    assert c0.replica.base is not None and c0.replica.want == ""
    w.edit(0, A, year=1990)
    w.scan(0)
    w.settle()
    assert w.disk(1)[A][1]["year"] == 1990


def test_a_founder_that_lost_its_base_with_no_member_holding_one_makes_it_again():
    """M4 (decided Dec 12): no member has a base either (they wait for their fill): past
    REBASE_S the founder's folder is the base again, and the newcomer fills from it."""
    w = World(2, 72)
    c0 = w.found(0, {"a.flac": song_file("a")})
    del c0.saved["base"]
    w.restart(0)
    w.scan(0)
    w.empty(1)
    w.connect(0, 1)
    start = w.clock.ms
    for _ in range(3000):
        w.step(1)
    assert c0.replica.base is None and w.copy(1).replica.want == replica.FILL
    w.settle()  # its clock moved on to each deadline, REBASE_S among them
    assert w.clock.ms - start >= replica.REBASE_S * 1000
    assert c0.replica.base is not None and w.disk(1) == w.disk(0)


def test_a_snapshot_giver_silent_past_its_time_has_another_copy_asked():
    """M6: the part asked must come within PART_S; a giver that never answers is passed by and
    another copy asked, so the newcomer fills."""
    w = World(3, 73)
    w.found(0, {"a.flac": song_file("a")})
    w.empty(1)
    w.connect(0, 1)
    w.settle()
    c2 = w.empty(2)
    silent = replicas.Conn(0, 2, open=False)  # asked first; its frames go nowhere
    out = c2.replica.connect(silent, w.copy(0).computer)
    assert any(isinstance(m, dict) and m.get("type") == "snapshot" for m in out.send[silent])
    w.connect(1, 2)
    w.clock.ms += round(replica.PART_S * 1000) + 1
    w._take(2, c2.replica.pump())
    w.settle()
    assert c2.replica.want == "" and c2.replica.base is not None  # taken from the other
    w._take(2, c2.replica.closed(silent))  # the silent one's connection ends in time
    w.settle()
    assert w.disk(2) == w.disk(0)


def test_a_snapshot_past_any_librarys_size_is_refused():
    """M6: a snapshot declaring parts past MAX_PARTS, or holding files past MAX_ROWS, is refused
    whole, never gathered for good."""
    head = {"type": "record", "format": 1, "id": "0" * 64, "seen": {}, "upto": {},
            "library": "11111111-1111-4111-8111-111111111111",
            "log": "22222222-2222-4222-8222-222222222222"}  # fmt: skip
    with pytest.raises(record.RecordError, match="parts"):
        record.Assembler().feed(head | {"part": 0, "parts": 2**62, "songs": []})
    a = record.Assembler()
    songs = [{"path": f"{i}.flac", "size": 1, "sha256": f"{i:064x}"} for i in range(3)]
    with pytest.raises(record.RecordError, match="more than 2 files"), \
            pytest.MonkeyPatch.context() as mp:  # fmt: skip
        mp.setattr(record, "MAX_ROWS", 2)
        a.feed(head | {"part": 0, "parts": 1, "songs": songs})


def test_a_snapshot_is_made_once_per_base_and_let_go_of_once_sent():
    """M6: asks of part 0 again (a fill begun anew, another copy) reuse the snapshot made for
    this base; its parts are let go of once the last is sent."""
    w = two(74)
    r = w.copy(0).replica
    first = r._snapshot()
    assert first is not None and r._snapshot() is first
    w.empty(1)  # another fill of the same base, through the network
    w.connect(0, 1)
    w.settle()
    assert r.snap_made is None


def test_the_events_and_the_entries_read_are_kept_bounded():
    """L3: the replica keeps its latest events only, and entries parsed while few."""
    w = two(75)
    r = w.copy(1).replica
    for i in range(replica.EVENTS + 5):
        r.events.append(("x", i))
    assert len(r.events) == replica.EVENTS
    r.parsed = {("x", i): None for i in range(replica.PARSED)}
    w.edit(0, A, year=1)
    w.scan(0)
    w.settle()
    assert len(r.parsed) < replica.PARSED


def test_a_batch_with_nothing_new_makes_no_plan_and_a_saves_record_waits(monkeypatch):
    """M7: after a batch that left nothing undone, a batch due with nothing landed and nothing
    else a plan reads changed (an entry stored that can't be applied yet, a pump) makes no plan;
    a save's record is written with the next batch, not at once; anything new is planned."""
    w = two(76)
    c1 = w.copy(1)
    r = c1.replica
    planned = []
    real = apply.plan
    monkeypatch.setattr(apply, "plan", lambda *a, **k: planned.append(1) or real(*a, **k))
    r.due = True
    w.settle()  # what the fill's last fetch made due, planned
    planned.clear()
    r.due = True
    assert r.batch() is None and planned == []
    writes = []
    r.save_record_ = lambda rec: writes.append(rec) or True
    r.keep_record(r.record, defer=True)
    assert writes == [] and r.unwritten
    r.due = True
    job = r.batch()  # the record written first
    assert len(writes) == 1 and not r.unwritten
    if job is not None:
        w._take(1, r.ran(job, job.run(c1.disk, lambda s, k, v: [], c1.disk.look)))
    w.edit(0, A, year=1955)  # another copy's: planned
    w.scan(0)
    w.settle()
    assert planned and w.disk(1)[A][1]["year"] == 1955
    n = len(planned)
    w.to_trash(1, C)  # a save here lands too: planned (a merge rule may act on it here)
    w.settle()
    assert len(planned) > n


def _interleaved(w, i, rng):
    """Copy `i`'s batch planned, then a save, a value or an edit made on it (as the journal or
    the user does while the batch runs off the lock), then the batch run and ended."""
    c = w.copy(i)
    job = c.replica.batch()
    if job is None:
        return
    files = sorted(c.disk.files)
    what = rng.choice(["trash", "value", "edit", "none"])
    if what == "trash" and files:
        w.to_trash(i, rng.choice(files))
    elif what == "value":
        w.value(i, "settings", {"setting": "tags.history_days", "value": rng.randrange(1, 9)})
    elif what == "edit" and files:
        w.edit(i, rng.choice(files), year=rng.randrange(1990, 2000))
    c.disk.ops, c.disk.crash_at = 0, None
    done = job.run(c.disk, lambda s, k, v, c=c: replicas._write(c, s, k, v), c.disk.look)
    w._take(i, c.replica.ran(job, done))
    if what == "edit":
        w.scan(i)  # one job at a time: the scan after the batch


@pytest.mark.slow
@settings(deadline=None)
@given(st.integers(0, 2**32 - 1), st.integers(10, 40), st.booleans())
@example(285, 40, True)  # the drop over a trash still to make (found by the S9 review's driver)
@example(3215, 40, True)  # the drop over a file renamed beside another
def test_any_scenario_with_restarts_saves_mid_batch_and_a_late_copy_converges(seed, ops, late):
    """The S9 review's driver (conv.py): beside `World.random`, a restart at any moment, a
    second connection to one copy, a save or an edit between a batch's plan and its run, and a
    copy that joins late (restarting mid-fill as it may); once healed, every copy's folder,
    values and stores are the same, and nothing was placed unchecked."""
    w = World(3, seed)
    w.found(0, {f"A/{i}.flac": song_file(f"s{i}", title=f"T{i}") for i in range(6)})
    w.empty(1)
    if not late:
        w.empty(2)
    w.connect_all()
    w.settle()
    rng = w.rng
    for _ in range(ops):
        live = [i for i, c in enumerate(w.copies) if c is not None]
        i = rng.choice(live)
        r = rng.random()
        if w.copies[2] is None and r < 0.15:
            w.empty(2)
            w.connect_all()
        elif r < 0.12:
            w.restart(i)
            w.scan(i)
        elif r < 0.2:
            others = [j for j in live if j != i]
            if others:
                w.connect(i, rng.choice(others))
        elif r < 0.45:
            _interleaved(w, i, rng)
        elif w.copies[2] is None:  # `random` takes every copy: until the late one, an edit
            files = sorted(w.copy(i).disk.files)
            if files:
                w.edit(i, rng.choice(files), year=rng.randrange(1990, 2000))
                w.scan(i)
        else:
            w.random(1)
        w.clock.ms += rng.randrange(1, 2000)
        w.step(rng.randrange(0, 30))
    if w.copies[2] is None:
        w.empty(2)
    w.heal()
    w.heal()
    assert w.disk(0) == w.disk(1) == w.disk(2)
    landed = [dict(w.copy(i).replica.outcome.library.values) for i in range(3)]
    assert landed[0] == landed[1] == landed[2]
    for i in range(3):
        assert {k: v for k, v in w.copy(i).values.items() if k in landed[i]} == landed[i]
        assert not w.copy(i).disk.unchecked


# ---------- the engine's follow-ups (24 of 32): planning with no lock, drops in bulk, a fill stuck


def test_a_batch_is_worked_out_from_what_it_began_with_and_a_save_meanwhile_is_the_next_ones():
    """M7 of the S9 review: `work` needs nothing of the copy's, so it holds no lock: a save made
    while it runs keeps its own row, and goes to the others, and a retry asked then stays."""
    w = two(81)
    w.edit(0, A, year=1871)
    w.scan(0)
    for _ in range(400):  # the edit's entry received; no batch made of it yet
        w._deliver()
    c = w.copy(1)
    begun = c.replica.begin()
    assert begun is not None and c.replica.busy and c.replica.begin() is None
    w.edit(1, B, year=1999)  # saved here meanwhile, through a scan as any change is
    rows = dict(c.replica.record.rows)
    rows[B] = c.disk.look(B)
    c.replica.keep_record(dataclasses.replace(c.replica.record, rows=rows))
    c.replica.retry = frozenset({("x", "y")})
    worked = begun.work()
    assert worked == begun.work()  # the same, whatever the copy holds now
    job = c.replica.planned(begun, worked)
    done = job.run(c.disk, look=c.disk.look)
    w._take(1, c.replica.ran(job, done))
    assert c.replica.record.rows[A].fields["year"] == 1871
    assert c.replica.record.rows[B].fields["year"] == 1999
    assert c.replica.retry == frozenset({("x", "y")})


def test_a_batch_that_raises_while_it_is_worked_out_is_planned_again(caplog):
    w = two(82)
    r = w.copy(0).replica
    r.due, r.planned_sign = True, None
    assert r.begin() is not None and r.busy
    r.failed(None)
    assert not r.busy and r.shown().stopped == replica.RAISED
    assert "being planned raised" in caplog.text


def test_a_drop_waits_for_as_many_entries_as_it_is_asked():
    """A drop lands and writes the base whole, so the engine asks for many at once, or any once an
    hour."""
    w = two(83)
    for year in (1861, 1862, 1863):
        w.edit(0, A, year=year)
        w.scan(0)
        w.settle()
    r = w.copy(0).replica
    own = r.log.own
    n = r.log.highest(own) - r.log.chain(own).base
    assert n >= 3 and r.drop(n + 1) == replica.Out() and r.log.chain(own).base == 0
    r.drop(n)
    assert r.log.chain(own).base == n


def stuck(w):
    """Copy 2 filling from a snapshot naming an entry of copy 0's that no copy holds."""
    r = w.copy(1).replica
    own = w.copy(0).replica.log.own
    base, seen = r.base.library, dict(r.base.seen)
    lost = {own: (r.log.highest(own) + 1, "f" * 64)}
    r.took(record.Snapshot(replicas.LIBRARY, own, seen, record.library_rows(base), upto=lost))
    assert r.filling is not None
    w._take(1, r.pump())
    return r


def test_a_fill_waiting_for_entries_no_copy_holds_asks_a_new_snapshot_and_ends(caplog):
    """The snapshot's giver had applied entries it then lost (its folder put back from a backup):
    the fill waited for good. After STUCK_S of holding all the others hold, it asks again."""
    w = two(84)
    r = stuck(w)
    start = w.clock.ms
    for _ in range(50):
        w.step(50)
    assert r.filling is not None and not r.want  # waiting still, its time not yet come
    w.settle()
    assert w.clock.ms - start >= replica.STUCK_S * 1000
    assert "a new snapshot is asked" in caplog.text
    assert r.filling is None and not r.want and w.disk(0) == w.disk(1)


def test_a_fill_is_not_stuck_while_another_copy_holds_more_or_none_is_connected():
    w = two(85)
    r = stuck(w)
    now = w.clock.monotonic()
    link = next(iter(r.links.values()))
    r._unstick(now)
    assert r.stuck_at == now + replica.STUCK_S and r.deadline() <= r.stuck_at
    own = w.copy(0).replica.log.own
    link.exchange.their = {**link.exchange.their, own: (99, "f" * 64)}  # more to come
    r._unstick(now + replica.STUCK_S)
    assert r.stuck_at is None and not r.want
    r.links.clear()
    r._unstick(now + replica.STUCK_S)
    assert r.stuck_at is None and not r.want  # nobody to ask


def test_a_stuck_fill_whose_entries_come_after_all_wants_no_new_snapshot():
    w = two(86)
    r = w.copy(1).replica
    own = w.copy(0).replica.log.own
    rows = record.library_rows(r.base.library)
    snap = record.Snapshot(replicas.LIBRARY, own, dict(r.base.seen), rows, upto={own: (1, "f")})
    r.took(snap)
    r.refill, r.want = True, replica.FILL  # asked again, its giver not answered yet
    w.edit(0, A, year=1864)
    w.scan(0)
    for _ in range(400):
        w._deliver()
    r.due = True
    w._batches()
    assert r.filling is None and not r.want and not r.refill


# ---------- the listings that aren't conflicts (R20.14 to R20.16)


def of(c, field):
    return [x for x in c.replica.kept if x.field == field]


def lost_song(seed, n=3):
    """Copies in step, copy 1's scan finding song A gone."""
    w = World(n, seed)
    w.found(0, SONGS)
    for i in range(1, n):
        w.empty(i)
    w.connect_all()
    w.settle()
    w.trash(1, A)  # gone from its disk, by nothing MusiKata did
    w.scan(1)
    w.settle()
    return w


def test_a_missing_song_is_listed_on_every_copy_and_stays_gone_there_once_its_entry_is_dropped():
    """R20.15: not a delete. Why: the computer it is missing on held back its fetch by the
    `missing` entry alone, so once every copy had applied that and dropped it, the song came back
    with no choice made, and its listing went."""
    w = lost_song(91)
    (listing,) = {x.id: x for i in range(3) for x in of(w.copy(i), "missing")}.values()
    assert listing.key == w.copy(1).computer and [p for p, _ in listing.songs] == [A]
    w.drop()
    w.settle()
    w.drop()
    r = w.copy(1).replica
    assert r.log.chain(r.log.own).base == r.log.highest(r.log.own)  # its entry dropped
    for i in range(3):
        w.copy(i).replica.due, w.copy(i).replica.planned_sign = True, None
    w.settle()
    w.restart(1)
    w.connect_all()
    w.copy(1).replica.due = True
    w.settle()
    assert A not in w.copy(1).disk.files and A in w.copy(0).disk.files
    assert all(of(w.copy(i), "missing") == [listing] for i in range(3))


@pytest.mark.parametrize("dropped", [False, True])
@pytest.mark.parametrize("value", ["send", "trash"])
def test_a_missing_song_settled_anywhere_goes_back_or_to_every_trash_and_its_undo_lists_it(
    value, dropped
):
    w = lost_song(92)
    if dropped:
        w.drop()
        w.settle()
        w.drop()
    (listing,) = of(w.copy(2), "missing")
    settle = w.says(2, logs.SETTLE, listings.settle_change(listing, value))
    w.settle()
    for i in range(3):
        assert (A in w.copy(i).disk.files) is (value == "send") and of(w.copy(i), "missing") == []
    if value == "trash":
        assert [p for p, _ in w.copy(0).disk.trashed] == [A]
    w.says(2, logs.UNSETTLE, listings.unsettle_change((settle.log, settle.n), listing))
    w.settle()
    assert all(A in w.copy(i).disk.files for i in (0, 2))
    if not dropped:  # held still: listed again
        assert all(of(w.copy(i), "missing") == [listing] for i in range(3))


def test_a_missing_song_found_again_or_trashed_by_hand_is_listed_no_more():
    w = lost_song(93)
    w.add(1, "Back/Tidewater.flac", SONGS[A])  # put back, elsewhere
    w.scan(1)
    w.settle()
    assert all(of(w.copy(i), "missing") == [] for i in range(3))
    w = lost_song(94)
    w.to_trash(0, A)
    w.settle()
    assert all(of(w.copy(i), "missing") == [] for i in range(3))


def test_past_20_songs_missing_in_one_scan_are_one_listing():
    """R20.16: one row for them all; 20 are a row each."""
    for n, rows in ((20, 20), (21, 1)):
        w = World(2, 95)
        many = {f"Many/{i:02}.flac": song_file(f"m{i}") for i in range(21)}
        w.found(0, SONGS | many)
        w.empty(1)
        w.connect(0, 1)
        w.settle()
        for path in sorted(many)[:n]:
            w.trash(1, path)
        w.scan(1)
        w.settle()
        for i in range(2):
            found = of(w.copy(i), "missing")
            assert len(found) == rows and sum(len(x.songs) for x in found) == n


def test_songs_only_a_copy_compared_back_in_holds_are_its_own_listing_until_sent_or_gone():
    """R20.14: listed on it alone, never logged; sent, they are the library's and listed no more;
    moved to its trash, gone."""
    w = two(96)
    c = w.copy(1)
    w.add(1, "Mine/1.flac", song_file("mine1"))
    w.add(1, "Mine/2.flac", song_file("mine2"))
    del c.saved["record"]  # its song record lost: compared back in
    w.restart(1)
    w.connect_all()
    w.scan(1)
    w.settle()
    assert sorted(x.songs[0][0] for x in of(c, "alone")) == ["Mine/1.flac", "Mine/2.flac"]
    assert of(w.copy(0), "alone") == [] and "Mine/1.flac" not in w.copy(0).disk.files
    assert c.replica.shown().alone == ()  # counted once, among the listings
    row = c.replica.record.rows["Mine/1.flac"]
    row = dataclasses.replace(row, sha256=c.disk.files["Mine/1.flac"].sha256)
    w.says(1, logs.FILE, *apply.send_back([row]), name="Laptop")
    w.settle()
    assert "Mine/1.flac" in w.copy(0).disk.files
    assert [x.songs[0][0] for x in of(c, "alone")] == ["Mine/2.flac"]
    w.trash(1, "Mine/2.flac")
    w.scan(1)
    w.settle()
    assert of(c, "alone") == [] and "Mine/2.flac" not in w.copy(0).disk.files


def test_files_a_keep_them_hadnt_seen_are_sent_back_by_the_copy_that_kept_them():
    """R20.16: the choice covers the whole delete; what the copy that made it didn't hold, another
    that did logs as files."""
    w = World(3, 97)
    many = {f"Many/{i:02}.flac": song_file(f"m{i}") for i in range(25)}
    w.found(0, SONGS | many)
    w.empty(1)
    w.empty(2)
    w.connect_all()
    w.settle()
    for path in sorted(many):
        w.trash(0, path)
    c0 = w.copy(0)
    rows = {p: r for p, r in c0.replica.record.rows.items() if p not in many}
    gone = [{"path": p, "hash": f.hash} for p, f in sorted(many.items())]
    e = w.says(0, logs.TRASH, *gone)
    c0.replica.keep_record(c0.replica.record.after(c0.replica.log, rows))
    w.settle()
    assert all(w.copy(i).replica.shown().holds for i in (1, 2))
    part = listings.settle_change(w.copy(1).replica.shown().holds[0], apply.KEEP)
    part["songs"] = part["songs"][:5]  # what copy 1 held of them
    kept = [w.copy(1).replica.record.rows[p] for p in sorted(many)[:5]]
    kept = [dataclasses.replace(r, sha256=many[r.path].sha256) for r in kept]
    w.says(1, logs.FILE, *apply.send_back(kept), name="Laptop")
    w.says(1, logs.SETTLE, part)
    w.settle()
    assert e.kind == logs.TRASH
    for i in range(3):
        assert set(many) <= set(w.copy(i).disk.files), i
        assert not w.copy(i).replica.shown().holds


@pytest.mark.parametrize("who", [0, 1])
def test_a_folder_whose_record_is_lost_is_compared_and_never_begun_anew(who):
    """R20.14: record.json gone, the rest of sync's files there. Why: the folder's next scan was
    taken for its first, so a song added while the record was gone was logged nowhere and listed
    nowhere, on this copy alone for good."""
    w = two(98)
    w.edit(0, A, year=1901)
    w.scan(0)
    w.settle()
    c = w.copy(who)
    w.add(who, "Mine/new.flac", song_file("new"))
    del c.saved["record"]
    w.restart(who)
    w.connect_all()
    w.scan(who)
    w.settle()
    assert c.plans[-1].back_in and not c.replica.record.compare
    assert [x.songs[0][0] for x in of(c, "alone")] == ["Mine/new.flac"]
    assert w.disk(who)[A][1]["year"] == 1901


def test_a_folder_that_joins_takes_the_librarys_settings_and_later_changes_go_each_way():
    """R20.22, R13.9: what the founder's settings were as it founded it is in its base. Why: only
    later changes were sent, so each folder that joined wrote its files its own way."""
    w = World(2, 103)
    w.found(0, SONGS, settings={"tags.history_days": 60, "tags.articles": ["The"]})
    w.empty(1)
    w.copy(1).values["setting", "tags.history_days"] = 10
    w.connect(0, 1)
    w.settle()
    assert w.copy(1).values["setting", "tags.history_days"] == 60
    assert w.copy(1).values["setting", "tags.articles"] == ["The"]
    w.value(1, logs.SETTINGS, {"setting": "tags.history_days", "value": 7})
    w.settle()
    assert w.copy(0).values["setting", "tags.history_days"] == 7
