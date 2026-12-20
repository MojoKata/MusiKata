"""Every save site logging through the batch's recorder (src/musikata_core/sync/journal.py,
tags.batch, history.Recording; A8.10, A8.12, R20.13): each site's own writer run by a real batch
over real files in a root, its Recording given a journal, as a table of sites and the kinds each
makes. Each save is exactly the entries of the kinds it wrote, holding only what it wrote, after
its history entry; and the record is brought up with it, so a scan of the folder afterward
finds nothing to log again.

Why: a save that isn't logged never reaches the other copies, and one a scan logs a second time
is applied twice and listed as a conflict with itself (testing.md, "Shapes": `sync.journal`)."""

import dataclasses
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, fill, root_json
from syncsim import LIBRARY, MemoryKeeper, computer_id, log_id

from musikata_core import (
    art,
    db,
    history,
    organize,
    playlists,
    ratings,
    rootfiles,
    scanner,
    smart,
    tags,
)
from musikata_core.history import Recording
from musikata_core.sync import journal, record
from musikata_core.sync import log as logs
from musikata_core.sync.journal import Journal
from musikata_core.tags import Batch, Job, Picture

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import demo_library as demo  # noqa: E402

ME = computer_id(1)
OWN = log_id(1)
WHEN = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
SONG, MP3 = "LD/01.flac", "LD/02.mp3"
COVER = demo.cover_jpeg(12, 32)


@pytest.fixture(autouse=True)
def rooted(tmp_path):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    root_json(tmp_path)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A tagged FLAC with a cover and an MP3, made once: {kind: path}."""
    d = tmp_path_factory.mktemp("made")
    out = {}
    for kind, tone in (("flac", 440), ("mp3", 660)):
        out[kind] = str(d / f"x.{demo.KINDS[kind][0]}")
        demo.encode(out[kind], kind, 0.2, tone)
        song = {"title": "Neap Tide", "genre": ["Electronica"], "year": 2022, "artist": "LD"}
        demo.tag(out[kind], demo.Song(out[kind], kind, song, cover=(11, 32)))
    return out


@dataclass
class Root:
    root: str
    index: db.Index
    clock: FakeClock
    journal: Journal
    log: logs.Log
    keeper: MemoryKeeper
    look: Callable[[str], record.Row | None]

    def full(self, path: str) -> str:
        return scanner.full_path(self.root, path)

    def recording(self, undoes: str | None = None) -> Recording:
        return Recording(self.root, lambda: ME, self.clock, undoes, journal=self.journal)

    def scanned(self) -> dict[str, record.Row]:
        """Every file of the root as the scan reads it, `.musikata` left out."""
        out = {}
        for folder, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                path = os.path.relpath(os.path.join(folder, name), self.root).replace(os.sep, "/")
                row = self.look(path)
                assert row is not None
                out[path] = row
        return out

    def entries(self, since: int) -> list[logs.Entry]:
        top = self.log.highest(OWN)
        return [logs.read(self.keeper.entries[OWN, n]) for n in range(since + 1, top + 1)]


@pytest.fixture
def lib(made, tmp_path):
    root = tmp_path / "Music"
    (root / "LD").mkdir(parents=True)
    root_json(root)
    shutil.copyfile(made["flac"], root / SONG)
    shutil.copyfile(made["mp3"], root / MP3)
    (root / "LD" / "cover.jpg").write_bytes(COVER)
    i = db.Index(str(tmp_path / "musikata.db"))
    fill(i, [{"path": SONG, "title": "Neap Tide"}, {"path": MP3, "title": "Neap Tide"}])
    i.write(lambda c: c.executemany("UPDATE song SET audio_hash = ?, kind = ? WHERE path = ?", [
        (scanner.audio_hash(str(root / p), k), k, p) for p, k in ((SONG, "flac"), (MP3, "mp3"))
    ])).result()  # fmt: skip
    clock = FakeClock(WHEN)
    j = Journal(now_ms=lambda: int(clock.now().timestamp() * 1000), name=lambda: "Desktop")
    log, keeper = logs.Log(OWN), MemoryKeeper()
    look = journal.looker(str(root))
    r = Root(str(root), i, clock, j, log, keeper, look)
    rec = record.start(LIBRARY, OWN, ME, r.scanned().values())
    j.attach(log, keeper, ME, record=rec, look=look)
    yield r
    i.close()


def save_tags(job: Job) -> tags.Written:
    return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


def gone(path: str) -> bool:
    os.remove(path)  # the system's trash, as far as the folder sees it
    return True


def batch(r: Root, jobs: list[Job], write: Callable[[Job], object], **kw: object) -> object:
    kw.setdefault("record", r.recording())
    out = Batch(jobs, write, **kw).run()  # type: ignore[arg-type]
    r.clock.advance(seconds=1)
    return out


# each site: what it does to the root (through its own writer, in a real batch), and the entries
# it makes: their kinds and the changes' paths
def edit_tags(r: Root):
    batch(r, [Job(r.full(SONG), {"year": 2001, "genres": ("Ambient",)})], save_tags)


def album_art(r: Root):  # Album art and Save cover: the songs' cover and the folder's cover.jpg
    pic = Picture(3, "image/jpeg", demo.cover_jpeg(13, 32))
    jobs = [Job(r.full(SONG), {"cover": pic}), Job(r.full("LD/cover.jpg"), {"image": pic.data})]
    batch(r, jobs, art.writer(save_tags, gone))


def lyrics(r: Root):  # a song's lyrics in its tags and in an .lrc beside it (R17.5)
    jobs = [Job(r.full(MP3), {"lyrics": "Low water"}),
            Job(r.full("LD/01.lrc"), {"image": b"[00:01.00]Low water"})]  # fmt: skip
    batch(r, jobs, art.writer(save_tags, gone))


def fields_tools(r: Root):  # tags looked up, identified, inferred, Fix encoding, genres, names
    batch(r, [Job(r.full(SONG), {"title": "Spring Tide", "track": 1, "artist": "Lumen Drift"}),
              Job(r.full(MP3), {"genres": ("Electronic",), "albumartist": "Lumen Drift"})],
          save_tags)  # fmt: skip


def organize_files(r: Root):  # Organize and Rename: moves under the root (R12, R2.8)
    moves = [organize.Move(SONG, "Lumen Drift/01 Neap Tide.flac", hash=r.look(SONG).hash)]
    batch(r, organize.move_jobs(r.root, moves), organize.move_file)


def organize_a_folder(r: Root):  # Organize emptying a folder its dismissals are about (R20.24)
    rootfiles.save_ignored(rootfiles.ignored_of(r.root), [
        rootfiles.Dismissal("cover-small", "LD", None, 1.0, "2026-12-12T19:00:00Z"),
    ])  # fmt: skip
    moves = [organize.Move(p, f"Lumen Drift/{p[3:]}", hash=r.look(p).hash) for p in (SONG, MP3)]
    batch(r, organize.move_jobs(r.root, moves), organize.move_file)


def bring_in(r: Root):  # Organize's files brought in (R12.5): a Recording that keeps nothing
    outside = os.path.join(os.path.dirname(r.root), "in.mp3")
    shutil.copyfile(r.full(MP3), outside)
    job = organize.add_job(r.root, organize.Move(outside, "In/in.mp3"), {"title": "In"})
    gate = Recording(r.root, lambda: ME, r.clock, keeps=False, journal=r.journal)
    batch(r, [job], lambda j: organize.add_file(j, True, save_tags), record=gate)


def move_to_trash(r: Root):  # a song and the folder's cover.jpg
    goings = [organize.Going(MP3, r.look(MP3).hash), organize.Going("LD/cover.jpg")]
    batch(r, [organize.trash_job(r.root, g) for g in goings], organize.trasher(gone))


def ratings_kept_apart(r: Root):  # R10.3's setting off: ratings.json
    w = ratings.Writing(r.root, r.index, save_tags, False, r.clock)
    batch(r, [Job(r.full(SONG), {"rating": 4, "year": 1999})], w)


def ratings_in_files(r: Root):
    w = ratings.Writing(r.root, r.index, save_tags, True, r.clock)
    batch(r, [Job(r.full(SONG), {"rating": 2})], w)


def undo(r: Root):  # an edit undone is a save like another (R20.16)
    out = Batch([Job(r.full(SONG), {"year": 1980})], save_tags, record=r.recording()).run()
    r.clock.advance(seconds=1)
    entry = history.read(history.folder_of(r.root), out.entry)
    plan = history.plan(entry, r.root, history.finder(r.index.read()))
    history.undo(plan, r.root, False, save_tags, r.recording(entry.name))


SITES = {
    "Edit tags": (edit_tags, [("tags", [SONG])]),
    "Album art": (album_art, [("replace", ["LD/cover.jpg"]), ("tags", [SONG])]),
    "Lyrics": (lyrics, [("tags", [MP3]), ("file", ["LD/01.lrc"])]),
    "the tag tools": (fields_tools, [("tags", [SONG, MP3])]),
    "Organize": (organize_files, [("move", [f"{SONG}>Lumen Drift/01 Neap Tide.flac"])]),
    "Organize, a folder's dismissals following": (
        organize_a_folder,
        [
            ("move", [f"{SONG}>Lumen Drift/01.flac", f"{MP3}>Lumen Drift/02.mp3"]),
            ("dismiss", ["cover-small:Lumen Drift"]),
            ("restore", ["cover-small:LD"]),
        ],
    ),
    "files brought in": (bring_in, [("file", ["In/in.mp3"])]),
    "Move to trash": (move_to_trash, [("trash", [MP3, "LD/cover.jpg"])]),
    "ratings.json": (ratings_kept_apart, [("tags", [SONG]), ("rating", [SONG])]),
    "ratings in files": (ratings_in_files, [("tags", [SONG])]),
    "Undo": (undo, [("tags", [SONG]), ("tags", [SONG])]),
}


def _named(e: logs.Entry) -> tuple[str, list[str]]:
    paths = [
        c["path"] if "path" in c else c["key"] if "key" in c else f"{c['from']}>{c['to']}"
        for c in e.obj["changes"]
    ]
    return e.kind, paths


@pytest.mark.parametrize("site", SITES)
def test_every_save_site_is_the_entries_of_what_it_wrote_and_no_scan_logs_it_again(lib, site):
    act, expected = SITES[site]
    act(lib)
    made = lib.entries(0)
    assert [_named(e) for e in made] == expected
    rec = lib.journal.record
    assert rec is not None and rec.n == len(made)
    diff = record.difference(rec.rows, lib.scanned(), whole=lambda p: None)
    assert diff.changes == () and diff.waiting == ()


def test_only_what_a_save_wrote_is_in_its_entry(lib):
    edit_tags(lib)
    (e,) = lib.entries(0)
    assert e.obj["changes"] == [{"path": SONG, "hash": lib.look(SONG).hash,
                                 "fields": {"genre": ["Ambient"], "year": 2001}}]  # fmt: skip
    ratings_kept_apart(lib)
    tag, rating = lib.entries(1)
    assert tag.obj["changes"][0]["fields"] == {"year": 1999}
    assert rating.obj["changes"][0]["stars"] == 4
    assert (tag.obj["part"], rating.obj["part"]) == ([1, 2], [2, 2])


def test_a_save_that_wrote_nothing_logs_nothing_and_its_history_entry_comes_first(lib):
    batch(lib, [Job(lib.full(SONG), {"year": 2022})], save_tags)  # as it is: nothing written
    assert lib.entries(0) == []
    out = batch(lib, [Job(lib.full(SONG), {"year": 2003})], save_tags)
    kept = history.read(history.folder_of(lib.root), out.entry)  # type: ignore[attr-defined]
    (e,) = lib.entries(0)
    assert kept.time.timestamp() * 1000 <= e.time  # type: ignore[operator]


def test_a_save_while_the_history_is_off_is_logged_all_the_same(lib):
    off = Recording(lib.root, lambda: ME, lib.clock, keeps=False, journal=lib.journal)
    out = batch(lib, [Job(lib.full(SONG), {"year": 2004})], save_tags, record=off)
    assert out.entry is None  # type: ignore[attr-defined]
    assert [e.kind for e in lib.entries(0)] == ["tags"]


def test_a_save_refused_for_want_of_its_history_entry_logs_nothing(lib):
    refused = Recording(lib.root, lambda: ME, lib.clock, read_only=lambda: True,
                        journal=lib.journal)  # fmt: skip
    batch(lib, [Job(lib.full(SONG), {"year": 2005})], save_tags, record=refused)
    assert lib.entries(0) == []


def test_a_journal_that_fails_never_fails_the_save(lib, caplog):
    class Broken:
        def saved(self, root, saved):
            raise RuntimeError("the disk went away")

        def log(self, wrote):
            raise RuntimeError("the disk went away")

    rec = Recording(lib.root, lambda: ME, lib.clock, journal=Broken())
    out = batch(lib, [Job(lib.full(SONG), {"year": 2006})], save_tags, record=rec)
    assert len(out.saved) == 1  # type: ignore[attr-defined]
    rec.logged([journal.excluded("LD")])
    assert caplog.text.count("couldn't be logged") == 2


def test_a_value_noted_with_a_recording_is_logged_and_none_without_a_journal(lib):
    lib.recording().logged([journal.excluded("LD")])
    assert [e.kind for e in lib.entries(0)] == ["exclude"]
    Recording(lib.root, lambda: ME, lib.clock).logged([journal.excluded("LD")])
    Recording(lib.root, lambda: ME, lib.clock).finished(["x"])
    lib.recording().logged([])
    assert lib.log.highest(OWN) == 1


def test_the_scan_s_read_of_a_file(lib, tmp_path):
    row = lib.look(SONG)
    assert row is not None and row.song and row.nonsound is not None
    assert row.fields["title"] == "Neap Tide" and row.fields["genre"] == ["Electronica"]
    assert "cover" in row.fields and "compilation" not in row.fields
    cover = lib.look("LD/cover.jpg")
    assert cover is not None and not cover.song and cover.sha256 is not None
    assert lib.look("LD/none.flac") is None
    (tmp_path / "Music" / "LD" / "broken.flac").write_bytes(b"not a flac")
    broken = lib.look("LD/broken.flac")
    assert broken is not None and broken.hash is None and broken.sha256 is not None
    os.mkdir(lib.full("LD/folder.flac"))
    assert lib.look("LD/folder.flac") is None


# ---------- the playlists' store


def playlist_look(r: Root, store: playlists.Store) -> Callable[[str], record.Row | None]:
    """The scan's read of a file, a playlist's list or rule among it, as the record keeps them."""
    plain = r.look

    def look(path: str) -> record.Row | None:
        row = plain(path)
        if row is None or not path.endswith(".m3u8"):
            return row
        with open(r.full(path), "rb") as f:
            data = f.read()
        rule = smart.rule_text_of(playlists.parse(data, "m3u8", "utf-8").header)
        if rule is not None:
            return dataclasses.replace(row, rule=rule)
        return dataclasses.replace(row, lines=tuple(store._lines(data, path)))

    return look


def test_every_change_a_playlist_s_store_makes_is_logged_and_no_scan_logs_it_again(lib):
    store = playlists.Store(lib.root, lib.index, "Playlists")
    store.journal = lib.journal
    lib.look = playlist_look(lib, store)
    rec = lib.journal.record
    assert rec is not None
    lib.journal.attach(lib.log, lib.keeper, ME, record=rec, look=lib.look)
    ids = [i for (i,) in lib.index.read().execute("SELECT id FROM song ORDER BY path")]
    made = store.create(ids[:1], "Road Trip")
    store.add(made.playlist, ids[1:])
    rule = smart.Rule(rating=4)
    best = store.create_smart(rule, [SONG], "Best")
    store.set_rule(best.playlist, smart.Rule(rating=5), [])
    store.refill(best.playlist, smart.rule_text_of([smart.rule_line(smart.Rule(rating=5))]) or "",
                 [SONG])  # fmt: skip
    copy = store.duplicate(made.playlist)
    store.rename(copy.playlist, "Road Trip 2")
    bin_ = os.path.join(os.path.dirname(lib.root), "Bin")
    os.makedirs(bin_)

    def to_trash_at(full: str) -> str:
        to = os.path.join(bin_, os.path.basename(full))
        shutil.move(full, to)
        return to

    trip_sha = lib.look("Playlists/Road Trip.m3u8").sha256
    store.delete(made.playlist, to_trash_at)  # where the trash put it kept for sync (A8.14)
    from musikata_core.sync import apply

    (kept,) = apply.load_binned(lib.root)
    assert (kept.path, kept.sha256, kept.trash) == (
        "Playlists/Road Trip.m3u8", trip_sha, os.path.join(bin_, "Road Trip.m3u8"))  # fmt: skip
    got = [(e.kind, [c.get("path", c.get("to")) for c in e.obj["changes"]])
           for e in lib.entries(0)]  # fmt: skip
    trip, best_path = "Playlists/Road Trip.m3u8", "Playlists/Best.m3u8"
    assert got == [
        ("file", [trip]), ("playlist", [trip]), ("file", [best_path]), ("rule", [best_path]),
        ("file", ["Playlists/Road Trip copy.m3u8"]), ("move", ["Playlists/Road Trip 2.m3u8"]),
        ("trash", [trip]),
    ]  # fmt: skip
    listed = lib.entries(1)[0].obj["changes"][0]["lines"]
    assert listed == [[SONG, lib.look(SONG).hash], [MP3, lib.look(MP3).hash]]
    rec = lib.journal.record
    assert rec is not None
    assert rec.rows[best_path].rule == smart.rule_text_of([smart.rule_line(smart.Rule(rating=5))])
    diff = record.difference(rec.rows, lib.scanned(), whole=lambda p: None)
    assert diff.changes == ()


def test_a_store_logs_nothing_without_a_journal_or_while_it_doesn_t_log(lib, caplog):
    store = playlists.Store(lib.root, lib.index, "Playlists")
    store.create([], "None")
    lib.journal.detach()
    store.journal = lib.journal
    store.create([], "Detached")
    assert lib.keeper.entries == {}

    class Broken:
        logging = True

        def log(self, wrote):
            raise RuntimeError("the disk went away")

    store.journal = Broken()
    store.create([], "Broken")
    assert "couldn't be logged" in caplog.text


def test_the_record_s_fields_name_the_cover_and_the_other_pictures_by_their_hashes():
    front, back = Picture(3, "image/jpeg", b"front"), Picture(4, "image/png", b"back")
    fields = journal.tag_fields(tags.Tags(title="T"), [back, front])
    assert fields["cover"] == history.image_hash(b"front")
    assert fields["others"] == [history.image_hash(b"back")]
    mp4 = journal.tag_fields(tags.Tags(), [front, back], typed=False)  # MP4: the first, the cover
    assert (mp4["cover"], mp4["others"]) == (history.image_hash(b"front"),
                                             [history.image_hash(b"back")])  # fmt: skip


def test_a_file_that_can_t_be_read_is_none_to_the_record_and_its_key_falls_back(lib, tmp_path):
    secret = tmp_path / "Music" / "LD" / "secret.txt"
    secret.write_bytes(b"x")
    secret.chmod(0)
    try:
        assert lib.look("LD/secret.txt") is None
        key = journal.key_of(lib.root, "junk", "LD/secret.txt", None, lambda p: None)
        assert key == "junk:LD/secret.txt"
    finally:
        secret.chmod(0o644)
    song = journal.key_of(lib.root, "misnamed", SONG, lib.look(SONG).hash, lambda p: None)
    assert song.endswith(":" + journal._sha(demo.cover_jpeg(11, 32)))  # its cover's bytes


def test_a_file_brought_in_that_is_gone_before_it_is_hashed_is_left_to_the_scan(lib):
    moved = organize.Moved(lib.full("In/gone.mp3"), "/elsewhere/gone.mp3", None)
    assert lib.journal.saved(lib.root, [moved]).entries == []
    lib.journal.detach()
    assert lib.journal.saved(lib.root, [moved]).entries == []


# ---------- Move to trash, kept where the trash put it (A8.14)


def test_move_to_trash_in_a_paired_library_keeps_where_the_trash_put_each_file(lib, tmp_path):
    """Decision 2 of Dec 12 (S6's leftover): a song, a file that isn't one and a folder's files
    moved to the trash by Move to trash are kept in trashed.json by their hashes, as sync's own
    trash steps keep them, so a song a winning edit brings back comes from this copy's trash;
    nothing kept while the library isn't paired, by a trash that says only whether, or when
    nothing went."""
    from musikata_core.sync import apply

    bin_ = tmp_path / "Trash"
    bin_.mkdir()
    paired = [True]

    def to_trash_at(full: str) -> str:
        where = str(bin_ / os.path.basename(full))
        shutil.move(full, where)
        return where

    song_hash, cover_sha = lib.look(SONG).hash, lib.look("LD/cover.jpg").sha256
    os.makedirs(lib.full("Live"))
    shutil.copyfile(lib.full(MP3), lib.full("Live/1.mp3"))
    live_hash = lib.look("Live/1.mp3").hash
    move = journal.kept_trash(lib.root, to_trash_at, lambda: paired[0])
    assert move(lib.full(SONG)) and move(lib.full("LD/cover.jpg")) and move(lib.full("Live"))
    kept = {b.path: b for b in apply.load_binned(lib.root)}
    assert set(kept) == {SONG, "LD/cover.jpg", "Live/1.mp3"}
    assert (kept[SONG].trash, kept[SONG].hash, kept[SONG].sha256) == (
        str(bin_ / "01.flac"), song_hash, None)  # fmt: skip
    assert (kept["LD/cover.jpg"].hash, kept["LD/cover.jpg"].sha256) == (None, cover_sha)
    assert kept["Live/1.mp3"].trash == str(bin_ / "Live" / "1.mp3")
    assert kept["Live/1.mp3"].hash == live_hash
    paired[0] = False
    assert move(lib.full(MP3)) and len(apply.load_binned(lib.root)) == 3
    paired[0] = True
    note = lib.full("LD/note.txt")
    with open(note, "w") as f:
        f.write("ripped")
    gone = journal.kept_trash(lib.root, lambda f: os.remove(f) is None, lambda: True)
    assert gone(note) and not os.path.exists(note)  # it says only whether: nothing kept
    with open(note, "w") as f:
        f.write("ripped")
    assert not journal.kept_trash(lib.root, lambda f: None, lambda: True)(note)  # it couldn't
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    assert journal.kept_trash(lib.root, to_trash_at, lambda: True)(str(outside))
    assert len(apply.load_binned(lib.root)) == 3


def test_a_trash_place_that_can_t_be_kept_is_said_and_a_file_unread_passed_by(
    lib, tmp_path, caplog
):
    from musikata_core.sync import apply

    bin_ = tmp_path / "Bin"
    bin_.mkdir()
    os.makedirs(lib.full("Live"))
    (tmp_path / "Music" / "Live" / "locked.txt").write_text("x")
    (tmp_path / "Music" / "Live" / "locked.txt").chmod(0)
    shutil.copyfile(lib.full(MP3), lib.full("Live/1.mp3"))
    os.makedirs(apply.binned_path(lib.root))  # trashed.json can't be written: a folder there

    def to_trash_at(full: str) -> str:
        where = str(bin_ / os.path.basename(full))
        os.chmod(os.path.join(full, "locked.txt"), 0o644)
        shutil.move(full, where)
        return where

    assert journal.kept_trash(lib.root, to_trash_at, lambda: True)(lib.full("Live"))
    assert "couldn't be kept" in caplog.text


def _original_date(path: str) -> None:
    """Another program's frame: the original release's full date (ID3v2.4's TDOR), which an
    ID3v2.3 tag holds as its year alone (TORY)."""
    import mutagen
    import mutagen.id3

    f = mutagen.File(path)
    if f.tags is None:
        f.add_tags()
    f.tags.add(mutagen.id3.TDOR(encoding=3, text="2001-05-03"))
    f.save(v2_version=4)


def test_a_save_that_changes_another_programs_frames_logs_them_as_outside(made, tmp_path):
    """Decision 4 of Dec 12: MusiKata's save in ID3v2.3 makes another program's v2.4 date
    (TDOR, 2001-05-03) a year (TORY, 2001): the file's fingerprint changes beyond its fields,
    and the save logs it as `outside` too, a part of the same save, the record taking the new
    fingerprint and whole hash, so no copy plans a fetch of bytes no copy holds and no scan
    logs it again. An MP3 and a WAV."""
    from fakes import wav

    root = tmp_path / "Music"
    (root / "LD").mkdir(parents=True)
    shutil.copyfile(made["mp3"], root / MP3)
    wav(str(root / "LD" / "03.wav"), 3, "Gull")
    for p in (MP3, "LD/03.wav"):
        _original_date(str(root / p))
    look = journal.looker(str(root))
    log, keeper = logs.Log(OWN), MemoryKeeper()
    rec = record.start(LIBRARY, OWN, ME, [look(p) for p in (MP3, "LD/03.wav")])
    before = {p: rec.rows[p].nonsound for p in (MP3, "LD/03.wav")}
    saved: list[record.Record] = []
    j = Journal(now_ms=lambda: 1, name=lambda: "Desktop")
    j.attach(log, keeper, ME, record=rec, save_record=saved.append, look=look,
             whole=lambda p: scanner.whole_hash(scanner.full_path(str(root), p)))  # fmt: skip
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        r = Root(str(root), index, FakeClock(WHEN), j, log, keeper, look)
        jobs = [Job(r.full(p), {"title": "Retitled"}) for p in (MP3, "LD/03.wav")]
        batch(r, jobs, lambda job: tags.save(job.path, job.changes, id3_version="2.3",
                                             audio_hash=scanner.audio_hash))  # fmt: skip
    finally:
        index.close()
    made_ = r.entries(0)
    assert [e.kind for e in made_] == [logs.OUTSIDE, logs.TAGS]
    assert [journal.part_of(e) for e in made_] == [(1, 2), (2, 2)]
    outside = {c["path"]: c for c in made_[0].obj["changes"]}
    assert sorted(outside) == sorted([MP3, "LD/03.wav"])
    for p in outside:
        now = look(p)
        assert now.nonsound != before[p] and outside[p]["nonsound"] == now.nonsound
        assert outside[p]["sha256"] == scanner.whole_hash(r.full(p))
        assert saved[-1].rows[p].nonsound == now.nonsound
    diff = record.difference(saved[-1].rows, {p: look(p) for p in (MP3, "LD/03.wav")})
    assert diff.changes == ()  # nothing for a scan to log again
