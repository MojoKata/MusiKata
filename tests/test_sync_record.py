"""The song record (src/musikata_core/sync/record.py, store's record.json, roots' log identity;
A8.12, A8.10's snapshot, R20.14, R20.15, R20.18): the record written and read in its shapes
(missing, empty, cut short, not JSON, newer, of another library, every row's field wrong); the
checks' every case (missing, of another library, behind, ahead of what a copy has heard, forked,
never synced here, handed over by the claim, no member heard yet, a newer format's, a fresh
identity waiting on its comparison); the scan's difference as a table of every kind for a song
and a file that isn't one, each left out while R2.10.1's question is open, under an unreachable
folder, and made by sync itself; the difference logged and landed by the merge giving back the
folder the scan found, for any folder (a property); the snapshot in messages under 1 MiB and
gathered again, its every wrong message refused, the plan's every case, and for any two libraries
nothing deleted and nothing overwritten (a property); the log carried on from a snapshot's
positions; 50,000 songs as a speed test; and the simulation's copies logging what their scans
find and a newcomer filled from a snapshot.

Why: the record is what tells a change made outside MusiKata from what sync did, and what a copy
held before its log. A difference logged wrongly is a change every copy applies (a move logged as a
missing song lists it everywhere; a tag edit logged as a replace trashes the song everywhere), and
a plan that fetches over a file overwrites it (testing.md, "Shapes": `sync.record`)."""

import dataclasses
import json
import os
import time

import pytest
from fakes import root_json
from hypothesis import example, given, settings
from hypothesis import strategies as st
from syncsim import LIBRARY, computer_id, digest, log_id, rows_of, song_file

from musikata_core import roots
from musikata_core.sync import log as logs
from musikata_core.sync import merge, record, store, wire
from musikata_core.sync.record import (
    BEHIND,
    COMPARE,
    FORKED,
    FRESH,
    LOG,
    MISSING,
    NEVER,
    NEWER,
    OTHER,
    UNHEARD,
    WAIT,
    Assembler,
    Record,
    RecordError,
    Row,
    carry_on,
    check,
    difference,
    parts,
    plan,
)

OWN, THEIRS = log_id(1), log_id(2)
ME = computer_id(1)
SONG, OTHER_SONG = "Lumen Drift/Glass Harbor/04 Signal Fires.flac", "Marrow Oak/Kindling.flac"
COVER = "Lumen Drift/Glass Harbor/cover.jpg"
LIST = "Playlists/Road Trip.m3u8"


@pytest.fixture(autouse=True)
def rooted(tmp_path):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    root_json(tmp_path)


def song(path=SONG, audio="one", *, sha=None, nonsound="n", **fields):
    """A song's row: its audio hash from `audio`, its non-sound fingerprint from `nonsound`."""
    return Row(
        path, 100, digest(audio), sha, None if nonsound is None else digest(nonsound), fields
    )


def other(path=COVER, content="cover"):
    """A file that isn't a song: its whole hash from `content`."""
    return Row(path, 50, None, digest(content))


def by_path(*rows):
    return {r.path: r for r in rows}


def whole(path):
    return digest(f"{path} whole")


def kinds(diff):
    return [(c.kind, [dict(x) for x in c.changes]) for c in diff.changes]


# ---------- the record, written and read


def a_record(**kw):
    rows = by_path(song(year=2019, genre=["Electronic"]), other(), song(OTHER_SONG, "two"))
    return Record(
        LIBRARY,
        OWN,
        ME,
        3,
        digest("entry 3"),
        {OWN: (3, digest("entry 3")), THEIRS: (7, digest("theirs 7"))},
        rows=rows,
        **kw,
    )


def test_a_record_written_and_read_back_is_the_same_its_unknown_fields_kept():
    r = dataclasses.replace(a_record(shared={computer_id(9): 4}, compare=True), extra={"x": [1]})
    data = json.loads(json.dumps(r.to_file()))
    assert data["x"] == [1] and data["compare"] is True and data["shared"] == {computer_id(9): 4}
    found = record.from_file(data)
    assert found.problems == () and found.record == r


@pytest.mark.parametrize(
    "change",
    [
        {"library": "not a uuid"},
        {"log": "0B6FD2A4-7C1E-4F3B-9E8D-2A1C5B7D9E0F"},
        {"computer": None},
        {"n": -1},
        {"n": "3"},
        {"fingerprint": "zz"},
        {"seen": []},
        {"seen": {"x": {"n": 1, "fingerprint": digest("a")}}},
        {"seen": {OWN: {"n": 0, "fingerprint": digest("a")}}},
        {"seen": {OWN: {"n": 1}}},
        {"seen": {OWN: 4}},
        {"shared": {OWN: -1}},
        {"shared": []},
        {"songs": {}},
    ],
)
def test_a_record_whose_envelope_isnt_one_is_no_record_and_says_why(change):
    data = a_record().to_file() | change
    found = record.from_file(data)
    assert found.record is None and "isn't a song record" in found.problems[0]


@pytest.mark.parametrize(
    "row",
    [
        "a row",
        {"size": 1, "hash": digest("a")},
        {"path": "", "hash": digest("a")},
        {"path": "a\\b.flac", "hash": digest("a")},
        {"path": ".musikata./x.flac", "hash": digest("a")},
        {"path": "/abs.flac", "hash": digest("a")},
        {"path": "../up.flac", "hash": digest("a")},
        {"path": "a//b.flac", "hash": digest("a")},
        {"path": "a.flac", "size": -1, "hash": digest("a")},
        {"path": "a.flac", "size": True, "hash": digest("a")},
        {"path": "a.flac", "hash": "abc"},
        {"path": "a.flac"},
        {"path": "a.flac", "hash": digest("a"), "nonsound": 5},
        {"path": "a.flac", "hash": digest("a"), "fields": []},
        {"path": "a.flac", "hash": digest("a"), "added": "yesterday"},
        {"path": "a.m3u8", "sha256": digest("a"), "lines": [["x"]]},
        {"path": "a.m3u8", "sha256": digest("a"), "lines": "x"},
    ],
)
def test_a_row_that_isnt_one_is_kept_unread_and_said_the_rest_read(row):
    """A row this version can't read (a later one's, or broken) is kept as it is and written
    back, never dropped (it was, and its file was logged new after every start)."""
    data = a_record().to_file()
    data["songs"] = [row, *data["songs"]]
    found = record.from_file(data)
    assert found.record is not None and found.record.rows == a_record().rows
    assert len(found.problems) == 1 and "kept unread" in found.problems[0]
    assert found.record.unread == (row,) and row in found.record.to_file()["songs"]


def test_a_rows_path_is_a_path_not_display_text():
    """A name with a control or bidi character, which any filesystem holds, is read back as it was
    written (it was refused, and its file logged new after every start)."""
    odd = [song("a\x07.flac", "1"), song("b/\u202ex.flac", "2"), song("c/x\n.flac", "3")]
    r = dataclasses.replace(a_record(), rows=by_path(*odd))
    found = record.from_file(json.loads(json.dumps(r.to_file())))
    assert found.problems == () and found.record.rows == r.rows


def test_a_path_twice_keeps_the_first_and_a_row_reads_in_upper_case_hex_as_lower():
    data = a_record().to_file()
    first = dict(data["songs"][0], hash=digest("one").upper(), size=7)
    data["songs"] = [first, *data["songs"]]
    found = record.from_file(data)
    assert found.record.rows[first["path"]].size == 7
    assert found.record.rows[first["path"]].hash == digest("one")
    assert found.problems == (f"{first['path']!r} twice: the first kept",)


def test_none_read_is_no_record_with_nothing_to_say():
    assert record.from_file(None) == record.Found(None)


def test_a_row_keeps_its_hashes_fields_added_time_and_playlist():
    r = Row(LIST, 9, None, digest("p"), None, {}, 1_765_465_200_000, (("a.flac", digest("a")),))
    back = record.row_of(json.loads(json.dumps(r.to_json())))
    assert back == r and back.playlist and back.ident == digest("p") and not back.song
    smart = Row(LIST, 9, None, digest("p"), rule={"rating": 4})
    assert record.row_of(smart.to_json()) == smart and smart.playlist
    assert not Row("notes.txt", 1, None, digest("t"), lines=()).playlist


@pytest.mark.parametrize(
    "content,state",
    [
        (None, store.MISSING),
        (b"", store.BROKEN),
        (b'{"format": 1, "library": "', store.BROKEN),
        (b"not json", store.BROKEN),
        (b'{"format": 1}', store.BROKEN),
        (b'{"format": 2, "library": "x"}', store.NEWER),
    ],
)
def test_record_json_in_its_shapes(tmp_path, content, state):
    root = str(tmp_path)
    if content is not None:
        os.makedirs(store.sync_dir(root))
        with open(store.record_path(root), "wb") as f:
            f.write(content)
    found = store.load_record(root)
    assert found.state == state and found.found.record is None
    assert found.writable == (state != store.NEWER)


def test_a_newer_records_envelope_is_read_and_never_written_over(tmp_path):
    root = str(tmp_path)
    os.makedirs(store.sync_dir(root))
    data = a_record().to_file() | {"format": 2}
    with open(store.record_path(root), "w") as f:
        json.dump(data, f)
    found = store.load_record(root)
    assert found.state == store.NEWER and found.found.record.log == OWN
    assert "newer" in store.save_record(root, a_record(), found.state)
    assert check(found.found.record, library=LIBRARY, synced=OWN, heard={}, newer=True) == (
        record.Verdict(WAIT, NEWER)
    )


def test_a_record_saved_is_read_back_and_a_broken_one_set_aside_first(tmp_path):
    root = str(tmp_path)
    assert store.save_record(root, a_record(), store.MISSING) == ""
    found = store.load_record(root)
    assert found.state == store.OK and found.found.record == a_record()
    with open(store.record_path(root), "w") as f:
        f.write("{cut")
    found = store.load_record(root)
    assert found.state == store.BROKEN
    assert store.save_record(root, a_record(), found.state) == ""
    with open(store.record_path(root) + store.BROKEN_SUFFIX) as f:
        assert f.read() == "{cut"
    assert store.load_record(root).found.record == a_record()


def test_a_record_that_cant_be_read_or_written_or_set_aside_says_so(tmp_path):
    root = str(tmp_path)
    assert "can't be read" in store.save_record(root, a_record(), store.UNREADABLE)
    os.makedirs(store.record_path(root))  # a folder in its place
    assert store.load_record(root).state == store.UNREADABLE
    assert "couldn't be written" in store.save_record(root, a_record(), store.MISSING)
    os.makedirs(os.path.join(store.record_path(root) + store.BROKEN_SUFFIX, "x"))
    assert "can't be set aside" in store.save_record(root, a_record(), store.BROKEN)


def test_a_broken_record_already_gone_is_written_all_the_same(tmp_path):
    assert store.save_record(str(tmp_path), a_record(), store.BROKEN) == ""


def test_the_index_keeps_the_log_identity_through_opening_again_and_a_move(tmp_path):
    """A2.9: a paired root's index keeps its log identity; opened again or moved it is kept, and
    a second copy of the library, whose index is its own, has none (never synced here)."""
    from fakes import FakeClock

    base = str(tmp_path / "roots")
    root = tmp_path / "music"
    root.mkdir()
    clock = FakeClock()
    found = roots.find_index(str(root), base, clock)
    assert roots.synced_log(found.folder) is None
    assert roots.keep_synced_log(found.folder, OWN)
    assert roots.synced_log(roots.find_index(str(root), base, clock).folder) == OWN
    moved = tmp_path / "moved"
    root.rename(moved)
    assert roots.synced_log(roots.find_index(str(moved), base, clock).folder) == OWN
    import shutil

    copy = tmp_path / "copy"
    shutil.copytree(moved, copy)
    second = roots.find_index(str(copy), base, clock)
    assert second.folder != found.folder and roots.synced_log(second.folder) is None


def test_an_index_json_that_cant_be_read_holds_no_log_identity(tmp_path):
    (tmp_path / "index.json").write_text('{"log": 5}')
    assert roots.synced_log(str(tmp_path)) is None
    (tmp_path / "index.json").write_text("not json")
    assert roots.keep_synced_log(str(tmp_path), OWN) and roots.synced_log(str(tmp_path)) == OWN


# ---------- the checks


def judged(r=None, **kw):
    """The checks over a record (`a_record` by default) heard of as `kw` says."""
    args = {"library": LIBRARY, "synced": OWN, "heard": {3: digest("entry 3")}} | kw
    return check(a_record() if r is None else r, **args)


@pytest.mark.parametrize(
    "case,kw,verdict",
    [
        ("the latest any member holds", {}, (LOG, "")),
        ("members heard of nothing of it", {"heard": {}}, (LOG, "")),
        ("ahead of what one copy has heard", {"heard": {2: digest("entry 2")}}, (LOG, "")),
        ("no member's word yet", {"heard": None}, (WAIT, UNHEARD)),
        ("a newer format's", {"newer": True}, (WAIT, NEWER)),
        ("behind (a backup restored)", {"heard": {4: digest("entry 4")}}, (FRESH, BEHIND)),
        ("forked at its number", {"heard": {3: digest("other 3")}}, (FRESH, FORKED)),
        ("forked found by the log", {"forked": True}, (FRESH, FORKED)),
        ("never synced here (a copied folder)", {"synced": None}, (FRESH, NEVER)),
        ("synced here under another identity", {"synced": THEIRS}, (FRESH, NEVER)),
        ("written elsewhere, handed by the claim", {"synced": None, "claimed": True}, (LOG, "")),
        ("of another library", {"library": computer_id(5)}, (FRESH, OTHER)),
    ],
)
def test_the_checks_before_logging(case, kw, verdict):
    assert tuple(dataclasses.astuple(judged(**kw))) == verdict, case


def test_a_missing_record_and_one_waiting_on_its_comparison():
    assert check(None, library=LIBRARY, synced=OWN, heard={}).what == FRESH
    assert check(None, library=LIBRARY, synced=OWN, heard={}).why == MISSING
    waiting = record.fresh(LIBRARY, THEIRS, ME)
    assert waiting.compare and not waiting.rows
    assert check(waiting, library=LIBRARY, synced=THEIRS, heard=None).what == COMPARE


def test_an_earlier_entry_a_member_holds_otherwise_is_a_fork_through_this_copys_chain():
    mine = {2: digest("entry 2")}.get
    assert judged(heard={2: digest("entry 2")}, mine=mine).what == LOG
    assert judged(heard={2: digest("not 2")}, mine=mine).why == FORKED
    assert judged(heard={1: digest("dropped here")}, mine=mine).what == LOG  # not known: no fork


def test_every_why_has_words_for_the_list_of_copies():
    for why in (MISSING, OTHER, NEVER, BEHIND, FORKED, NEWER, UNHEARD, record.CUT, record.LOST):
        assert record.WHY[why]


def test_a_fresh_identity_still_waits_on_its_comparison_after_a_batch_lands():
    """A batch applied before the comparison brings the record's rows up but leaves it waiting:
    the next scan logs nothing (it logged the whole library as new files once the batch's close
    ended the wait); only the comparison's end (`compared`) lets it log."""
    log = logs.Log(log_id(7))
    waiting = record.fresh(LIBRARY, log_id(7), ME)
    got = waiting.after(log, by_path(song("New/from-laptop.flac", "nine")))
    assert got.compare and judged(got, synced=log_id(7), heard={}).what == COMPARE
    assert judged(got.compared(), synced=log_id(7), heard={}).what == LOG


def _logged(log, diff, t0=1_765_465_200_000):
    out = []
    for change in diff.changes:
        kw = {"name": "Desktop"} if change.kind in logs.PLACING else {}
        e = log.make(ME, t0 + log.highest(log.own), change.kind, change.description,
                     change.changes, **kw)  # fmt: skip
        log.add(e, 0)
        log.mark_applied(log.own, e.n)
        out.append(e)
    return out


def test_a_crash_between_logging_a_scan_and_writing_the_record_brings_it_up_logging_nothing():
    """A scan's entries logged, then a crash before record.json was written: at the next start
    the record is behind its own log (UP), brought up from the entries past it, and the scan logs
    nothing again (it logged the same changes a second time, and their echo then won over a
    change made elsewhere meanwhile)."""
    rows = by_path(song("A/1.flac", "one", title="a"), song("A/2.flac", "two"), other("A/c.jpg"),
                   other("A/list.m3u8", "l1"))  # fmt: skip
    rows["A/list.m3u8"] = dataclasses.replace(rows["A/list.m3u8"], lines=(("A/1.flac", None),))
    log = logs.Log(OWN)
    rec = record.start(LIBRARY, OWN, ME, rows.values()).after(log, rows)
    scan = by_path(
        song("B/1.flac", "one", title="b"),  # moved and retitled
        dataclasses.replace(other("A/c.jpg"), path="A/c.jpg"),
        song("A/3.flac", "three", sha=digest("3 whole")),  # new
        dataclasses.replace(song("A/2.flac", "rip"), sha256=digest("rip whole")),  # replaced
        dataclasses.replace(rows["A/list.m3u8"], lines=(("B/1.flac", None),)),
    )
    scan["A/c.jpg"] = other("A/c.jpg", "c2")  # changed in place: a replace of a file
    diff = difference(rec.rows, scan, whole=whole)
    entries = _logged(log, diff)
    assert len(entries) > 2
    mine = lambda n: log.fingerprint_at(OWN, n)  # noqa: E731
    v = check(rec, library=LIBRARY, synced=OWN, heard={}, mine=mine, own=(1, log.highest(OWN)))
    assert v.what == record.UP
    up = record.bring_up(rec, entries)
    assert (up.n, up.fingerprint) == (log.highest(OWN), entries[-1].fingerprint)
    assert up.seen[OWN] == (up.n, up.fingerprint)
    assert difference(up.rows, scan, whole=whole).changes == ()
    assert check(up, library=LIBRARY, synced=OWN, heard={}, mine=mine,
                 own=(1, log.highest(OWN))).what == LOG  # fmt: skip


def test_bring_up_takes_each_kind_a_scan_logs_and_passes_by_the_rest():
    rows = by_path(song("A/1.flac", "one", title="a"), song("A/2.flac", "two", sha=digest("w2")))
    rows["P/x.m3u8"] = Row("P/x.m3u8", 5, None, digest("p"), rule={"genre": "Pop"})
    rec = Record(LIBRARY, OWN, ME, rows=rows)
    log = logs.Log(OWN)
    changes = [
        (logs.OUTSIDE, [{"path": "A/1.flac", "hash": digest("one"), "sha256": digest("o"),
                         "nonsound": digest("gain")}]),
        (logs.TAGS, [{"path": "A/2.flac", "hash": digest("two"), "fields": {"year": 3}}]),
        (logs.RULE, [{"path": "P/x.m3u8", "rule": {"genre": "Rock"}}]),
        (logs.MISSING, [{"path": "A/1.flac", "hash": digest("one"), "size": 100}]),
        (logs.SETTINGS, [{"setting": "x", "value": 1}]),
        (logs.RATING, [{"path": "A/2.flac", "hash": digest("two"), "stars": 3}]),  # ratings.json's
        (logs.MOVE, [{"from": "nowhere.flac", "to": "x.flac", "hash": digest("x")}]),
        (logs.FILE, [{"path": "../bad.flac", "sha256": digest("b")}, "not a change"]),
    ]  # fmt: skip
    entries = []
    for kind, cs in changes:
        kw = {"name": "Desktop"} if kind in logs.PLACING else {}
        e = log.make(ME, 1_765_465_200_000, kind, kind, cs, **kw)
        log.add(e, 0)
        entries.append(e)
    other_log = logs.make(THEIRS, 1, logs.NONE, ME, 0, {}, logs.TAGS, "t", [])
    up = record.bring_up(rec, [*entries, other_log])
    assert sorted(up.rows) == ["A/2.flac", "P/x.m3u8"]
    assert up.rows["A/2.flac"].fields == {"year": 3} and up.rows["A/2.flac"].sha256 is None
    assert up.rows["P/x.m3u8"].rule == {"genre": "Rock"}
    assert record.bring_up(rec, [other_log]) is rec


@pytest.mark.parametrize(
    "own,mine,verdict",
    [
        ((1, 5), {3: digest("entry 3")}.get, (record.UP, "")),
        ((5, 9), {3: digest("entry 3")}.get, (FRESH, record.LOST)),  # entries 4 gone
        ((1, 5), {3: digest("another 3")}.get, (FRESH, FORKED)),
        ((1, 5), None, (FRESH, record.LOST)),
        ((1, 3), None, (LOG, "")),  # not behind
    ],
)
def test_a_record_behind_its_own_log(own, mine, verdict):
    assert tuple(dataclasses.astuple(judged(own=own, mine=mine))) == verdict


def test_a_batch_cut_short_whose_record_cant_be_read_takes_a_fresh_identity():
    """batch.json left at start and unreadable: its half-made writes can't be told from this
    computer's, so the folder is compared, never logged as this computer's changes."""
    assert tuple(dataclasses.astuple(judged(cut=True))) == (FRESH, record.CUT)


def test_a_record_after_logging_takes_its_counter_positions_and_rows_from_the_log():
    log = logs.Log(OWN)
    e = log.make(ME, 1_765_465_200_000, logs.TAGS, "Year on 1 song", [{"path": SONG}])
    log.add(e, 0)
    log.mark_applied(OWN, 1)
    r = record.fresh(LIBRARY, OWN, ME).after(log, by_path(song())).compared()
    assert (r.n, r.fingerprint, r.seen, r.compare) == (
        1,
        e.fingerprint,
        {OWN: (1, e.fingerprint)},
        False,
    )
    assert list(r.rows) == [SONG]
    lost = logs.Log(OWN)
    lost.mark_applied(THEIRS, 5)  # applied, its entries' files lost: no fingerprint to give
    lost.mark_applied(log_id(3), 0)
    assert record.positions(lost) == {}


# ---------- the difference


def logged(before, after, **kw):
    return kinds(difference(by_path(*before), by_path(*after), whole=whole, **kw))


def test_nothing_changed_logs_nothing_and_keeps_every_row():
    rows = (song(year=1), other(), song(OTHER_SONG, "two"))
    diff = difference(by_path(*rows), by_path(*rows))
    assert diff.changes == () and diff.rows == by_path(*rows)


@pytest.mark.parametrize("is_song", [True, False], ids=["song", "file"])
def test_a_new_file_is_logged_with_its_whole_hash(is_song):
    new = song(OTHER_SONG, "two", year=3) if is_song else other("Booklet.pdf", "pdf")
    (one,) = logged([], [new])
    change = {"path": new.path, "sha256": new.sha256 or whole(new.path), "size": new.size}
    if is_song:
        change |= {"hash": new.hash, "fields": {"year": 3}, "nonsound": new.nonsound}
    assert one == (logs.FILE, [change])


@pytest.mark.parametrize("is_song", [True, False], ids=["song", "file"])
def test_a_file_gone_for_good_is_missing(is_song):
    r = song() if is_song else other()
    assert logged([r], []) == [(logs.MISSING, [{"path": r.path, "hash": r.ident, "size": r.size}])]


@pytest.mark.parametrize("is_song", [True, False], ids=["song", "file"])
def test_a_file_moved_is_a_move_found_by_its_ident(is_song):
    r = song() if is_song else other()
    to = dataclasses.replace(r, path="Elsewhere/" + r.path.rsplit("/", 1)[1])
    assert logged([r], [to]) == [(logs.MOVE, [{"from": r.path, "to": to.path, "hash": r.ident}])]


def test_a_rename_in_case_only_is_a_move():
    r = song()
    to = dataclasses.replace(r, path=SONG.upper())
    assert logged([r], [to])[0][0] == logs.MOVE


def test_a_song_moved_and_retagged_is_a_move_then_its_tags_at_the_new_path():
    r, to = song(year=1), song("New/x.flac", year=2, title="T")
    assert logged([r], [to]) == [
        (logs.MOVE, [{"from": SONG, "to": to.path, "hash": r.hash}]),
        (logs.TAGS, [{"path": to.path, "hash": r.hash, "fields": {"title": "T", "year": 2}}]),
    ]


def test_tags_log_only_the_fields_changed_a_field_gone_as_null():
    before = song(year=1, genre=["Rock"], title="A")
    after = song(year=2, title="A")
    assert logged([before], [after]) == [
        (logs.TAGS, [{"path": SONG, "hash": before.hash, "fields": {"genre": None, "year": 2}}])
    ]


def test_fields_and_other_frames_changed_in_one_go_log_both():
    """The fingerprint leaves MusiKata's fields out (A8.12, decision 1 of Dec 12): one changed
    with the fields is another program's frames, logged as `outside` beside the `tags`, and the
    record keeps the new fingerprint and the file's whole hash."""
    before = song(year=1, title="A")
    after = song(year=2, title="A", nonsound="replaygain")
    assert logged([before], [after]) == [
        (logs.OUTSIDE, [{"path": SONG, "hash": before.hash, "sha256": whole(SONG),
                         "nonsound": digest("replaygain")}]),
        (logs.TAGS, [{"path": SONG, "hash": before.hash, "fields": {"year": 2}}]),
    ]  # fmt: skip
    diff = difference(by_path(before), by_path(after), whole=whole)
    assert diff.rows[SONG].nonsound == digest("replaygain")


def test_fields_changed_with_no_fingerprint_yet_are_tags_alone():
    """Without a fingerprint, the whole hash stands for it only while the fields stay: changed
    with them, it can't tell another program's frames apart."""
    before = song(year=1, nonsound=None, sha=whole(SONG))
    after = song(year=2, nonsound=None, sha="9" * 64)
    assert [k for k, _ in logged([before], [after])] == [logs.TAGS]


def test_only_fields_outside_musikatas_changed_is_outside_with_the_files_hashes():
    before, after = song(year=1), song(year=1, nonsound="replaygain")
    assert logged([before], [after]) == [
        (logs.OUTSIDE, [{"path": SONG, "hash": before.hash, "sha256": whole(SONG),
                         "nonsound": digest("replaygain")}])
    ]  # fmt: skip


def test_a_fingerprint_not_worked_out_yet_is_no_change_on_either_side():
    known, unknown = song(year=1), song(year=1, nonsound=None)
    assert logged([known], [unknown]) == [] and logged([unknown], [known]) == []
    diff = difference(by_path(known), by_path(unknown))
    assert diff.rows[SONG].nonsound == known.nonsound  # kept, so the next change is seen


@pytest.mark.parametrize("is_song", [True, False], ids=["song", "file"])
def test_new_content_at_a_path_is_a_replace_naming_the_old_and_the_new(is_song):
    old = song(year=1) if is_song else other()
    new = song(audio="better rip", year=1) if is_song else other(content="new cover")
    (one,) = logged([old], [new])
    expect = {"path": old.path, "sha256": new.sha256 or whole(old.path), "size": new.size}
    if is_song:
        expect |= {"hash": new.hash, "fields": {"year": 1}, "nonsound": new.nonsound}
    assert one == (logs.REPLACE, [{"path": old.path, "hash": old.ident, "new": expect}])


def test_a_file_become_a_folder_is_missing_and_the_files_under_it_new():
    old = other("Extras")
    new = other("Extras/notes.txt", "notes")
    assert [k for k, _ in logged([old], [new])] == [logs.FILE, logs.MISSING]


def test_one_audio_at_two_paths_a_copy_is_a_new_file_and_both_moved_are_two_moves():
    a, b = song(), song(OTHER_SONG)
    assert [k for k, _ in logged([a], [a, b])] == [logs.FILE]
    moved = [dataclasses.replace(a, path="x/1.flac"), dataclasses.replace(b, path="x/2.flac")]
    (moves,) = logged([a, b], moved)
    assert moves == (logs.MOVE, [
        {"from": SONG, "to": "x/1.flac", "hash": a.hash},
        {"from": OTHER_SONG, "to": "x/2.flac", "hash": a.hash},
    ])  # fmt: skip


def test_two_files_swapped_are_two_moves_never_replaced():
    a, b = song(year=1), song(OTHER_SONG, "two", year=2)
    swapped = [dataclasses.replace(a, path=OTHER_SONG), dataclasses.replace(b, path=SONG)]
    (moves,) = logged([a, b], swapped)
    assert moves[0] == logs.MOVE and len(moves[1]) == 2


def test_a_file_moved_away_and_another_put_at_its_path_is_a_move_then_a_new_file():
    a = song()
    new_there = song(audio="newcomer")
    moved = dataclasses.replace(a, path="Elsewhere/a.flac")
    assert [k for k, _ in logged([a], [moved, new_there])] == [logs.MOVE, logs.FILE]


def test_a_file_moved_onto_one_gone_is_a_move_and_the_one_gone_missing():
    a, b = song(), song(OTHER_SONG, "two")
    assert [k for k, _ in logged([a, b], [dataclasses.replace(b, path=SONG)])] == [
        logs.MOVE, logs.MISSING
    ]  # fmt: skip


def test_a_song_and_a_file_of_one_hash_are_never_one_another():
    s = song()
    f = Row("x.bin", 100, None, s.hash)
    assert [k for k, _ in logged([s], [f])] == [logs.FILE, logs.MISSING]


def test_a_song_that_couldnt_be_read_this_time_waits_and_one_read_now_is_the_same_bytes():
    s = song(sha=digest("bytes"))
    unread = Row(SONG, 100, None, None)
    diff = difference(by_path(s), by_path(unread))
    assert diff.changes == () and diff.waiting == (SONG,) and diff.rows == by_path(s)
    as_file = Row(SONG, 100, None, digest("bytes"))  # the same bytes: still that song
    diff = difference(by_path(s), by_path(as_file))
    assert diff.changes == () and diff.rows[SONG] == s and diff.waiting == ()
    back = difference(by_path(as_file), by_path(s))
    assert back.changes == () and back.rows[SONG] == s


def test_a_whole_hash_not_known_yet_waits_nothing_logged_the_record_as_it_was():
    old = song(year=1)
    new = song(OTHER_SONG, "two")
    diff = difference(by_path(old), by_path(old, new), whole=lambda p: None)
    assert diff.changes == () and diff.waiting == (OTHER_SONG,) and diff.rows == by_path(old)
    rip = song(audio="rip")
    diff = difference(by_path(old), by_path(rip))  # no `whole` at all
    assert diff.changes == () and diff.rows == by_path(old)
    outside = song(year=1, nonsound="gain")
    diff = difference(by_path(old), by_path(outside))
    assert diff.changes == () and diff.rows[SONG].nonsound == old.nonsound
    unhashed = Row("notes.txt", 3)
    diff = difference({}, by_path(unhashed))
    assert diff.waiting == ("notes.txt",) and diff.rows == {}


def test_a_new_files_added_time_travels_with_it():
    r = dataclasses.replace(song(), added=1_765_465_200_000)
    (one,) = logged([], [r])
    assert one[1][0]["added"] == "2025-12-11T15:00:00.000Z"


def test_a_whole_hash_the_scan_knows_is_used_and_kept_while_nothing_changes():
    s = song(sha=digest("w"))
    assert logged([], [s])[0][1][0]["sha256"] == digest("w")
    assert difference(by_path(s), by_path(dataclasses.replace(s, sha256=None))).rows[SONG] == s


# what's left out: R2.10.1's open question, an unreachable folder, sync's own batch


@pytest.mark.parametrize(
    "is_song,case",
    [(True, c) for c in ("new", "gone", "moved", "tags", "outside", "replaced")]
    + [(False, c) for c in ("new", "gone", "moved", "replaced")],  # only a song has fields
)
@pytest.mark.parametrize("left_out", ["held", "unreachable", "made"])
def test_whats_left_out_logs_nothing(is_song, case, left_out):
    """Each kind of difference, for a song and a file that isn't one, while R2.10.1's question is
    open (only what is gone is left out: the rest is logged), under an unreachable folder (the
    record keeps what it held), and made by sync itself (its batch record: taken, not logged)."""
    folder = "Lumen Drift"
    old = song(year=1) if is_song else other()
    new = {
        "new": None,
        "gone": None,
        "moved": dataclasses.replace(old, path=f"{folder}/moved/{os.path.basename(old.path)}"),
        "tags": dataclasses.replace(old, fields={"year": 2}) if is_song else None,
        "outside": dataclasses.replace(old, nonsound=digest("gain")) if is_song else None,
        "replaced": song(audio="rip", year=1) if is_song else other(content="new"),
    }[case]
    before = [] if case == "new" else [old]
    after = [old] if case == "new" else [] if case == "gone" else [new]
    paths = {r.path for r in before + after}
    kw = {
        "held": {"held": paths},
        "unreachable": {"unreachable": [folder]},
        "made": {"made": {p: by_path(*after).get(p) for p in paths}},
    }[left_out]
    diff = difference(by_path(*before), by_path(*after), whole=whole, **kw)
    if left_out == "held":
        plain = difference(by_path(*before), by_path(*after), whole=whole)
        expect = [c for c in plain.changes if c.kind != logs.MISSING]
        assert list(diff.changes) == expect
        if case == "gone":
            assert diff.rows == by_path(old)
        return
    assert diff.changes == ()
    assert diff.rows == by_path(*(before if left_out == "unreachable" else after))


def _nfd(p):
    import unicodedata

    return unicodedata.normalize("NFD", p)


ACCENTED = "Beyoncé/Déjà Vu.flac"


def test_a_scan_reading_names_in_another_unicode_form_logs_nothing():
    """The record holds NFC (a snapshot's, a batch's), the scan reads NFD (macOS): the same files,
    nothing logged (each accented path was logged as a move, which won over a real move made
    apart), the rows taken under the scan's spelling."""
    rec = by_path(song(ACCENTED, year=2006), other("Beyoncé/cover.jpg"))
    scan = by_path(song(_nfd(ACCENTED), year=2006), other(_nfd("Beyoncé/cover.jpg")))
    d = difference(rec, scan, whole=whole)
    assert d.changes == () and sorted(d.rows) == sorted(scan)
    changed = by_path(song(_nfd(ACCENTED), year=2007), other(_nfd("Beyoncé/cover.jpg")))
    assert kinds(difference(rec, changed, whole=whole)) == [
        (logs.TAGS, [{"path": _nfd(ACCENTED), "hash": digest("one"), "fields": {"year": 2007}}])
    ]


def test_two_forms_of_one_name_that_are_two_files_stay_two():
    """On Linux both forms can be files: each matched by its exact path first."""
    both = by_path(song(ACCENTED, "one"), song(_nfd(ACCENTED), "two"))
    assert difference(both, both, whole=whole).changes == ()
    gone = difference(both, by_path(song(_nfd(ACCENTED), "two")), whole=whole)
    assert kinds(gone) == [(logs.MISSING, [{"path": ACCENTED, "hash": digest("one"), "size": 100}])]


def test_a_folder_renamed_by_hand_in_case_only_is_a_move_of_its_files():
    """Decision 3, its owner's follow-up (B): the record holds a folder as this disk last spelled
    it, so a scan finding it spelled as the record does logs nothing (spelled otherwise than the
    library, the next batch renames it), and one finding it in another case was renamed by hand:
    a move of each file in it, as any folder's rename, which every copy then takes."""
    rec = by_path(song("Lumen Drift/Glass Harbor/01.flac", year=1), other("Lumen Drift/c.jpg"))
    assert difference(rec, rec, whole=whole).changes == ()
    scan = by_path(song("lumen drift/glass harbor/01.flac", year=1), other("lumen drift/c.jpg"))
    d = difference(rec, scan, whole=whole)
    assert kinds(d) == [(logs.MOVE, [
        {"from": "Lumen Drift/Glass Harbor/01.flac", "to": "lumen drift/glass harbor/01.flac",
         "hash": digest("one")},
        {"from": "Lumen Drift/c.jpg", "to": "lumen drift/c.jpg", "hash": other().ident},
    ])]  # fmt: skip
    assert sorted(d.rows) == sorted(scan)


@pytest.mark.parametrize("kw", ["excluded", "unreachable", "included", "held", "made"])
def test_folders_and_paths_given_in_another_form_are_the_scans(kw):
    """An exclusion, an unreachable or included folder, R2.10.1's question and a batch's paths
    named in NFC over a record and a scan in NFD: each applies (an NFC exclusion over an NFD
    record had every song logged missing)."""
    rec = by_path(song(_nfd(ACCENTED), year=2006))
    scan = by_path(song(_nfd("Beyoncé/new.flac"), "two"))
    given = {
        "excluded": {"excluded": ["Beyoncé"]},
        "unreachable": {"unreachable": ["Beyoncé"]},
        "included": {"included": ["Beyoncé"]},
        "held": {"held": [ACCENTED]},
        "made": {"made": {ACCENTED: None, "Beyoncé/new.flac": scan[_nfd("Beyoncé/new.flac")]}},
    }[kw]
    d = difference(rec, scan, whole=whole, **given)
    assert [c.kind for c in d.changes] == ([logs.FILE] if kw == "held" else [])
    assert record.under(_nfd("Beyoncé/x.flac"), ["Beyoncé"])


def test_a_change_at_a_path_a_batch_names_is_logged_unless_it_is_what_the_batch_made():
    """A batch (crashed) was to set the year on A/s.flac and fetch B/new.flac; before MusiKata
    started again the user retitled A/s.flac and put a song of their own at B/new.flac: both are
    the user's, logged against what the batch said (both were taken as sync's)."""
    rec = by_path(song("A/s.flac", title="a"))
    said = {
        "A/s.flac": song("A/s.flac", title="a", year=2001),
        "B/new.flac": song("B/new.flac", "fetched", sha=digest("fetched whole")),
    }
    as_made = by_path(*said.values())
    d = difference(rec, as_made, made=said, whole=whole)
    assert d.changes == () and d.rows == as_made
    users = by_path(song("A/s.flac", title="the user's", year=2001),
                    song("B/new.flac", "the user's own", sha=digest("own whole")))  # fmt: skip
    d = difference(rec, users, made=said, whole=whole)
    assert [(c.kind, [x["path"] for x in c.changes]) for c in d.changes] == [
        (logs.REPLACE, ["B/new.flac"]), (logs.TAGS, ["A/s.flac"])]  # fmt: skip
    assert d.changes[1].changes[0]["fields"] == {"title": "the user's"}
    trashed = difference(rec, by_path(song("A/s.flac", "mine")), made={"A/s.flac": None},
                         whole=whole)  # fmt: skip
    assert [c.kind for c in trashed.changes] == [logs.FILE]  # put there after the batch's trash


def test_a_scan_begun_before_the_record_was_last_written_is_stale():
    assert record.stale(10, 11) and not record.stale(11, 11) and not record.stale(12, 11)


def test_files_of_one_audio_pair_their_moves_by_their_own_bytes_first():
    """An album's copy and a compilation's of one audio: one deleted, the other moved. The move is
    the bytes that moved (the deleted one's was logged moved, the live one missing and, elsewhere,
    trashed)."""
    rec = by_path(
        song("X/s.flac", "one", sha=digest("x whole"), nonsound="nx", album="X"),
        song("Y/s.flac", "one", sha=digest("y whole"), nonsound="ny", album="Comp"),
    )
    scan = by_path(song("Z/s.flac", "one", sha=digest("y whole"), nonsound="ny", album="Comp"))
    d = difference(rec, scan, whole=whole)
    assert [(c.kind, [x.get("from", x.get("path")) for x in c.changes]) for c in d.changes] == [
        (logs.MOVE, ["Y/s.flac"]), (logs.MISSING, ["X/s.flac"])]  # fmt: skip
    unknown = {p: dataclasses.replace(r, sha256=None) for p, r in rec.items()}  # by fingerprint
    d = difference(unknown, {"Z/s.flac": dataclasses.replace(scan["Z/s.flac"], sha256=None)},
                   whole=whole)  # fmt: skip
    assert d.changes[0].changes[0]["from"] == "Y/s.flac"


def test_a_file_of_shared_audio_moved_off_a_path_another_file_now_holds_is_that_move():
    """A/s4 and a/s3 share audio: the user deletes A/s4, moves a/s3 away and puts another song at
    a/s3. The move is a/s3's (its path now another file's), never A/s4's with a replace at a/s3,
    which trashed the live file everywhere while the deleted one's bytes lived on."""
    rec = by_path(song("A/s4.flac", "one", album="A"), song("a/s3.flac", "one", album="B"))
    scan = by_path(song("b/s3.flac", "one", nonsound="m", album="B2"),
                   song("a/s3.flac", "other", sha=digest("o whole")))  # fmt: skip
    d = difference(rec, scan, whole=whole)
    kinds_ = {c.kind: [dict(x) for x in c.changes] for c in d.changes}
    assert [x["from"] for x in kinds_[logs.MOVE]] == ["a/s3.flac"]
    assert logs.REPLACE not in kinds_ and [x["path"] for x in kinds_[logs.FILE]] == ["a/s3.flac"]
    assert [x["path"] for x in kinds_[logs.MISSING]] == ["A/s4.flac"]


def test_a_playlist_read_as_none_once_waits_and_loses_nothing():
    """A smart playlist cut short while written reads as no playlist: it waits, as an unreadable
    song does (its rule was logged null, and every copy's playlist file trashed by the next
    scan's replace); read again unchanged, nothing is logged."""
    smart = Row(LIST, 10, None, digest("v1"), None, {}, None, None, {"rating": 4})
    garbled = Row(LIST, 4, None, digest("garbled"))
    d = difference({LIST: smart}, {LIST: garbled}, whole=whole)
    assert d.changes == () and d.waiting == (LIST,) and d.rows[LIST] == smart
    assert difference(d.rows, {LIST: smart}, whole=whole).changes == ()
    plain = Row(LIST, 10, None, digest("v1"), lines=(("A/s.flac", digest("one")),))
    d = difference({LIST: plain}, {LIST: garbled}, whole=whole)
    assert d.changes == () and d.rows[LIST] == plain


def test_a_field_null_is_the_same_as_absent_in_two_rows():
    assert song(year=None).same_as(song()) and not song(year=1).same_as(song())


def test_the_plan_matches_the_exact_path_before_a_case_twin():
    """The receiver holds the case twins a/Song.flac and a/song.flac as the sender does: each
    agrees with its own (one was held as a name clash); a sender holding only a/song.flac agrees
    with it, never matched to a/Song.flac as two files at one path."""
    twins = by_path(song("a/Song.flac", "1"), song("a/song.flac", "2"))
    p = plan(twins, twins)
    assert sorted(t.path for t, _ in p.agree) == ["a/Song.flac", "a/song.flac"] and not p.held
    p = plan(by_path(song("a/song.flac", "2")), twins)
    assert [(t.path, m.path) for t, m in p.agree] == [("a/song.flac", "a/song.flac")]
    assert [r.path for r in p.here] == ["a/Song.flac"] and not p.held


def test_r2_10_1s_question_open_remove_and_keep_them():
    """Open: nothing gone logged, the record keeps them; Remove: logged as missing; Keep them:
    nothing, and the record still holds them, so the next scan finds them or asks again."""
    gone = [song(f"A/{i}.flac", str(i)) for i in range(25)]
    paths = {r.path for r in gone}
    asked = difference(by_path(*gone), {}, held=paths)
    assert asked.changes == () and asked.rows == by_path(*gone)
    removed = difference(asked.rows, {})
    assert [c.kind for c in removed.changes] == [logs.MISSING] and removed.rows == {}
    kept = difference(asked.rows, {}, held=paths)
    assert kept.changes == () and kept.rows == asked.rows


def test_a_folder_excluded_is_forgotten_and_one_included_again_compared_never_logged():
    inside, outside_ = song("Old/a.flac"), song(OTHER_SONG, "two")
    diff = difference(by_path(inside, outside_), by_path(outside_), excluded=["Old"])
    assert diff.changes == () and diff.rows == by_path(outside_)
    back = difference(diff.rows, by_path(inside, outside_), included=["Old/"])
    assert back.changes == () and back.compare == ("Old/a.flac",)
    assert back.rows == by_path(inside, outside_)  # the record holds it: compared, never logged
    assert difference(back.rows, by_path(inside, outside_)).changes == ()  # a restart after


def test_a_song_moved_into_or_out_of_a_folder_that_cant_be_reached_is_never_file_and_missing():
    """Moved into a linked folder whose drive is away: the song gone waits (it was logged missing,
    then a file when the drive came back); moved out of one: a move from there (it was a new
    file, then missing)."""
    into = difference(by_path(song("A/s.flac")), {}, unreachable=["NAS"])
    assert into.changes == () and into.waiting == ("A/s.flac",) and "A/s.flac" in into.rows
    out = difference(by_path(song("NAS/s.flac")), by_path(song("B/s.flac")), unreachable=["NAS"])
    assert kinds(out) == [(logs.MOVE, [{"from": "NAS/s.flac", "to": "B/s.flac",
                                        "hash": digest("one")}])]  # fmt: skip
    assert sorted(out.rows) == ["B/s.flac"]


def test_a_file_gone_while_a_new_one_of_its_size_waits_on_its_hash_waits_too():
    """A booklet moved while its whole hash can't be worked out (locked): missing now and a new
    file at the next scan, as it was, or a move once hashed."""
    rec = by_path(other("A/booklet.pdf", "booklet"), song("A/s.flac"))
    scan = by_path(Row("B/booklet.pdf", 50, None, None), song("A/s.flac"))
    d = difference(rec, scan, whole=lambda p: None)
    assert d.changes == () and "A/booklet.pdf" in d.rows
    d2 = difference(d.rows, by_path(other("B/booklet.pdf", "booklet"), song("A/s.flac")))
    assert [c.kind for c in d2.changes] == [logs.MOVE]


def test_a_song_without_a_fingerprint_yet_changed_outside_is_told_by_its_whole_hash():
    """The record has no fingerprint for it yet but its whole hash: the scan finding other bytes
    with the same fields is an outside change (it took any silently)."""
    before = song(sha=digest("w1"), nonsound=None)
    now = dataclasses.replace(before, sha256=digest("w2"), nonsound=digest("n2"))
    assert [c.kind for c in difference(by_path(before), by_path(now)).changes] == [logs.OUTSIDE]
    same = dataclasses.replace(before, nonsound=digest("n2"))
    assert difference(by_path(before), by_path(same)).changes == ()


def test_the_whole_root_unreachable_keeps_everything():
    rows = by_path(song(), other())
    diff = difference(rows, {}, unreachable=[""])
    assert diff.changes == () and diff.rows == rows


# playlists: once arrived, only by entries


def a_list(*lines, content="v1", rule=None):
    return Row(
        LIST,
        10,
        None,
        digest(content),
        None,
        {},
        None,
        tuple(lines) if rule is None else None,
        rule,
    )


def test_an_ordinary_playlist_edited_by_hand_logs_its_new_list():
    before = a_list((SONG, digest("one")))
    after = a_list((SONG, digest("one")), (OTHER_SONG, digest("two")), content="v2")
    lines = [[SONG, digest("one")], [OTHER_SONG, digest("two")]]
    assert logged([before], [after]) == [(logs.PLAYLIST, [{"path": LIST, "lines": lines}])]


def test_a_playlists_bytes_changed_with_its_list_the_same_logs_nothing():
    before = a_list((SONG, digest("one")))
    assert logged([before], [a_list((SONG, digest("one")), content="#EXTINF changed")]) == []


def test_a_smart_playlists_rule_is_logged_and_the_songs_it_lists_never():
    before = a_list(rule={"rating": 4})
    songs_changed = a_list(rule={"rating": 4}, content="new songs")
    assert logged([before], [songs_changed]) == []
    rule_changed = a_list(rule={"rating": 5}, content="new rule")
    assert logged([before], [rule_changed]) == [
        (logs.RULE, [{"path": LIST, "rule": {"rating": 5}}])
    ]


def test_a_smart_playlist_made_ordinary_logs_its_rule_gone_and_its_list():
    before = a_list(rule={"rating": 4})
    after = a_list((SONG, digest("one")), content="plain")
    assert [k for k, _ in logged([before], [after])] == [logs.PLAYLIST, logs.RULE]


def test_a_new_playlist_travels_whole_and_one_that_cant_be_read_as_one_is_left_as_it_is():
    new = a_list((SONG, digest("one")))
    assert logged([], [new])[0][0] == logs.FILE
    unreadable = Row(LIST, 10, None, digest("garbled"))
    assert logged([new], [unreadable]) == []
    assert logged([unreadable], [new])[0][0] == logs.REPLACE  # not a playlist when it came


def test_a_scan_of_many_files_is_split_into_entries_under_the_split():
    many = [other(f"f/{i:05}.txt", str(i)) for i in range(400)]
    diff = difference({}, by_path(*many))
    size = sum(len(json.dumps(dict(c))) for c in diff.changes[0].changes)
    old = record.SPLIT
    try:
        record.SPLIT = size // 3
        split = difference({}, by_path(*many))
    finally:
        record.SPLIT = old
    assert len(diff.changes) == 1 and len(split.changes) >= 3
    assert [x for c in split.changes for x in c.changes] == list(diff.changes[0].changes)


def test_descriptions_say_what_and_how_many():
    tags = [{"path": "a", "fields": {"year": 1, "genre": 2, "title": 3, "album": 4}}]
    assert record._describe(logs.TAGS, tags) == "Album, Genre, Title and more on 1 song"
    assert record._describe(logs.MOVE, [{}, {}]) == "Moved: 2 files"


# the difference logged and landed gives back the folder the scan found


def landed(rows, diff):
    """The record's rows as the merge's folder, the difference's entries landed over it."""
    base = merge.Library({p: record_file(r) for p, r in rows.items()})
    log = logs.Log(OWN)
    entries = []
    for change in diff.changes:
        name = {"name": "Desktop"} if change.kind in logs.PLACING else {}
        e = log.make(ME, 1_765_465_200_000 + log.highest(OWN), change.kind, change.description,
                     change.changes, **name)  # fmt: skip
        log.add(e, 0)
        log.mark_applied(OWN, e.n)
        entries.append(e)
    return merge.land(base, entries)


def record_file(r):
    return merge.File(r.sha256 or whole(r.path), r.size, r.hash, dict(r.fields), r.nonsound)


def disk_ops():
    """A folder of songs and files, and what a person did to it outside MusiKata."""
    op = st.tuples(
        st.sampled_from(["tags", "outside", "move", "add", "delete", "replace", "case", "none"]),
        st.integers(0, 7),
        st.integers(0, 3),
    )
    return st.tuples(st.integers(1, 6), st.integers(0, 3), st.lists(op, max_size=8))


def a_folder(songs, files):
    rows = [
        Row(f"A{i % 2}/s{i}.flac", 10 + i, digest(f"audio {i}"), whole(f"A{i % 2}/s{i}.flac"),
            digest(f"ns {i}"), {"year": 2000 + i})
        for i in range(songs)
    ]  # fmt: skip
    rows += [other(f"A{i % 2}/f{i}.jpg", f"file {i}") for i in range(files)]
    return by_path(*rows)


def changed_folder(folder, ops):
    """`folder` with `ops` done to it; each op on a file by its place, a value from 0 to 3."""
    out = dict(folder)
    fresh = 0
    for kind, at, v in ops:
        if not out:
            break
        path = sorted(out)[at % len(out)]
        r = out[path]
        if kind == "tags" and r.song:
            out[path] = dataclasses.replace(r, fields={**r.fields, "year": 1990 + v})
        elif kind == "outside" and r.song:
            out[path] = dataclasses.replace(r, nonsound=digest(f"gain {v} {path}"),
                                            sha256=digest(f"outside {v} {path}"))  # fmt: skip
        elif kind == "move":
            to = f"B{v}/{os.path.basename(path)}"
            if to not in out:
                out[to] = dataclasses.replace(out.pop(path), path=to)
        elif kind == "add":
            fresh += 1
            p = f"N/new{fresh}-{v}.flac"
            out[p] = Row(p, 5, digest(f"new {p}"), whole(p), digest(f"ns {p}"), {"year": v})
        elif kind == "delete":
            del out[path]
        elif kind == "replace":
            if r.song:
                out[path] = dataclasses.replace(r, hash=digest(f"rip {v} {path}"),
                                                sha256=digest(f"rip whole {v} {path}"))  # fmt: skip
            else:
                out[path] = other(path, f"changed {v} {path}")
        elif kind == "case":
            to = path.upper()
            if to not in out:
                out[to] = dataclasses.replace(out.pop(path), path=to)
    return out


@settings(deadline=None)
@given(disk_ops())
@example(spec=(1, 0, [("replace", 0, 0), ("case", 0, 0)]))  # renamed beside a case twin missing
def test_the_difference_logged_and_landed_holds_every_file_the_scan_found(spec):
    """Whatever was done to a folder outside MusiKata, the scan's difference, logged and landed by
    the merge over the record, holds every file the scan found with its content, at its path or,
    where a file found missing still holds that path or its name in another case (missing isn't a
    delete), renamed beside it;
    and every file found missing is still in the library. The record taken is the folder."""
    songs, files, ops = spec
    before = a_folder(songs, files)
    after = changed_folder(before, ops)
    diff = difference(before, after, whole=whole)
    assert diff.rows == after and diff.waiting == ()
    out = landed(before, diff).library.files
    missing = {c["path"] for ch in diff.changes if ch.kind == logs.MISSING for c in ch.changes}
    content = {(f.ident, merge.canonical(f.fields)) for f in out.values()}
    for path, r in after.items():
        mine = (r.ident, merge.canonical(dict(r.fields)))
        f = out.get(path)
        if f is None or (f.ident, merge.canonical(f.fields)) != mine:
            held = {merge.name_key(m) for m in missing}  # one name, case set aside (A8.11)
            assert merge.name_key(path) in held and mine in content, (path, diff.changes)
            continue
        was = [b for b in before.values() if b.key == r.key]
        if was and was[0].fields == r.fields:  # its fields unchanged: outside's fingerprint lands
            assert f.nonsound == r.nonsound, (path, diff.changes)
    for path in missing:
        assert out[path].ident == before[path].ident


# ---------- the snapshot


def many_rows(n):
    return by_path(*(
        song(f"Artist {i // 50}/Album {i // 10}/{i:05} Song.flac", str(i), title=f"Song {i}" * 3)
        for i in range(n)
    ))  # fmt: skip


def a_snapshot(rows, values=None, seen=None):
    """A snapshot of a merge base holding `rows` (each with a whole hash) and `values`."""
    files = {p: merge.File(r.sha256 or whole(p), r.size, r.hash, dict(r.fields), r.nonsound, 0)
             for p, r in rows.items()}  # fmt: skip
    base = merge.Library(files, values or {("setting", "tags.history_days"): 90})
    seen = {THEIRS: (7, digest("theirs 7"))} if seen is None else seen
    return record.snapshot(LIBRARY, OWN, base, seen, {OWN: (3, digest("entry 3"))} | seen)


def test_a_snapshot_goes_in_messages_under_a_message_and_comes_back_whole():
    """The sender's merge base, its files with their whole hashes and its values, how far it holds
    each log and how far the sender had applied each, in parts of one id and format."""
    snap = a_snapshot(many_rows(6000), {("setting", "a"): 1, ("rule", "x.m3u8"): {"genre": "Pop"}})
    messages = parts(snap)
    assert len(messages) > 1
    assert {(m["format"], m["id"]) for m in messages} == {(record.FORMAT, snap.id)}
    reader, gather = wire.Reader(), Assembler()
    got = None
    for m in messages:
        assert len(wire.encode(m)) - wire.HEADER_BYTES <= wire.MAX_JSON
        (item,) = reader.feed(wire.encode(m))
        got = gather.feed(item)
        assert (got is None) == (m is not messages[-1])
    assert got == snap and all(r.sha256 for r in got.rows.values())
    assert got.base == merge.Library(
        {p: merge.File(r.sha256, r.size, r.hash, dict(r.fields), r.nonsound, 0)
         for p, r in sorted(got.rows.items())}, dict(snap.values))  # fmt: skip


def test_a_snapshots_id_is_its_content_so_two_snapshots_parts_never_mix():
    one, two = a_snapshot(many_rows(100)), a_snapshot(many_rows(101))
    assert one.id == a_snapshot(many_rows(100)).id != two.id
    a, b = parts(one, room=3000), parts(two, room=3000)
    gather = Assembler()
    gather.feed(a[0])
    with pytest.raises(RecordError, match="another snapshot"):
        gather.feed(b[1] | {"parts": a[0]["parts"]})


def test_a_snapshot_of_a_newer_format_is_refused_saying_to_update():
    (only,) = parts(a_snapshot({}))
    with pytest.raises(RecordError, match="newer format"):
        Assembler().feed(only | {"format": record.FORMAT + 1})


def test_a_snapshot_packs_each_message_to_its_room_and_an_empty_one_is_one_message():
    snap = a_snapshot(
        many_rows(300), {("list", f"p{i}.m3u8"): [["a", None]] * 20 for i in range(9)}
    )
    small = parts(snap, room=4000)
    assert all(record._size(m) <= 4000 for m in small) and len(small) > 5
    gather = Assembler()
    for m in small[:-1]:
        assert gather.feed(m) is None
    last = gather.feed(small[-1])
    assert last.rows == snap.rows and last.values == snap.values
    (only,) = parts(a_snapshot({}, {}))
    assert Assembler().feed(only).rows == {}


def test_a_row_or_a_value_past_what_a_message_carries_is_refused():
    big = song(lyrics="x" * 5000)
    with pytest.raises(RecordError, match="past what a message carries"):
        parts(a_snapshot(by_path(big)), room=4000)
    with pytest.raises(RecordError, match="past what a message carries"):
        parts(a_snapshot({}, {("list", "big.m3u8"): [["x" * 90, None]] * 50}), room=4000)


@pytest.mark.parametrize(
    "spoil",
    [
        lambda ms: [ms[1]],  # not the first
        lambda ms: [ms[0], ms[0]],  # a part twice
        lambda ms: [ms[0] | {"type": "records"}],
        lambda ms: [ms[0] | {"part": "0"}],
        lambda ms: [ms[0] | {"parts": 0}],
        lambda ms: [ms[0] | {"format": "1"}],
        lambda ms: [{k: v for k, v in ms[0].items() if k != "id"}],
        lambda ms: [ms[0], ms[1] | {"id": digest("another")}],
        lambda ms: [ms[0], ms[1] | {"library": computer_id(7)}],
        lambda ms: [ms[0], ms[1] | {"parts": 9}],
        lambda ms: [ms[0] | {"log": "x"}],
        lambda ms: [ms[0] | {"seen": {"x": 1}}],
        lambda ms: [ms[0] | {"upto": {"x": 1}}],
        lambda ms: [ms[0] | {"songs": "none"}],
        lambda ms: [ms[0] | {"values": {}}],
        lambda ms: [ms[0] | {"values": [["nowhere", "k", 1]]}],
        lambda ms: [ms[0] | {"values": [["setting", 3, 1]]}],
        lambda ms: [ms[0] | {"songs": [{"path": "../x", "hash": digest("x")}]}],
        lambda ms: [ms[0] | {"songs": [{"path": "x.flac", "hash": digest("x")}]}],  # no whole
        lambda ms: [ms[0], ms[1] | {"songs": ms[0]["songs"][:1]}],  # a path twice
    ],
)
def test_a_snapshot_message_that_isnt_the_next_part_of_one_is_refused(spoil):
    ms = parts(a_snapshot(many_rows(100)), room=3000)
    gather = Assembler()
    with pytest.raises(RecordError):
        for m in spoil(ms):
            gather.feed(m)


def test_a_copys_merge_base_holds_each_log_from_its_chains_base():
    log = logs.Log(OWN)
    log.begin(THEIRS, 7, digest("theirs 7"))
    log.add(logs.make(log_id(3), 1, logs.NONE, computer_id(3), 0, {}, logs.TAGS, "t", []), 0)
    assert record.bases(log) == {THEIRS: (7, digest("theirs 7"))}


def test_the_plan_fills_an_empty_folder_with_every_file_fetched():
    theirs = by_path(song(), other(), song(OTHER_SONG, "two"))
    p = plan(theirs, {})
    assert {r.path for r in p.fetch} == set(theirs) and not (p.agree or p.held or p.here)


def test_the_plan_agrees_holds_what_differs_and_offers_what_only_this_copy_holds():
    a, b = song(year=1), song(OTHER_SONG, "two", year=2)
    cover = other()
    mine = by_path(
        dataclasses.replace(a, nonsound=None),  # not worked out yet: agrees
        dataclasses.replace(b, fields={"year": 3}),  # differs in tags
        other("Moved/cover.jpg", "cover"),  # differs in place
        other("mine.txt", "only here"),
        song("Gone/x.flac", "xx"),
    )
    theirs = by_path(a, b, cover, other("theirs.txt", "only there"), song("Other/x.flac", "yy"))
    p = plan(theirs, mine)
    assert [t.path for t, _ in p.agree] == [SONG]
    assert {(h.theirs.path, h.mine.path, h.how) for h in p.held} == {
        (OTHER_SONG, OTHER_SONG, "tags"),
        (COVER, "Moved/cover.jpg", "place"),
    }
    assert {r.path for r in p.fetch} == {"theirs.txt", "Other/x.flac"}
    assert {r.path for r in p.here} == {"mine.txt", "Gone/x.flac"} and p.alone == ()
    back = plan(theirs, mine, back_in=True)
    assert back.alone == back.here == p.here


def test_two_files_at_one_path_and_names_one_in_case_or_unicode_form():
    p = plan(by_path(song(audio="theirs")), by_path(song(audio="mine")))
    assert [(h.how, h.mine.path) for h in p.held] == [("file", SONG)]
    nfd = "Björk/Jóga.flac"
    nfc = "Björk/Jóga.flac"
    p = plan(by_path(song(nfd)), by_path(song(nfc)))
    assert [(t.path, m.path) for t, m in p.agree] == [(nfd, nfc)] and not p.fetch
    p = plan(by_path(song(SONG.upper(), "x")), by_path(song(SONG, "x")))
    assert len(p.agree) == 1
    twins = by_path(song("a/Song.flac", "1"), song("a/song.flac", "2"))
    p = plan(twins, {})
    assert [r.path for r in p.fetch] == ["a/Song.flac"]
    assert [(h.theirs.path, h.mine, h.how) for h in p.held] == [("a/song.flac", None, "name")]
    p = plan(twins, by_path(song("a/SONG.flac", "1")))
    assert [h.how for h in p.held] == ["name"] and len(p.agree) == 1


@st.composite
def libraries(draw):
    """Two libraries from one pool of paths and contents: any overlap, case twins included."""
    names = ["a/x.flac", "a/X.flac", "b/y.flac", "c/z.jpg", "c/Z.JPG", "d/w.flac"]
    contents = ["1", "2", "3"]

    def lib():
        out = {}
        for p in draw(st.lists(st.sampled_from(names), unique=True)):
            c = draw(st.sampled_from(contents))
            out[p] = (
                other(p, c)
                if p.endswith(".jpg") or p.endswith(".JPG")
                else song(p, c, year=draw(st.integers(0, 1)))
            )
        return out

    return lib(), lib()


@settings(deadline=None)
@given(libraries())
def test_any_two_libraries_plan_deletes_nothing_and_overwrites_nothing(both):
    """The plan names each of the receiver's files once (agreed, held or only here: none deleted),
    each of the sender's once (fetched, agreed or held), and fetches only to a name the receiver
    doesn't hold and no other fetch takes, case and Unicode form set aside (none overwritten)."""
    theirs, mine = both
    p = plan(theirs, mine)
    mine_named = (
        [m.path for _, m in p.agree]
        + [h.mine.path for h in p.held if h.mine]
        + [r.path for r in p.here]
    )
    assert sorted(mine_named) == sorted(mine)
    theirs_named = (
        [r.path for r in p.fetch] + [t.path for t, _ in p.agree] + [h.theirs.path for h in p.held]
    )
    assert sorted(theirs_named) == sorted(theirs)
    fetched = [merge.name_key(r.path) for r in p.fetch]
    assert len(set(fetched)) == len(fetched)
    assert not set(fetched) & {merge.name_key(x) for x in mine}


def test_the_log_carries_on_from_the_snapshots_base():
    """A log held none of begun at the base: entries up to it passed by, the next taken; one held
    less or more counted applied up to it (a receiver that applied more keeps it, its entries
    landing over the base); a fingerprint not the one held there, or a log dropped here past the
    base, said, that log left."""
    a, b, c = log_id(5), log_id(6), log_id(7)
    sender = logs.Log(a)
    made = []
    for i in range(3):
        e = sender.make(computer_id(5), 1_765_465_200_000 + i, logs.TAGS, "t", [{"path": SONG}])
        sender.add(e, 0)
        sender.mark_applied(a, e.n)
        made.append(e)
    receiver = logs.Log(OWN)
    held = logs.make(b, 1, logs.NONE, computer_id(6), 0, {}, logs.TAGS, "t", [])
    receiver.add(held, 0)
    seen = {a: (2, made[1].fingerprint), b: (5, digest("b5")), OWN: (9, digest("own")),
            c: (1, digest("not held"))}  # fmt: skip
    receiver.add(logs.make(c, 1, logs.NONE, computer_id(7), 0, {}, logs.TAGS, "t", []), 0)
    d = log_id(8)
    receiver.begin(d, 9, digest("d9"))  # dropped here past the snapshot's base
    seen[d] = (4, digest("d4"))
    problems = carry_on(receiver, seen)
    assert problems == [
        f"{c} 1: the snapshot's isn't the entry held here",
        f"{d} 4: dropped here past the snapshot's base",
    ]
    assert receiver.check(made[0]) == logs.OLD and receiver.check(made[1]) == logs.DUPLICATE
    assert receiver.check(made[2]) == logs.NEW
    assert receiver.applied[a] == 2 and receiver.applied[b] == 5 and OWN not in receiver.applied
    assert c not in receiver.applied


# ---------- 50,000 songs


@pytest.mark.speed
@pytest.mark.slow
def test_50000_songs_are_differenced_sent_and_planned_in_seconds():
    """A library of 50,000 songs: a scan finding a tenth moved and a seventh retagged, the record
    sent as a snapshot and gathered, and the plan against the same library, each under 5 seconds
    of the process's CPU time (each takes under one)."""
    rows = {}
    for i in range(50_000):
        p = f"Artist {i // 500}/Album {i // 12}/{i:05} Song.flac"
        fields = {"title": f"Song {i}", "artist": f"Artist {i // 500}", "year": 2000 + i % 20}
        rows[p] = Row(p, 30_000_000, digest(str(i)), None, digest(f"n{i}"), fields)
    scanned = {}
    for i, (p, r) in enumerate(rows.items()):
        to = "Moved/" + p if i % 10 == 0 else p
        fields = {**r.fields, "year": 1999} if i % 7 == 0 else r.fields
        scanned[to] = dataclasses.replace(r, path=to, fields=fields)
    start = time.process_time()
    diff = difference(rows, scanned)
    took = time.process_time() - start
    assert {c.kind: len(c.changes) for c in diff.changes} == {logs.MOVE: 5000, logs.TAGS: 7143}
    assert took < 5, took
    sent = {p: dataclasses.replace(r, sha256=whole(p)) for p, r in diff.rows.items()}
    snap = a_snapshot(sent)
    start = time.process_time()
    gather = Assembler()
    for m in parts(snap):
        got = gather.feed(m)
    took = time.process_time() - start
    assert got.rows == snap.rows and len(got.rows) == len(sent) and took < 5, took
    start = time.process_time()
    p = plan(got.rows, scanned)
    took = time.process_time() - start
    assert len(p.agree) == 50_000 and took < 5, took


# ---------- the simulation


def a_sim(copies=3, seed=1, empty=()):
    from syncsim import PATHS, Sim

    sim = Sim(copies, seed=seed, skew_ms=60_000)
    sim.found(0)
    for j in range(1, copies):
        sim.pair(0, j)
    base = merge.Library({PATHS[0]: sounding("a", year=1), PATHS[1]: sounding("b", year=2)})
    sim.start(base, empty=empty)
    for i in empty:
        sim.cut(i)
    sim.connect_all()
    sim.run()
    return sim


def sounding(content, **fields):
    """A song with its non-sound fingerprint worked out."""
    return dataclasses.replace(song_file(content, **fields), nonsound=digest(content + " ns"))


def contents(library):
    return {p: (f.ident, f.sha256, merge.canonical(f.fields), f.nonsound)
            for p, f in library.files.items()}  # fmt: skip


def test_a_scan_logs_what_changed_on_disk_and_every_copy_lands_it():
    """Copy 0's scan finds a tag edit, a change outside MusiKata's fields, a move, a new song, a
    new cover, a song gone: its entries land on every copy, its disk is as scanned, the others
    keep the song gone (missing isn't a delete), and every record is its copy's disk."""
    from syncsim import PATHS

    sim = a_sim()
    disk = dict(sim.disk(0).files)
    a, b = PATHS[0], PATHS[1]
    disk[a] = dataclasses.replace(disk[a], fields={"year": 1, "title": "Tidewater"})
    disk["Moved/b.flac"] = disk.pop(b)
    disk["New/n.flac"] = sounding("brand new", title="N")
    disk["New/cover.jpg"] = merge.File(digest("cover bytes"), 9)
    diff = sim.scan(0, disk)
    assert [c.kind for c in diff.changes] == [logs.MOVE, logs.TAGS, logs.FILE]
    sim.heal()
    assert contents(sim.disk(0)) == contents(merge.Library(disk))
    for c in sim.copies:
        assert contents(c.folder) == contents(merge.Library(disk)) and c.lost == []
    disk2 = dict(disk)
    disk2["Moved/b.flac"] = dataclasses.replace(disk["Moved/b.flac"], nonsound=digest("gain"),
                                                sha256=digest("gain whole"))  # fmt: skip
    del disk2["New/n.flac"]
    diff = sim.scan(0, disk2)
    assert [c.kind for c in diff.changes] == [logs.OUTSIDE, logs.MISSING]
    sim.heal()
    assert contents(sim.disk(0)) == contents(merge.Library(disk2))
    for c in sim.copies[1:]:
        assert "New/n.flac" in c.folder.files
        assert c.folder.files["Moved/b.flac"].nonsound == digest("gain")

    def kept(r):  # a song's whole hash, kept only while known (a tag written here forgets it)
        return dataclasses.replace(r, added=None, sha256=None if r.song else r.sha256)

    for i, c in enumerate(sim.copies):
        undated = {p: kept(r) for p, r in rows_of(sim.disk(i))}
        assert {p: kept(r) for p, r in c.record.rows.items()} == undated
        assert c.record.n == c.log.highest(c.log.own)


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_a_newcomer_filled_from_a_snapshot_ends_as_the_others_logging_nothing(seed):
    """A newcomer with an empty folder, kept apart while the others change and scan, fills from
    a copy's snapshot: every file it lacked fetched, nothing logged on either side for them, its
    log carried on from the snapshot's positions; the entries after it then come as any, and it
    ends holding what every copy holds."""
    from syncsim import PATHS

    sim = a_sim(3, seed, empty=(2,))
    sim.random_changes(6, copies=[0, 1])
    sim.heal(without=(2,))
    disk = dict(sim.disk(1).files)
    disk["New/scanned.flac"] = song_file("scanned", title="S")
    sim.scan(1, disk)
    sim.heal(without=(2,))
    made_before = {c.n: c.log.highest(c.log.own) for c in sim.copies}
    sim.fill(2, 1)
    assert sim.copies[2].folder.files == {}  # waiting on the entries its sender keeps
    sim.heal()
    p = sim.copies[2].fill_plan
    assert {r.path for r in p.fetch} == set(sim.copies[1].folder.files) and not p.held
    assert {c.n: c.log.highest(c.log.own) for c in sim.copies} == made_before
    files = sorted(sim.copies[0].folder.files)
    sim.edit(0, files[0], year=1234)
    sim.add(2, PATHS[3] + ".new.flac", "from the newcomer", year=5)
    sim.heal()
    views = [contents(c.folder) for c in sim.copies]
    assert views[0] == views[1] == views[2], sim.log
    assert sim.copies[2].lost == []


def _fill_world(seed, apart):
    """Two old copies change, synced for a while then (when `apart`) cut off from each other; a
    newcomer fills from copy 1's snapshot at that moment; everything then syncs."""
    sim = a_sim(3, seed, empty=(2,))
    sim.random_changes(6, copies=[0, 1])
    sim.heal(without=(2,))
    if apart:
        sim.cut(0)
        sim.cut(1)
    sim.random_changes(6, copies=[0, 1])
    if not apart:
        sim.heal(without=(2,))
    sim.fill(2, 1)
    sim.heal()
    return sim


@pytest.mark.slow
@settings(deadline=None)
@given(st.integers(0, 10_000), st.booleans())
def test_a_newcomer_filled_at_any_moment_ends_as_the_others_with_their_listings(seed, apart):
    """A8.10's snapshot is the sender's merge base, so the newcomer lands the same entries over
    the same base as every copy: whatever was made apart when the snapshot was cut (a year set
    two ways, a trash against an edit, a move two ways, a song another copy's scan found
    missing), the newcomer ends holding what the others hold, with the same listings, losing
    nothing. (Its rows the sender's current ones, it differed in 108 worlds of 300 cut apart, and
    its listings in 177 of 300 cut in sync.)"""
    sim = _fill_world(seed, apart)
    views = [contents(c.folder) for c in sim.copies]
    assert views[0] == views[1] == views[2], sim.log

    def listed(c):
        return sorted((x.field, str(x.song), x.items) for x in c.outcome.conflicts)

    assert listed(sim.copies[2]) == listed(sim.copies[1]) == listed(sim.copies[0])
    assert all(c.lost == [] for c in sim.copies)


@pytest.mark.parametrize("apart", [False, True])
def test_a_newcomer_filled_from_a_sender_behind_another_copy_ends_as_the_others(apart):
    """One fixed world of each kind on every run: seed 4, cut apart, left the newcomer lacking a
    file the others held when the snapshot sent the sender's rows."""
    sim = _fill_world(4, apart)
    views = [contents(c.folder) for c in sim.copies]
    assert views[0] == views[1] == views[2], sim.log


def test_a_copy_filled_while_holding_files_keeps_those_that_differ_or_only_it_holds():
    """Compared back in, a copy holds one song alike, one with another year and one only it holds:
    the one alike agrees, the one that differs is held where it is (its changes waiting behind the
    comparison) and the one only it holds stays, listed on it alone: both counted, never left out
    of the model (they were, uncounted)."""
    from syncsim import PATHS, Sim

    a, b = PATHS[0], PATHS[1]
    sim = Sim(2, seed=1, skew_ms=0)
    sim.found(0)
    sim.pair(0, 1)
    sim.start(merge.Library({a: sounding("a", year=1), b: sounding("b", year=2)}))
    c = sim.copies[1]
    mine = {a: sounding("a", year=1), b: sounding("b", year=1977), "Mine/only.flac": sounding("m")}
    c.folder, c.disk.files = merge.Library(mine), dict(mine)
    c.record = record.fresh(LIBRARY, c.log.own, c.computer)
    sim.fill(1, 0, back_in=True)
    sim.heal()
    p = c.fill_plan
    assert [t.path for t, _ in p.agree] == [a] and [(h.theirs.path, h.how) for h in p.held] == [
        (b, "tags")]  # fmt: skip
    assert [r.path for r in p.alone] == ["Mine/only.flac"]
    assert sorted(c.apart) == sorted([b, "Mine/only.flac"]) and c.apart[b] == mine[b]
    assert c.lost == [] and c.disk.files == mine  # nothing written over, nothing left out
    assert c.set_aside.changes[b, mine[b].hash].reason == "listing"
