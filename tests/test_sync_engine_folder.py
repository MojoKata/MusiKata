"""Sync running for real (src/musikata_core/sync/engine.py's folder part, folder.py; A8.1, A8.10,
A8.12 to A8.14, R20.13 to R20.18): two engines in one process, each on its own sync thread over
real TLS 1.3 on loopback, each on a music folder of real WAV files: paired, the empty folder
filled from the founder's snapshot, a tag edit found by a scan going each way, a crash mid-batch
recovered as the engine starts again; and the folder's edges alone (the scan's read from its last
read, a song's fields written, the values kept beside the files written into their stores).

Why: the logic is the replica's, tested over fakes; these show the edges carry it: the frames
through the sessions, the batches and scans on the folder's thread, the files on the disk
(testing.md, "Sync": "a few runs of two MusiKata cores over real TLS on loopback")."""

import contextlib
import dataclasses
import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from fakes import root_json, wav
from test_sync_engine import (  # noqa: F401 (fixtures)
    IDS,
    LIB,
    ShiftClock,
    make,
    music,
    pair_by_address,
    port_of,
    wait_until,
)
from waits import WAIT_S

from musikata_core import db, scanner, settings
from musikata_core.sync import apply, claim, folder, listings, merge, record, replica, store
from musikata_core.sync import journal as journals
from musikata_core.sync import log as logs
from musikata_core.sync.engine import CLOSE
from musikata_core.sync.record import Row
from musikata_core.tags import TagReadError
from musikata_core.tags import read as read_tags
from musikata_core.tags.safe import save as save_tags

slow = pytest.mark.slow
pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
SONGS = (
    "Lumen Drift/Glass Harbor/01 Tidewater.wav",
    "Lumen Drift/Glass Harbor/02 Neap.wav",
    "Gull/03 Gull.wav",
)


def later():
    """A wall clock well past the files a test just wrote: their times are past the disk's tick,
    so the reader keeps their reads (`folder.TICK_NS`)."""
    import time

    return time.time_ns() + 60 * 10**9


def trasher(tmp_path, who):
    """A trash of its own for an engine: a file moved there, where it went said."""
    where = tmp_path / who / "trash"

    def trash(full):
        where.mkdir(parents=True, exist_ok=True)
        to = where / f"{len(os.listdir(where))}-{os.path.basename(full)}"
        shutil.move(full, to)
        return str(to)

    return trash


def songs_of(root):
    """Each song's title and year, as the folder holds them now (a file sync moves while it is
    read: read again)."""
    for _ in range(50):
        out = {}
        try:
            for seen in scanner.walk(root):
                tags, _ = read_tags(scanner.full_path(root, seen.path))
                out[seen.path] = (tags.title, tags.year)
        except OSError, TagReadError:
            continue
        return out
    raise AssertionError("the folder never stood still")


def advancing(e, condition, step=61.0):
    """Waits for `condition`, moving the engines' one clock on a minute at a time (a file stands
    a minute before it is offered), every engine ticked on the way."""
    for _ in range(int(WAIT_S * 5)):
        if wait_until(condition, 0.2):
            return True
        left = step
        while left > 0:
            e.clock.offset += min(left, 20.0)
            left -= 20.0
            for x in ENGINES:
                with contextlib.suppress(RuntimeError):
                    x.call(x.net.tick)
    return condition()


ENGINES = []


CLOCK = ShiftClock()


@pytest.fixture(autouse=True)
def one_clock():
    """Every engine of a test on one clock, moved together (no copy's clock seen off)."""
    CLOCK.offset = 0.0
    ENGINES.clear()
    yield
    ENGINES.clear()


def engine(make, who, folder=None, **kw):  # noqa: F811
    e = make(who, folder, clock=CLOCK, **kw)
    ENGINES.append(e)
    return e


def paired_with_songs(make, tmp_path):  # noqa: F811
    studio_folder = music(tmp_path, "Studio", LIB)
    for i, path in enumerate(SONGS):
        wav(os.path.join(studio_folder.root, path), i + 1, title=f"Song {i + 1}")
    studio = engine(make, "Studio", studio_folder, trash=trasher(tmp_path, "Studio"))
    laptop = engine(make, "Laptop", trash=trasher(tmp_path, "Laptop"))
    pair_by_address(studio, laptop, "Studio", "Laptop")
    studio.answer(CLOSE)
    laptop.answer(CLOSE)
    return studio, laptop


@slow
def test_paired_an_empty_folder_fills_and_an_edit_goes_each_way(make, tmp_path):  # noqa: F811
    """R20.18, R20.13, R20.16: the newcomer takes the founder's snapshot and fetches every song;
    a tag written on either is found by its scan and lands on the other."""
    studio, laptop = paired_with_songs(make, tmp_path)
    s_root, l_root = studio._root.root, laptop._root.root
    assert advancing(studio, lambda: songs_of(l_root) == songs_of(s_root))
    assert wait_until(
        lambda: laptop.state().folder is not None and laptop.state().folder.files_left == 0
    )
    save_tags(os.path.join(l_root, SONGS[0]), {"year": 2001}, audio_hash=scanner.audio_hash)
    laptop.scan()
    assert advancing(studio, lambda: songs_of(s_root)[SONGS[0]] == ("Song 1", 2001))
    save_tags(os.path.join(s_root, SONGS[1]), {"title": "Neap Tide"}, audio_hash=scanner.audio_hash)
    studio.scan()
    assert advancing(laptop, lambda: songs_of(l_root)[SONGS[1]][0] == "Neap Tide")
    assert songs_of(l_root) == songs_of(s_root)
    names = {
        e for e in os.listdir(os.path.join(s_root, ".musikata", "history")) if e.endswith(".json")
    }
    assert names  # "From Laptop: …" on Studio
    shown = studio.state().folder
    assert shown is not None and any(line.connected for line in shown.lines)
    assert "From Laptop" in shown.last


class Crash(BaseException):
    """The folder's thread stopping dead mid-batch."""


@slow
def test_a_crash_mid_batch_is_recovered_when_the_engine_starts_again(make, tmp_path):  # noqa: F811
    """A8.13: a batch dying after batch.json is written leaves it; the next start recovers it
    and the folder ends as the other's."""
    calls = []

    def crash(full, fields):
        calls.append(full)
        raise Crash("the computer went off")

    studio, laptop = paired_with_songs(make, tmp_path)
    s_root, l_root = studio._root.root, laptop._root.root
    assert advancing(studio, lambda: songs_of(l_root) == songs_of(s_root))
    laptop.close()
    ENGINES.remove(laptop)
    again = engine(
        make, "Laptop", laptop._root, trash=trasher(tmp_path, "Laptop"), write_tags=crash
    )
    again.add_address("127.0.0.1", port_of(studio))
    save_tags(os.path.join(s_root, SONGS[2]), {"year": 1999}, audio_hash=scanner.audio_hash)
    studio.scan()
    batch = os.path.join(store.sync_dir(l_root), apply.BATCH_FILE)
    assert advancing(studio, lambda: calls and os.path.exists(batch))
    again.close()
    ENGINES.remove(again)
    third = engine(make, "Laptop", laptop._root, trash=trasher(tmp_path, "Laptop"))
    third.add_address("127.0.0.1", port_of(studio))
    assert advancing(studio, lambda: songs_of(l_root)[SONGS[2]] == ("Song 3", 1999))
    assert wait_until(lambda: not os.path.exists(batch))
    assert third.state().error == "" or "Crash" not in third.state().error


# ---------- the folder's edges alone


@pytest.mark.realdisk
def test_the_scans_read_comes_from_the_last_read_while_size_and_time_hold(tmp_path):
    """M8: a file's tags and audio are read again only when its size or time changed."""
    reads = []
    root = tmp_path / "music"
    wav(str(root / "a.wav"), 1, title="A")
    look = folder.Reader(str(root))
    counted = folder.Reader(str(root), lambda p: reads.append(p) or look._look(p), now_ns=later)
    first = counted("a.wav")
    assert counted("a.wav") == first and reads == ["a.wav"]
    save_tags(str(root / "a.wav"), {"title": "B"}, audio_hash=scanner.audio_hash)
    assert counted("a.wav").fields["title"] == "B" and len(reads) == 2
    assert counted("gone.wav") is None
    assert counted.full(str(root / "a.wav")).fields["title"] == "B"


@pytest.mark.realdisk
def test_a_restart_reads_nothing_for_the_files_unchanged_since_the_last_scan(tmp_path):
    """A8.12 (decision 2 of Dec 12): the scan's reads kept in the index (`sync_read`), so the
    reader a restart makes reads only a file changed since; a file gone is taken out, and a
    kept read that can't be read back is read again."""
    root = tmp_path / "music"
    for i, name in enumerate(("a.wav", "b.wav", "c.wav")):
        wav(str(root / name), i + 1, title=name)
    (root / "notes.txt").write_text("hi")
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        first = folder.Reader(str(root), reads=folder.Reads(index), now_ns=later)
        rows = folder.scan_rows(str(root), (), first)
        first.scanned(rows)
        assert first.looked == 4
        again = folder.Reader(str(root), reads=folder.Reads(index), now_ns=later)  # the restart
        assert folder.scan_rows(str(root), (), again) == rows and again.looked == 0
        save_tags(str(root / "b.wav"), {"title": "B"}, audio_hash=scanner.audio_hash)
        os.remove(root / "c.wav")
        changed = folder.scan_rows(str(root), (), again)
        assert again.looked == 1 and changed["b.wav"].fields["title"] == "B"
        again.scanned(changed)
        kept = dict(index.read().execute("SELECT path, row FROM sync_read").fetchall())
        assert sorted(kept) == ["a.wav", "b.wav", "notes.txt"]
        assert json.loads(kept["b.wav"])["fields"]["title"] == "B"
        index.write(lambda c: c.execute("UPDATE sync_read SET row = '{' WHERE path = 'a.wav'"))
        index.write(lambda c: None).result()
        third = folder.Reader(str(root), reads=folder.Reads(index), now_ns=later)
        assert folder.scan_rows(str(root), (), third) == changed and third.looked == 1
    finally:
        index.close()


def test_kept_reads_that_cant_be_reached_are_read_again_and_said(tmp_path, caplog):
    """The index failing (a disk error, a table gone): every file is read again, and a read not
    kept is said; the scan goes on either way."""

    class Broken:
        def read(self):
            raise sqlite3.OperationalError("no such table: sync_read")

        def write(self, fn):
            raise sqlite3.OperationalError("disk I/O error")

    reads = folder.Reads(Broken())
    assert reads.load() == {}
    reads.save({}, ["a.wav"])
    assert "read again" in caplog.text and "couldn't be kept" in caplog.text


@pytest.mark.realdisk
def test_a_songs_rating_kept_in_ratings_json_is_read_and_written_there(tmp_path):
    """R10.3: a WAV holds no rating: the batch writes it to ratings.json, and the scan reads it
    from there, so no scan logs it cleared."""
    root = tmp_path / "music"
    (root / ".musikata").mkdir(parents=True)
    wav(str(root / "a.wav"), 1, title="A")
    write = folder.tag_writer(str(root), lambda: "2026-12-12T00:00:00.000Z")
    write(str(root / "a.wav"), {"title": "A", "rating": 4})
    row = folder.Reader(str(root))("a.wav")
    assert row.fields["rating"] == 4 and row.fields["title"] == "A"
    assert folder.kept_apart("a.wav", True) and not folder.kept_apart("a.txt", True)


@pytest.mark.realdisk
@pytest.mark.parametrize(
    "scope, key, value, check",
    [
        (
            merge.SETTING,
            "tags.history_days",
            30,
            lambda root: (
                settings.parse_root(settings.read_root(settings.root_path(root))[0]).data["tags"][
                    "history_days"
                ]
                == 30
            ),
        ),
        (
            merge.EXCLUDED,
            "Live",
            True,
            lambda root: os.path.exists(os.path.join(root, "Live", ".musikataignore")),
        ),
        (
            merge.EXCLUDED,
            "Studio",
            False,
            lambda root: not os.path.exists(os.path.join(root, "Studio", ".musikataignore")),
        ),
        (
            merge.LIST,
            "Lists/Mix.m3u8",
            [["Gull/03 Gull.wav", None]],
            lambda root: "../Gull/03 Gull.wav" in Path(root, "Lists/Mix.m3u8").read_text(),
        ),
        (
            merge.RULE,
            "Best.m3u8",
            {"format": 1, "rating": 4},
            lambda root: (
                '#MUSIKATA-RULE:{"format":1,"rating":4}' in Path(root, "Best.m3u8").read_text()
            ),
        ),
        (merge.COLOR, "c", "teal", lambda root: True),
    ],
)
def test_each_value_kept_beside_the_files_is_written_into_its_store(
    tmp_path, scope, key, value, check
):
    """A8.13: a landed value written into this copy's own store, never through the journal; the
    files it changed named, to be read again into the record."""
    root = tmp_path / "music"
    (root / ".musikata").mkdir(parents=True)
    (root / "Live").mkdir()
    (root / "Studio").mkdir()
    (root / "Studio" / ".musikataignore").write_text("")
    (root / "Lists").mkdir()
    (root / "Lists" / "Mix.m3u8").write_text("#EXTM3U\n#EXTINF:12,Old\n../Gull/03 Gull.wav\n")
    paths = folder.Values(str(root)).write(scope, key, value)
    assert check(str(root))
    assert list(paths or []) == ([key] if scope in (merge.LIST, merge.RULE) else [])


@pytest.mark.realdisk
@pytest.mark.parametrize(
    ("scope", "value", "other"),
    [
        (merge.LIST, [["a/b.wav", None], ["c.wav", "h"]], [["c.wav", None]]),
        (merge.RULE, {"rating": 4}, {"rating": 5}),
    ],
)
def test_a_playlist_written_before_a_crash_is_taken_as_syncs_at_the_next_start(
    tmp_path, scope, value, other
):
    """M2 of the S9 review: a crash between a playlist's write and the record left a file the
    record didn't know, which the next scan logged as replaced by this computer. batch.json names
    it before it is written; a file that holds anything else is left for the scan."""
    root = tmp_path / "music"
    root.mkdir()
    root_json(root)
    key, stores = "Lists/Mix.m3u8", folder.Values(str(root))
    assert not stores.holds(scope, key, value)  # none there
    stores.write(scope, key, other)
    reader = folder.Reader(str(root))
    before = reader(key)
    reader.wrote([key])
    doc = json.loads(json.dumps(apply.batch_doc([], IDS["Studio"], 0, [(scope, key, value)])))
    batch = apply.batch_of(doc)
    assert batch.values == ((scope, key, value),)

    def recovered():
        return apply.recover(batch, {key: before}, reader, holds=stores.holds)

    assert recovered() == {key: before}  # the crash came first: not written yet
    stores.write(scope, key, value)
    reader.wrote([key])
    after = recovered()[key]
    assert after.sha256 != before.sha256 and after == reader(key)
    assert not record.difference({key: after}, {key: reader(key)}).changes  # nothing to log


def test_a_batch_names_its_playlists_before_it_writes_one_and_none_when_it_cant(tmp_path):
    from syncsim import computer_id

    from musikata_core.sync import aside as asides
    from musikata_core.sync import replica

    said, written = [], []

    class Disk:
        ok = True

        def save_batch(self, doc):
            said.append((doc.get("values"), list(written)))
            return self.ok

    values = {(merge.SETTING, "a.b"): 1, (merge.LIST, "L.m3u8"): [["a.wav", None]]}
    job = replica.Batch(apply.Plan(), {}, asides.Aside(), {}, (), values, 0, LIB, computer_id(1),
                        merge.land(merge.Library(), []))  # fmt: skip
    write = lambda scope, key, value: written.append(key) or []  # noqa: E731
    done = job.run(Disk(), write)
    assert said == [([[merge.LIST, "L.m3u8", [["a.wav", None]]]], [])]  # before either is written
    assert written == ["a.b", "L.m3u8"] and set(done.values) == set(values)
    written.clear()
    Disk.ok = False
    assert set(job.run(Disk(), write).values) == {(merge.SETTING, "a.b")} and written == ["a.b"]


@pytest.mark.parametrize("values", [3, [3], [["list", 7, []]], [["setting", "a.b", 1]], [["list"]]])
def test_batch_jsons_values_not_of_their_shape_are_passed_by(values):
    doc = apply.batch_doc([], IDS["Studio"], 0) | {"values": values}
    if isinstance(values, list):
        assert apply.batch_of(doc).values == ()
    else:
        with pytest.raises(apply.BatchError):
            apply.batch_of(doc)


@pytest.mark.realdisk
def test_a_base_kept_and_read_back_and_the_sync_files_read_at_start(tmp_path):
    from musikata_core.sync import replica

    root = tmp_path / "music"
    (root / ".musikata" / "sync").mkdir(parents=True)
    root_json(root)
    rows = {"a.wav": record.Row("a.wav", 3, "a" * 64, "b" * 64, "c" * 64, {"title": "A"})}
    base = replica.Base(replica.library_of(rows), {})
    assert folder.save_base(str(root), LIB, base)
    (root / ".musikata" / "sync" / "batch.json").write_text("{not json")
    found = folder.load(str(root), LIB, 0, lambda: "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f")
    assert found.base == base and found.record is None and found.batch == {}
    assert found.log.own == "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
    assert json.loads((root / ".musikata" / "sync" / "base.json").read_text())["library"] == LIB


@pytest.mark.realdisk
def test_the_reader_passes_by_what_isnt_read_and_keeps_what_it_read_small(tmp_path):
    root = tmp_path / "music"
    wav(str(root / "a.wav"), 1, title="A")
    wav(str(root / "b.wav"), 2, title="B")
    (root / "notes.txt").write_text("hi")
    nothing = folder.Reader(str(root), lambda p: None)
    assert nothing("a.wav") is None
    small = folder.Reader(str(root), most=1, now_ns=later)
    assert small("a.wav") and small("b.wav") and len(small._kept) == 1
    assert small("notes.txt").sha256 and not small("notes.txt").song
    rows = folder.scan_rows(str(root), (), lambda p: None if p == "b.wav" else small(p))
    assert sorted(rows) == ["a.wav", "notes.txt"]


@pytest.mark.realdisk
def test_an_entrys_fields_as_a_saves_changes_with_its_pictures_from_blobs(tmp_path):
    root = tmp_path / "music"
    blobs = root / ".musikata" / "sync" / "blobs"
    blobs.mkdir(parents=True)
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    sha = hashlib.sha256(png).hexdigest()
    (blobs / sha).write_bytes(png)
    (blobs / ("0" * 64)).write_bytes(b"not its hash")
    got = folder.changes_of(
        str(root), {"title": "T", "genre": None, "cover": sha, "others": [sha], "rating": 3}
    )
    assert got["title"] == "T" and got["genres"] == [] and got["compilation"] is False
    assert got["cover"].data == png and [p.data for p in got["others"]] == [png]
    assert "rating" not in got
    missing = folder.changes_of(str(root), {"cover": "0" * 64, "others": ["1" * 64]})
    assert "cover" not in missing and "others" not in missing  # left as the file has them
    assert folder.changes_of(str(root), {"cover": None})["cover"] is None
    assert folder.picture_of(str(root), "0" * 64) is None


def test_a_songs_fields_and_rating_go_into_a_file_that_holds_one(tmp_path, monkeypatch):
    saved = []
    monkeypatch.setattr(folder, "save_tags", lambda full, changes, **kw: saved.append(changes))
    monkeypatch.setattr(folder, "kept_apart", lambda rel, write: False)
    folder.tag_writer(str(tmp_path))(str(tmp_path / "a.flac"), {"title": "T", "rating": 5})
    assert saved[0]["rating"] == 5 and saved[0]["title"] == "T"


@pytest.mark.realdisk
def test_a_list_of_songs_new_to_the_playlist_gets_lines_of_its_own(tmp_path):
    root = tmp_path / "music"
    (root / ".musikata").mkdir(parents=True)
    paths = folder.Values(str(root)).write(merge.LIST, "New.m3u8", [["a/b.wav", None], "bad"])
    assert paths == ["New.m3u8"]
    assert "a/b.wav" in (root / "New.m3u8").read_text()


@slow
def test_saves_through_the_journal_the_claim_and_the_apps_calls(make, tmp_path):  # noqa: F811
    """S8's journal attached (a save logged goes across, its record brought up with the
    fingerprint it had), a color into cluster.json, the claim another sharer holds ("Synced
    by") and Sync here, Pause and the limit, Retry, a song stopping."""
    j = journals.Journal(now_ms=lambda: 0, name=lambda: "Studio")
    studio_folder = music(tmp_path, "Studio", LIB)
    for i, path in enumerate(SONGS):
        wav(os.path.join(studio_folder.root, path), i + 1, title=f"Song {i + 1}")
    studio = engine(make, "Studio", studio_folder, trash=trasher(tmp_path, "Studio"), journal=j)
    plans = []

    def taker(plan):
        plans.append(plan)
        raise RuntimeError("no comparison yet")

    laptop = engine(make, "Laptop", trash=trasher(tmp_path, "Laptop"), on_plan=taker)
    pair_by_address(studio, laptop, "Studio", "Laptop")
    studio.answer(CLOSE)
    laptop.answer(CLOSE)
    s_root, l_root = studio._root.root, laptop._root.root
    assert advancing(studio, lambda: songs_of(l_root) == songs_of(s_root))
    assert wait_until(lambda: j.logging) and len(plans) == 1
    # a save: a song moved, logged through the journal, its row's fingerprint kept
    new = "Moved/01 Tidewater.wav"
    os.makedirs(os.path.join(s_root, "Moved"))
    os.rename(os.path.join(s_root, SONGS[0]), os.path.join(s_root, new))
    hash_ = studio.replica.record.rows[SONGS[0]].hash
    before = studio.replica.record.rows[SONGS[0]].nonsound
    assert j.log([journals.Wrote(logs.MOVE, {"from": SONGS[0], "to": new, "hash": hash_})]).entries
    assert studio.replica.record.rows[new].nonsound == before
    j.log([journals.Wrote(logs.COLOR, {"computer": IDS["Laptop"], "colour": "teal"})])
    j.log(journals.settings_changed({}, {"tags": {"history_days": 30}}))
    assert advancing(studio, lambda: new in songs_of(l_root))
    assert wait_until(lambda: ("bbbbbbbb-0000-4000-8000-000000000000", "teal")
                      in studio.state().colors)  # fmt: skip
    laptops = lambda: settings.read_root(settings.root_path(l_root))[0] or ""  # noqa: E731
    assert advancing(studio, lambda: '"history_days": 30' in laptops())
    # the claim: the one Laptop syncs under, in Studio's folder (a folder they share), which
    # Laptop, asked, says it does: Synced by Laptop
    claim_file = claim.claim_path(s_root)
    shutil.copy(claim.claim_path(l_root), claim_file)
    assert advancing(studio, lambda: studio.state().claimed_by == IDS["Laptop"])
    assert wait_until(lambda: studio.call(lambda: studio._claim_answer is not None))
    assert studio.state().doing == "claimed"
    assert not j.log([journals.Wrote(logs.SETTINGS, {"setting": "a.b", "value": 1})]).entries
    assert os.path.exists(os.path.join(store.sync_dir(s_root), "shared", f"{IDS['Studio']}.json"))
    studio.sync_from_here()
    assert wait_until(lambda: studio.state().claimed_by == "")
    # a claim naming no member is taken at once, the record handed over (A8.18)
    studio.call(
        lambda: setattr(
            studio.replica,
            "record",
            dataclasses.replace(studio.replica.record, computer=IDS["Laptop"]),
        )
    )
    stranger = "eeeeeeee-0000-4000-8000-000000000000"
    with open(claim_file, "w") as f:
        json.dump({"format": 1, "computer": stranger, "id": stranger}, f)
    assert advancing(studio, lambda: studio.replica.record.computer == IDS["Studio"])
    # a sharer's saves in its own file, read before a scan and logged as its entries
    assert claim.save(
        s_root, IDS["Laptop"], logs.SETTINGS, 0, "A setting", [{"setting": "c.d", "value": 7}]
    )
    studio.scan()
    assert advancing(studio, lambda: studio.replica.record.shared.get(IDS["Laptop"]) == 1)
    # the listings kept in listings.json, at most once a minute
    held = apply.Hold(IDS["Laptop"], ((SONGS[1], "h"),), (), (("l" * 8, 1),), 0).listing
    studio.call(lambda: setattr(studio.replica, "kept", (held,)))
    listings_file = os.path.join(store.sync_dir(s_root), "listings.json")
    assert advancing(studio, lambda: os.path.exists(listings_file))
    # the app's calls
    laptop.set_paused(True)
    assert wait_until(lambda: laptop.state().folder.paused)
    laptop.set_limit(5)
    laptop.set_paused(False)
    laptop.retry()
    laptop.stopped_playing(SONGS[1])
    laptop.scan()
    assert wait_until(lambda: not laptop.state().folder.paused and laptop.config.limit == 5)
    copies = dict(laptop.state().copies)
    assert copies[IDS["Studio"]] in ("synced", "syncing")


@slow
def test_a_shared_folders_claim_is_settled_by_asking_its_holder(make, tmp_path):  # noqa: F811
    """A8.18, R20.20: the claim written as the library opens; another's, left by a crash, whose
    holder says it doesn't sync this folder, taken and said; one it does sync under left, even
    once it can't be reached, for an hour; let go of as its library closes, and taken then."""
    studio, laptop = paired_with_songs(make, tmp_path)
    s_root, l_root = studio._root.root, laptop._root.root
    mine, theirs = claim.read_claim(s_root).claim, claim.read_claim(l_root).claim
    assert mine.computer == IDS["Studio"] and theirs.computer == IDS["Laptop"]

    def hold(own):
        with open(claim.claim_path(s_root), "w") as f:
            json.dump(claim.Claim(IDS["Laptop"], own).to_file(), f)

    # left by a crash: Laptop runs, and syncs another folder under another claim
    hold("22222222-0000-4000-8000-000000000001")
    assert advancing(studio, lambda: studio.state().took_from == IDS["Laptop"])
    taken = claim.read_claim(s_root).claim
    assert taken.computer == IDS["Studio"] and taken.id != mine.id  # a claim of its own
    assert studio.state().claimed_by == "" and not studio.replica.theirs

    # the one it syncs under: left; and read, not written, a minute after
    hold(theirs.id)
    assert advancing(studio, lambda: studio.state().claimed_by == IDS["Laptop"])
    assert wait_until(lambda: studio.call(lambda: studio._claim_answer is not None))
    assert studio.state().took_from == "" and not studio.state().claim_away
    stamp = os.stat(claim.claim_path(l_root)).st_mtime_ns
    looked = laptop.call(lambda: laptop._claim_at)
    assert advancing(studio, lambda: laptop.call(lambda: laptop._claim_at) > looked)
    assert os.stat(claim.claim_path(l_root)).st_mtime_ns == stamp

    # its library closed: its own claim is let go of; the one in this folder, as a crash leaves it
    laptop.close()
    ENGINES.remove(laptop)
    assert claim.read_claim(l_root) == claim.Found(None, claim.MISSING)
    assert advancing(studio, lambda: studio.state().claim_away, step=20.0)
    studio.clock.offset += 3600
    looked = studio.call(lambda: studio._claim_at)
    assert wait_until(lambda: studio.call(lambda: studio._claim_at) > looked)
    assert claim.read_claim(s_root).claim == theirs and studio.state().claimed_by == IDS["Laptop"]

    # let go of there too (a shared folder is one): taken at the next look, with nothing to say
    os.remove(claim.claim_path(s_root))
    assert advancing(studio, lambda: studio.state().claimed_by == "")
    assert studio.state().took_from == "" and not studio.state().claim_away
    folder_ = studio._root
    studio.close()
    ENGINES.remove(studio)
    assert claim.read_claim(s_root) == claim.Found(None, claim.MISSING)

    # left by a crash of this computer's own: it goes on under the same claim
    own = claim.take(s_root, IDS["Studio"])
    again = engine(make, "Studio", folder_)
    assert wait_until(lambda: again.call(lambda: again._claim_id) == own)
    assert claim.read_claim(s_root).claim == claim.Claim(IDS["Studio"], own)


def test_a_claim_is_answered_for_only_while_its_folder_is_there(make, tmp_path):  # noqa: F811
    """A8.18: a drive pulled out may be in the computer that asks: its claim another's, or the
    folder gone, this computer says it syncs it no longer; and no claim is written in the place of
    a folder that is gone."""
    studio, _ = paired_with_songs(make, tmp_path)
    root = studio._root.root
    own = claim.read_claim(root).claim.id
    syncs = lambda i: studio.call(lambda: studio._syncs_under(i))  # noqa: E731
    assert syncs(own) and not syncs("") and not syncs("22222222-0000-4000-8000-000000000001")
    assert claim.take(root, IDS["Laptop"])
    assert not syncs(own)
    assert claim.take(root, IDS["Studio"], own) and syncs(own)
    os.rename(root, f"{root}-away")
    assert not syncs(own)
    studio.call(studio._look_at_claim)
    assert not os.path.exists(claim.claim_path(root)) and studio.state().claimed_by == ""


def test_a_question_or_an_answer_not_of_its_shape_ends_the_connection(tmp_path):
    from musikata_core.sync import session
    from musikata_core.sync.engine import Config, Engine

    ended = []

    class Net:
        def end(self, link, reason):
            ended.append((link, reason))

    root = music(tmp_path, "Studio", LIB)  # noqa: F811
    e = Engine(str(tmp_path / "settings"), IDS["Studio"], Config(), root=root)
    e.net = Net()
    e._claim_said("a", {"type": claim.ASK, "id": 7})
    e._claim_said("b", {"type": claim.SAID, "id": "", "syncing": "yes"})
    assert ended == [("a", session.BROKEN), ("b", session.BROKEN)]


def test_a_sharers_save_goes_to_its_own_file_or_says_why_not(tmp_path):
    """A8.18: while another holds the claim, a save is written to this computer's own file, and
    one that can't be is said; nothing is logged here."""
    j = journals.Journal(now_ms=lambda: 0, name=lambda: "Studio")
    j.taken(None)  # not attached: nothing to take
    kept = []
    log_ = logs.Log("0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f")
    j.attach(
        log_,
        store.LogFiles(str(tmp_path)),
        IDS["Studio"],
        sharing=lambda: True,
        share=lambda part, name: kept.append((part.kind, name)) or len(kept) < 2,
    )
    w = journals.Wrote(logs.MOVE, {"from": "a.wav", "to": "b.wav", "hash": "a" * 64})
    assert j.log([w]).stopped == "" and kept == [(logs.MOVE, "Studio")]
    assert j.log([w]).stopped and log_.highest(log_.own) == 0


def test_the_folders_files_that_cant_be_written_are_said(tmp_path, caplog):  # noqa: F811
    from musikata_core.sync import aside as asides
    from musikata_core.sync.engine import Config, Engine

    root = music(tmp_path, "Studio", LIB)
    e = Engine(str(tmp_path / "settings"), IDS["Studio"], Config(), root=root)
    e._record_state = store.NEWER
    rec = record.start(LIB, "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f", IDS["Studio"], ())
    assert not e._save_record(rec)
    e._aside_file = store.AsideFile(asides.Aside(), store.NEWER)
    assert not e._save_aside(asides.Aside())
    assert "newer" in caplog.text or "isn't written" in caplog.text
    e._kick()  # no replica: nothing to do
    assert e._saved_look("a.wav") is None
    e._journal_saved(rec)


@pytest.mark.realdisk
def test_the_engines_scan_names_the_folders_kept_out_and_the_links_leading_nowhere(tmp_path):
    """M1: the scan the engine runs tells the replica the folders a .musikataignore keeps out
    (an exclusion landed, or made here) and the linked folders that can't be reached, so it logs
    nothing of what lies there (A8.12)."""
    from musikata_core.sync import engine

    root = tmp_path / "music"
    wav(str(root / "Live" / "1.wav"), 1, title="Live")
    wav(str(root / "B" / "0.wav"), 2, title="B")
    folder.Values(str(root)).write(merge.EXCLUDED, "Live", True)
    os.symlink(str(tmp_path / "gone"), str(root / "Away"))
    found = engine._scan(engine.RootFolder(str(root), str(tmp_path / "roots")),
                         folder.Reader(str(root)), False, (), lambda: 5,
                         lambda: ["B/0.wav"])  # fmt: skip
    assert sorted(found.rows) == ["B/0.wav"] and found.started == 5
    assert list(found.held) == ["B/0.wav"]
    assert list(found.excluded) == ["Live"] and list(found.unreachable) == ["Away"]


@pytest.mark.realdisk
@pytest.mark.parametrize(
    "key, path",
    [
        ("tags.history_days", ["tags", "history_days"]),
        ("tags.root", ["tags", "root"]),  # a field named as set_root's own parameters
        ("group", ["group"]),
        ("sync.group", ["sync", "group"]),
        ("organize.rules.various.after", ["organize", "rules", "various", "after"]),
    ],
)
def test_a_setting_lands_at_its_path_in_settings_json_whatever_its_names(tmp_path, key, path):
    """M3: a setting is written at its path in the file, at any depth (a later version's nested
    group), whatever its names; None takes it out."""
    root = tmp_path / "music"
    (root / ".musikata").mkdir(parents=True)
    assert folder.Values(str(root)).write(merge.SETTING, key, 3) == []
    data = json.loads(Path(settings.root_path(str(root))).read_text())
    for k in path:
        data = data[k]
    assert data == 3
    folder.Values(str(root)).write(merge.SETTING, key, None)
    data = json.loads(Path(settings.root_path(str(root))).read_text())
    for k in path[:-1]:
        data = data[k]
    assert path[-1] not in data


@pytest.mark.realdisk
def test_a_rewrite_in_the_disks_tick_or_by_musikata_is_read_again(tmp_path):
    """L2 (decided Dec 12): a file rewritten at the same size within one tick of the disk's
    clock keeps its size and time; the reader keeps no read of a file whose time is within the
    coarsest tick of now, and lets go of one MusiKata wrote."""
    root = tmp_path / "music"
    root.mkdir()
    p = root / "a.flac"

    def look(path):
        data = (root / path).read_bytes()
        return Row(path, len(data), "a" * 64, None, None, {"title": data[:5].decode()})

    def write(text, at):
        p.write_bytes(text + b"\0" * 100)
        os.utime(p, ns=(at, at))

    tick = os.stat(root).st_mtime_ns // 2_000_000_000 * 2_000_000_000
    now = [tick + 10**9]  # within the tick
    read = folder.Reader(str(root), look, now_ns=lambda: now[0])
    write(b"First", tick)
    assert read("a.flac").fields["title"] == "First"
    write(b"Later", tick)  # the same size, the same time
    assert read("a.flac").fields["title"] == "Later"
    now[0] = tick + 10 * 10**9  # the tick long past: kept
    assert read("a.flac").fields["title"] == "Later"
    write(b"Third", tick)
    assert read("a.flac").fields["title"] == "Later"  # what L2 is about
    read.wrote(["a.flac"])  # MusiKata's own write: let go of
    assert read("a.flac").fields["title"] == "Third"


@slow
def test_a_copy_that_leaves_keeps_its_listings_until_settled_after_a_restart_too(make, tmp_path):  # noqa: F811
    """R20.12: what waited for a choice is shown still, its folder's side of sync closed (nothing
    logged), from listings.json after a restart, and taken off as it is settled. Why: a restart
    dropped them unseen, and the value not chosen with them."""
    _, laptop = paired_with_songs(make, tmp_path)
    folder = laptop._root
    assert advancing(laptop, lambda: len(songs_of(folder.root)) == len(SONGS))
    song = ((SONGS[0], "h" * 64),)

    def year(lid):
        made = tuple(
            listings.Row(v, (IDS[w],), ((IDS[w], 9),), 0, song, v == 1)
            for v, w in ((1, "Studio"), (2, "Laptop"))
        )
        return listings.Listing(lid * 64, "year", made, song)

    kept = (year("a"), year("b"))
    laptop.call(lambda: setattr(laptop.replica, "kept", kept))
    assert laptop.journal is None or laptop.journal.logging
    laptop.unpair_self()
    assert wait_until(lambda: laptop.state().left == kept)
    assert laptop.state().folder is None and laptop.replica is None
    laptop.settle_left("a" * 64)
    assert wait_until(lambda: laptop.state().left == kept[1:])
    laptop.close()
    again = engine(make, "Laptop", folder, trash=trasher(tmp_path, "Laptop"))
    assert wait_until(lambda: again.state().left == kept[1:])
    again.settle_left("b" * 64)
    assert wait_until(lambda: again.state().left == ())
    assert store.load_listings(folder.root).kept.listings == ()
    again.settle_left("b" * 64)  # already off it
    assert again.state().notice is not None


@slow
def test_the_dismissals_the_app_took_are_marked_in_the_record(make, tmp_path):  # noqa: F811
    """R20.24: shown until taken, then kept in record.json's `values`, so a restart takes none
    again."""
    _, laptop = paired_with_songs(make, tmp_path)
    assert advancing(laptop, lambda: laptop.state().folder is not None)
    assert advancing(laptop, lambda: laptop.replica.record is not None)
    key = "album-differs:LD"
    laptop.call(lambda: setattr(laptop.replica, "dismissals", ((key, True),)))
    laptop.took({key: True})
    assert wait_until(
        lambda: (
            replica.written_values(laptop.replica.record).get((merge.DISMISSED, key)) is True
            and laptop.state().folder.dismissals == ()
        )
    )


@slow
def test_two_folders_each_set_up_with_its_own_music_become_one_library(make, tmp_path):  # noqa: F811
    """R20.22 whole, over real files: songs of either side reach the other, the one that differs
    stays on each as it was and is listed on both, and settled on one it ends the same."""
    roots_ = {}
    for who, library, songs in (
        ("Studio", LIB, {"LD/one.wav": (1, "One"), "LD/studio.wav": (2, "Studio's")}),
        ("Laptop", "", {"LD/one.wav": (1, "Won"), "LD/laptop.wav": (3, "Laptop's")}),
    ):
        root = music(tmp_path, who, library) if library else music(tmp_path, who)
        for path, (tone, title) in songs.items():
            wav(os.path.join(root.root, path), tone, title=title)
        days = 60 if who == "Studio" else 10
        settings.set_root_at(root.root, ["tags", "history_days"], days)
        roots_[who] = engine(make, who, root, trash=trasher(tmp_path, who))
    studio, laptop = roots_["Studio"], roots_["Laptop"]
    pair_by_address(studio, laptop, "Studio", "Laptop", combine=True)
    studio.answer(CLOSE)
    laptop.answer(CLOSE)
    s_root, l_root = studio._root.root, laptop._root.root
    every = {"LD/one.wav", "LD/studio.wav", "LD/laptop.wav"}
    assert advancing(studio, lambda: set(songs_of(s_root)) == set(songs_of(l_root)) == every)
    kept = lambda e: [x for x in e.state().folder.kept if x.field == "title"]  # noqa: E731
    assert advancing(studio, lambda: kept(studio) and kept(laptop))
    assert songs_of(s_root)["LD/one.wav"][0] == "One" and songs_of(l_root)["LD/one.wav"][0] == "Won"
    assert kept(studio)[0].id == kept(laptop)[0].id

    def days_of(root):
        with open(settings.root_path(root), encoding="utf-8") as f:
            return json.load(f)["tags"]["history_days"]

    assert advancing(studio, lambda: days_of(l_root) == 60) and days_of(s_root) == 60
    save_tags(os.path.join(s_root, "LD/one.wav"), {"title": "Won"}, audio_hash=scanner.audio_hash)
    studio.scan()  # settled by hand, the other's title typed here
    assert advancing(studio, lambda: not kept(studio) and not kept(laptop))
    assert songs_of(s_root) == songs_of(l_root)
