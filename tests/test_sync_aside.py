"""Changes set aside (src/musikata_core/sync/aside.py; A8.17, R20.16): each reason from the error
a step met (in use on Windows, read-only, no trash, a name, any other); a song set aside, tried
again and failing (its first failure kept, its tries counted), made at last (cleared), held by a
first pairing's listing until settled; tried again at start, after a scan, on Retry (all, or some
rows) and as a song stops playing, never one a listing holds; failing for 23:59 and 24:01 hours
(listed from 24:00); made moot by a later entry; and `aside.json` missing, broken, newer, cut
short, of every wrong shape, with fields this version doesn't know, read and written back.

Why: a change that can't be made now must neither be lost nor block the rest; it waits, with the
song's later changes behind it, and is said once it has waited a day (testing.md, "Shapes":
`sync.aside`)."""

import errno
import json

import pytest
from fakes import root_json

from musikata_core.sync import aside as asides
from musikata_core.sync import store
from musikata_core.sync.aside import DAY_MS, Aside, Change

T = 1_765_465_200_000
S1, S2 = ("A/01.flac", "a" * 64), ("B/02.flac", "b" * 64)


@pytest.fixture(autouse=True)
def rooted(tmp_path):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    root_json(tmp_path)


def winerror(code, number=errno.EACCES):
    e = OSError(number, "denied")
    e.winerror = code
    return e


@pytest.mark.parametrize(("error", "platform", "reason"), [
    (winerror(32), "win32", asides.IN_USE),  # a sharing violation
    (winerror(33), "win32", asides.IN_USE),  # a lock violation
    (PermissionError(errno.EACCES, "denied"), "win32", asides.IN_USE),
    (OSError(errno.EBUSY, "busy"), "linux", asides.IN_USE),
    (OSError(errno.ETXTBSY, "text file busy"), "linux", asides.IN_USE),
    (PermissionError(errno.EACCES, "denied"), "linux", asides.READ_ONLY),
    (PermissionError(errno.EPERM, "not permitted"), "darwin", asides.READ_ONLY),
    (OSError(errno.EROFS, "read-only file system"), "linux", asides.READ_ONLY),
    (asides.CantTrash(errno.EIO, "no trash"), "linux", asides.NO_TRASH),
    (OSError(errno.EINVAL, "invalid argument"), "win32", asides.NAME),
    (OSError(errno.ENAMETOOLONG, "name too long"), "linux", asides.NAME),
    (OSError(errno.EILSEQ, "illegal byte sequence"), "darwin", asides.NAME),
    (winerror(123, errno.EIO), "win32", asides.NAME),  # ERROR_INVALID_NAME
    (OSError(errno.EIO, "input/output error"), "linux", asides.FAILED),
    (OSError("no errno at all"), "linux", asides.FAILED),
])  # fmt: skip
def test_each_reason_from_the_error_a_step_met(error, platform, reason):
    got, detail = asides.reason_of(error, platform)
    assert got == reason and detail


def test_a_song_set_aside_tried_again_counts_its_tries_and_keeps_when_it_first_failed():
    a = Aside().put(S1, asides.IN_USE, "busy", T)
    assert a.holds(S1) and not a.holds(S2)
    a = a.put(S1, asides.READ_ONLY, "denied", T + 60_000)
    c = a.changes[S1]
    assert (c.reason, c.detail, c.since, c.tried, c.tries) == (asides.READ_ONLY, "denied", T,
                                                                T + 60_000, 2)  # fmt: skip
    assert a.cleared({S1}).changes == {}


def test_tried_again_at_start_after_a_scan_on_retry_and_as_a_song_stops_playing():
    a = Aside().put(S1, asides.IN_USE, "", T).put(S2, asides.NAME, "", T)
    a = a.hold(("C/03.flac", "c" * 64), "listing", T)
    for why in (asides.START, asides.SCAN, asides.RETRY):
        assert a.due(why) == {S1, S2}  # never one a listing holds
    assert a.due(asides.RETRY, [S2[0]]) == {S2}  # Retry on one row
    assert a.due(asides.STOPPED, [S1[0]]) == {S1}
    assert a.due(asides.STOPPED) == frozenset()


@pytest.mark.parametrize(("waited", "listed"), [
    (DAY_MS - 60_000, False),  # 23:59
    (DAY_MS, True),
    (DAY_MS + 60_000, True),  # 24:01
])  # fmt: skip
def test_a_change_failing_for_a_day_is_listed(waited, listed):
    a = Aside().put(S1, asides.IN_USE, "", T).put(S1, asides.IN_USE, "", T + waited)
    a = a.hold(S2, "listing", T)  # a listing's hold is listed as the listing, not here
    assert [c.song for c in a.listed(T + waited)] == ([S1] if listed else [])


def test_a_song_no_copy_and_no_trash_holds_is_listed_couldnt_apply_at_once():
    """Decision 2 (Dec 12): its bytes are nowhere: nothing a day would change, so it is listed
    at once; tried again as any (a copy may hold it by then)."""
    a = Aside().put(S1, asides.UNHELD, "no copy holds it, nor any trash", T)
    assert [c.song for c in a.listed(T)] == [S1] and a.due(asides.SCAN) == {S1}
    assert asides.from_file(asides.to_file(a)).changes[S1].reason == asides.UNHELD


def test_a_song_a_listing_holds_waits_until_it_is_settled_and_stays_through_moot():
    a = Aside().hold(S1, "L1", T).hold(S2, "L2", T)
    assert a.moot(set()).changes.keys() == {S1, S2}
    assert a.released({"L1"}).changes.keys() == {S2}


def test_a_change_a_later_entry_left_nothing_to_make_of_is_dropped():
    a = Aside().put(S1, asides.IN_USE, "", T).put(S2, asides.IN_USE, "", T)
    assert a.moot({S2}).changes.keys() == {S2}


def test_aside_json_written_and_read_back_the_same():
    a = Aside().put(S1, asides.IN_USE, "it is open in another program", T)
    a = a.put(S1, asides.IN_USE, "it is open in another program", T + 5).hold(S2, "L2", T)
    doc = asides.to_file(a)
    assert doc["format"] == 1 and len(doc["changes"]) == 2
    assert asides.from_file(json.loads(json.dumps(doc))) == a
    assert asides.from_file(None) == Aside()


def test_fields_it_doesnt_know_are_kept_the_files_and_each_changes():
    doc = asides.to_file(Aside().put(S1, asides.IN_USE, "", T))
    doc["later"] = {"x": 1}
    doc["changes"][0]["why_more"] = "a newer version's"
    back = asides.from_file(doc)
    assert back.extra == {"later": {"x": 1}}
    assert back.changes[S1].extra == {"why_more": "a newer version's"}
    assert asides.to_file(back) == doc


def test_a_newer_versions_reason_is_tried_again_as_any():
    doc = asides.to_file(Aside().put(S1, asides.IN_USE, "", T))
    doc["changes"][0]["reason"] = "quarantined"
    assert asides.from_file(doc).changes[S1].reason == asides.FAILED


GOOD = {"path": S1[0], "hash": S1[1], "reason": "in use", "since": "2025-12-11T15:00:00.000Z",
        "tried": "2025-12-11T15:00:00.000Z", "tries": 1}  # fmt: skip


@pytest.mark.parametrize("bad", [
    "not a change",
    {k: v for k, v in GOOD.items() if k != "path"},
    GOOD | {"path": ""},
    GOOD | {"hash": 3},
    GOOD | {"reason": None},
    GOOD | {"detail": 3},
    GOOD | {"since": "yesterday"},
    GOOD | {"tried": None},
    GOOD | {"tries": 0},
    GOOD | {"tries": "2"},
    GOOD | {"tries": True},
    GOOD | {"listing": 3},
    GOOD | {"reason": "listing"},  # a listing's hold naming no listing
])  # fmt: skip
def test_a_change_not_of_its_shape_is_kept_as_it_is_and_said(bad):
    doc = {"format": 1, "changes": [bad, GOOD]}
    a = asides.from_file(doc)
    assert a.changes.keys() == {S1} and a.unread == (bad,) and len(a.problems) == 1
    assert asides.to_file(a)["changes"][-1] == bad  # written back as it was


def test_a_song_named_twice_is_read_as_the_later():
    later = GOOD | {"tries": 3}
    assert asides.from_file({"changes": [GOOD, later]}).changes[S1].tries == 3


def test_changes_that_arent_a_list_make_the_file_broken():
    a = asides.from_file({"format": 1, "changes": {"a": 1}, "kept": True})
    assert not a.whole and a.changes == {} and a.extra == {"kept": True}


# ---------- aside.json on a disk (store)


def test_aside_json_missing_written_and_read_back(tmp_path):
    root = str(tmp_path)
    found = store.load_aside(root)
    assert found.state == store.MISSING and found.kept == Aside()
    a = Aside().put(S1, asides.IN_USE, "busy", T)
    assert store.save_aside(root, found, a) == ""
    again = store.load_aside(root)
    assert again.state == store.OK and again.kept == a


@pytest.mark.parametrize("text", ["", '{"format": 1, "changes": [', "[]", '{"changes": {}}'])
def test_aside_json_broken_or_cut_short_is_set_aside_before_one_is_written(tmp_path, text):
    root = str(tmp_path)
    path = store.aside_path(root)
    (tmp_path / ".musikata" / "sync").mkdir(parents=True)
    with open(path, "w") as f:
        f.write(text)
    found = store.load_aside(root)
    assert found.state == store.BROKEN and found.writable
    assert store.save_aside(root, found, Aside().put(S1, asides.IN_USE, "", T)) == ""
    with open(path + store.BROKEN_SUFFIX) as f:
        assert f.read() == text
    assert store.load_aside(root).kept.holds(S1)


def test_aside_json_newer_is_read_and_never_written(tmp_path):
    root = str(tmp_path)
    (tmp_path / ".musikata" / "sync").mkdir(parents=True)
    doc = asides.to_file(Aside().put(S1, asides.IN_USE, "", T)) | {"format": 2}
    with open(store.aside_path(root), "w") as f:
        json.dump(doc, f)
    found = store.load_aside(root)
    assert found.state == store.NEWER and found.kept.holds(S1) and not found.writable
    assert "isn't written over" in store.save_aside(root, found, Aside())
    with open(store.aside_path(root)) as f:
        assert json.load(f) == doc


def test_aside_json_that_cant_be_set_aside_or_written_says_why(tmp_path, monkeypatch):
    root = str(tmp_path)
    (tmp_path / ".musikata" / "sync").mkdir(parents=True)
    with open(store.aside_path(root), "w") as f:
        f.write("broken")
    found = store.load_aside(root)

    def refuse(*args):
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(store.os, "replace", refuse)
    assert "can't be set aside" in store.save_aside(root, found, Aside())
    monkeypatch.undo()
    monkeypatch.setattr(store, "write_json", lambda *args: False)
    assert "couldn't be written" in store.save_aside(root, store.load_aside(root), Aside())


def test_the_changes_dataclass_names_its_song():
    assert Change("a", "b" * 64, asides.NAME).song == ("a", "b" * 64)


def test_a_runs_songs_set_aside_at_once_and_one_kept_under_its_new_name():
    """`put_all` is `put` of each at once (one sort of the changes, not one per song: 20,000
    failing steps were 53 s); `rekey` keeps a song moved since under its new name, its first
    failure and tries as they were."""
    one, two = ("a/1.flac", "h1"), ("a/2.flac", "h2")
    a = asides.Aside().put(one, asides.IN_USE, "busy", 10)
    b = a.put_all({one: (asides.READ_ONLY, "ro"), two: (asides.FAILED, "x")}, 20)
    assert b == a.put(one, asides.READ_ONLY, "ro", 20).put(two, asides.FAILED, "x", 20)
    assert a.put_all({}, 30) is a
    moved = b.rekey(one, ("b/1.flac", "h1"))
    c = moved.changes["b/1.flac", "h1"]
    assert (c.path, c.since, c.tries) == ("b/1.flac", 10, 2) and one not in moved.changes
    assert b.rekey(("nowhere", "h"), ("x", "h")) is b
