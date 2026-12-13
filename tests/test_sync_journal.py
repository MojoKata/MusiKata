"""The logging edges (src/musikata_core/sync/journal.py; A8.10, A8.12, R20.13): what each writer of
a save reports becoming the entries of the kinds A8.10 defines, only what it wrote; a save of
several kinds or past what an entry holds made entries marked as its parts, which a receiver lands
only together; the values kept beside the files (settings, exclusions, playlists, rules,
dismissals) as entries; the journal logging only while attached and paired, its entries made,
kept and applied in the own log, the record brought up so the next scan logs nothing again, and
stopping (the record as it was) when an entry can't be made or kept.

Why: a save not logged never reaches the other copies, one logged with what it didn't write sends
values over theirs, and one the next scan logs again is applied twice and listed as a conflict with
itself (testing.md, "Shapes": `sync.journal`)."""

import dataclasses
import hashlib
from datetime import UTC, datetime

import pytest
from syncsim import LIBRARY, MemoryKeeper, computer_id, digest, log_id

from musikata_core import history
from musikata_core.art import ImageWritten
from musikata_core.organize import Moved, Trashed
from musikata_core.sync import journal, record
from musikata_core.sync import log as logs
from musikata_core.sync.journal import Journal, Wrote
from musikata_core.sync.record import Row
from musikata_core.tags import AudioInfo, Picture, Tags, Written

ROOT = "/music"
OWN = log_id(1)
ME = computer_id(1)
H1, H2 = digest("one"), digest("two")
SONG, OTHER = "Lumen Drift/Glass Harbor/04 Signal Fires.flac", "Marrow Oak/Kindling.flac"
INFO = AudioInfo("flac", 200.0, 900, 44100, 2, 16)
COVER = Picture(3, "image/jpeg", b"\xff\xd8 a cover")


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def full(path: str) -> str:
    return f"{ROOT}/{path}"


def written(path: str = SONG, changed: tuple[str, ...] = ("year",), **kw: object) -> Written:
    tags = Tags(**{"title": "Signal Fires", "year": 2019, **kw})  # type: ignore[arg-type]
    return Written(full(path), tags, INFO, H1, 10, 1, Tags(title="Signal Fires", year=2018),
                   changed)  # fmt: skip


def report(saved: list[object], **kw: object) -> list[tuple[str, dict[str, object]]]:
    kw.setdefault("whole", lambda p: digest(p))
    wrote = journal.reported(ROOT, saved, **kw)  # type: ignore[arg-type]
    return [(w.kind, dict(w.change)) for w in wrote]


# ---------- what a save wrote: one row per writer and kind


TAGS_CASES = {
    "a field": (written(changed=("year",)), {"year": 2019}),
    "a full date": (written(changed=("year",), date="2019-05-01"), {"year": "2019-05-01"}),
    "genres by the entry's name": (
        written(changed=("genres",), genres=("Electronic", "Ambient")),
        {"genre": ["Electronic", "Ambient"]},
    ),
    "a field cleared": (written(changed=("title",), title=None), {"title": None}),
    "a rating in the file": (written(changed=("rating",), rating=4), {"rating": 4}),
    "the cover by its hash": (
        dataclasses.replace(written(changed=("cover",)), cover_after=COVER),
        {"cover": digest_bytes(COVER.data)},
    ),
}


def test_a_song_s_fields_written_are_a_tags_change_of_those_fields_alone():
    for name, (w, fields) in TAGS_CASES.items():
        assert report([w]) == [("tags", {"path": SONG, "hash": H1, "fields": fields})], name


def test_a_cover_taken_out_is_null_and_other_pictures_their_hashes_in_order():
    gone = dataclasses.replace(written(changed=("cover",)), cover_after=None)
    assert report([gone])[0][1]["fields"] == {"cover": None}
    two = (Picture(4, "image/png", b"back"), Picture(5, "image/png", b"leaflet"))
    others = dataclasses.replace(written(changed=("others",)), others_after=two)
    assert report([others])[0][1]["fields"] == {"others": [digest_bytes(b"back"),
                                                            digest_bytes(b"leaflet")]}  # fmt: skip
    none = dataclasses.replace(written(changed=("others",)), others_after=None)
    assert report([none])[0][1]["fields"] == {"others": []}


def test_a_rating_kept_in_ratings_json_is_a_rating_entry_never_a_tag():
    apart = dataclasses.replace(written(changed=("rating",), rating=5), apart=("rating",))
    assert report([apart]) == [("rating", {"path": SONG, "hash": H1, "stars": 5})]
    both = dataclasses.replace(written(changed=("year", "rating"), rating=0), apart=("rating",))
    assert report([both]) == [
        ("tags", {"path": SONG, "hash": H1, "fields": {"year": 2019}}),
        ("rating", {"path": SONG, "hash": H1, "stars": 0}),
    ]
    cleared = dataclasses.replace(written(changed=("rating",), rating=None), apart=("rating",))
    assert report([cleared])[0][1]["stars"] == 0


def test_a_song_written_with_nothing_changed_reports_nothing():
    assert report([written(changed=())]) == []
    unchanged_apart = dataclasses.replace(written(changed=()), apart=("rating",))
    assert report([unchanged_apart]) == []


def test_an_image_file_new_changed_or_removed_is_a_file_a_replace_or_a_trash():
    path = "Lumen Drift/Glass Harbor/cover.jpg"
    new = ImageWritten(full(path), None, b"new")
    changed = ImageWritten(full(path), b"old", b"new")
    removed = ImageWritten(full(path), b"old", None)
    same = ImageWritten(full(path), b"old", b"old")
    made = {"path": path, "sha256": digest_bytes(b"new"), "size": 3}
    assert report([new]) == [("file", made)]
    assert report([changed]) == [("replace", {"path": path, "hash": digest_bytes(b"old"),
                                              "new": made})]  # fmt: skip
    assert report([removed]) == [("trash", {"path": path, "hash": digest_bytes(b"old")})]
    assert report([same]) == []


def test_a_move_under_the_root_is_a_move_and_one_brought_in_a_new_file():
    assert report([Moved(full(OTHER), full(SONG), H1)]) == [
        ("move", {"from": SONG, "to": OTHER, "hash": H1})
    ]
    brought = Moved(full(OTHER), "/elsewhere/in.flac", H2, written(OTHER, ("title",), title="In"))
    kind, change = report([brought])[0]
    assert kind == "file"
    assert change == {"path": OTHER, "sha256": digest(full(OTHER)), "size": 10, "hash": H2,
                      "fields": {"title": "In"}}  # fmt: skip
    as_was = Moved(full(OTHER), "/elsewhere/in.flac", H2, written(OTHER, ()))
    assert "fields" not in report([as_was])[0][1]
    plain = Moved(full(OTHER), "/elsewhere/in.flac", None)
    assert report([plain]) == [("file", {"path": OTHER, "sha256": digest(full(OTHER)),
                                         "size": 0})]  # fmt: skip


def test_a_file_brought_in_is_logged_as_the_scan_reads_it_when_it_can():
    row = Row(OTHER, 12, H2, None, digest("ns"), {"title": "In"}, 5)
    brought = Moved(full(OTHER), "/elsewhere/in.flac", H2)
    assert report([brought], look={OTHER: row}.get) == [
        ("file", {"path": OTHER, "sha256": digest(full(OTHER)), "size": 12, "hash": H2,
                  "fields": {"title": "In"}, "nonsound": digest("ns"),
                  "added": "1970-01-01T00:00:00.005Z"})
    ]  # fmt: skip


def test_a_file_brought_in_that_can_t_be_read_is_left_to_the_next_scan():
    brought = Moved(full(OTHER), "/elsewhere/in.flac", H2)
    assert report([brought], whole=lambda p: None) == []


def test_a_trash_is_a_song_each_and_a_file_that_isn_t_one_by_the_record_s_whole_hash():
    folder = Trashed(full("Lumen Drift"), None, ((SONG, H1), ("Lumen Drift/b.flac", H2)))
    assert report([folder]) == [("trash", {"path": SONG, "hash": H1}),
                                ("trash", {"path": "Lumen Drift/b.flac", "hash": H2})]  # fmt: skip
    assert report([Trashed(full(SONG), H1)]) == [("trash", {"path": SONG, "hash": H1})]
    booklet = "Lumen Drift/booklet.pdf"
    rows = {booklet: Row(booklet, 3, None, digest("pdf"))}
    assert report([Trashed(full(booklet))], look=rows.get) == [
        ("trash", {"path": booklet, "hash": digest("pdf")})
    ]
    assert report([Trashed(full(booklet))]) == [("trash", {"path": booklet, "hash": None})]


def test_a_file_outside_the_root_or_of_no_writer_is_passed_by():
    outside = "/elsewhere/x.flac"
    saved = [
        dataclasses.replace(written(), path=outside),
        ImageWritten("/elsewhere/cover.jpg", None, b"x"),
        Moved(outside, full(SONG), H1),
        Trashed(outside, H1),
        "what no writer gives",
    ]
    assert report(saved) == []


# ---------- values kept beside the files


def test_settings_changed_are_one_change_each_by_their_path_in_the_file():
    old = {"format": 1, "tags": {"history_days": 90, "id3_version": "2.4"}, "organize": {}}
    new = {"format": 2, "tags": {"history_days": 30, "id3_version": "2.4"},
           "organize": {"layout": "{artist}"}, "skip": ["Live"]}  # fmt: skip
    got = [(w.kind, dict(w.change)) for w in journal.settings_changed(old, new)]
    assert got == [
        ("settings", {"setting": "organize", "value": None}),
        ("settings", {"setting": "organize.layout", "value": "{artist}"}),
        ("settings", {"setting": "skip", "value": ["Live"]}),
        ("settings", {"setting": "tags.history_days", "value": 30}),
    ]
    assert journal.settings_changed(new, new) == []


def test_exclusions_playlists_rules_and_dismissals_are_their_own_kinds():
    assert journal.excluded("Live") == Wrote("exclude", {"path": "Live"})
    assert journal.included("Live") == Wrote("include", {"path": "Live"})
    listed = journal.playlist("Road Trip.m3u8", [(SONG, H1), ("gone.mp3", None)])
    assert (listed.kind, dict(listed.change)) == (
        "playlist",
        {"path": "Road Trip.m3u8", "lines": [[SONG, H1], ["gone.mp3", None]]},
    )
    ruled = journal.rule("Best.m3u8", {"rating": 5})
    assert (ruled.kind, dict(ruled.change)) == (
        "rule",
        {"path": "Best.m3u8", "rule": {"rating": 5}},
    )
    assert journal.dismissed("k") == Wrote("dismiss", {"key": "k"})
    assert journal.restored("k") == Wrote("restore", {"key": "k"})


def test_a_dismissal_s_key_is_the_same_whatever_the_text_s_form_and_the_fields_order():
    nfc, nfd = "Café", "Café"
    a = journal.dismissal_key("misnamed", hash=H1, fields={"title": nfc, "year": 1999},
                              cover=b"pic")  # fmt: skip
    b = journal.dismissal_key("misnamed", hash=H1, fields={"year": 1999, "title": nfd},
                              cover=b"pic")  # fmt: skip
    assert a == b and a.startswith(f"misnamed:{H1}:") and a.endswith(digest_bytes(b"pic"))
    assert journal.dismissal_key("misnamed", hash=H1, fields={"title": nfc}) != a
    assert journal.dismissal_key("misnamed", hash=H1, fields={"title": nfc, "year": 1999}) != a
    assert journal.dismissal_key("other", hash=H1, fields={"title": nfc, "year": 1999},
                                 cover=b"pic") != a  # fmt: skip
    assert journal.dismissal_key("misnamed", hash=H1).endswith(":")
    assert journal.dismissal_key("junk", size=7, sha256=H2) == f"junk:7:{H2}"
    assert journal.dismissal_key("names", about=nfd) == f"names:{nfc}"


def _songs(*paths: str) -> dict[str, Row]:
    return {p: Row(p, 10, digest(p)) for p in paths}


FOLLOW_CASES = {  # the save's changes, the record's rows before it, the keys dismissed: logged
    "a folder's songs moved out, its cover dismissal follows": (
        [
            ("move", "LD/01.flac", "Lumen Drift/01.flac"),
            ("move", "LD/02.flac", "Lumen Drift/02.flac"),
        ],
        _songs("LD/01.flac", "LD/02.flac") | {"LD/cover.jpg": Row("LD/cover.jpg", 3, None, H2)},
        {"cover-small:LD"},
        [("dismiss", "cover-small:Lumen Drift"), ("restore", "cover-small:LD")],
    ),
    "every kind about the folder, and none about another": (
        [("move", "LD/01.flac", "New/01.flac")],
        _songs("LD/01.flac", "Other/x.flac"),
        {"album-differs:LD", "path-differs:LD", "cover-none:Other", "same-song:LD"},
        [
            ("dismiss", "album-differs:New"),
            ("dismiss", "path-differs:New"),
            ("restore", "album-differs:LD"),
            ("restore", "path-differs:LD"),
        ],
    ),
    "to the folder most of its songs went to": (
        [
            ("move", "LD/01.flac", "A/01.flac"),
            ("move", "LD/02.flac", "B/02.flac"),
            ("move", "LD/03.flac", "B/03.flac"),
        ],
        _songs("LD/01.flac", "LD/02.flac", "LD/03.flac"),
        {"cover-none:LD"},
        [("dismiss", "cover-none:B"), ("restore", "cover-none:LD")],
    ),
    "a song left behind: the folder keeps its dismissals": (
        [("move", "LD/01.flac", "New/01.flac")],
        _songs("LD/01.flac", "LD/02.flac"),
        {"cover-none:LD"},
        [],
    ),
    "the song left behind trashed by the same save: it follows": (
        [("move", "LD/01.flac", "New/01.flac"), ("trash", "LD/02.flac")],
        _songs("LD/01.flac", "LD/02.flac"),
        {"cover-none:LD"},
        [("dismiss", "cover-none:New"), ("restore", "cover-none:LD")],
    ),
    "a song moved in: the folder keeps its dismissals": (
        [("move", "LD/01.flac", "New/01.flac"), ("move", "Old/09.flac", "LD/09.flac")],
        _songs("LD/01.flac", "Old/09.flac"),
        {"cover-none:LD", "cover-none:Old"},
        [("dismiss", "cover-none:LD"), ("restore", "cover-none:Old")],
    ),
    "renamed within its folder: nothing follows": (
        [("move", "LD/01.flac", "LD/01 Tidewater.flac")],
        _songs("LD/01.flac"),
        {"cover-none:LD"},
        [],
    ),
    'the root\'s own songs, about "."': (
        [("move", "01.flac", "LD/01.flac")],
        _songs("01.flac"),
        {"cover-none:."},
        [("dismiss", "cover-none:LD"), ("restore", "cover-none:.")],
    ),
    "a folder with no dismissal: nothing": (
        [("move", "LD/01.flac", "New/01.flac")],
        _songs("LD/01.flac"),
        set(),
        [],
    ),
    "no move: nothing": ([("trash", "LD/01.flac")], _songs("LD/01.flac"), {"cover-none:LD"}, []),
}


@pytest.mark.parametrize("case", FOLLOW_CASES)
def test_a_saves_moves_carry_the_dismissals_about_the_folder_they_left(case):
    """Decision 6 of Dec 12 (R20.24, A8.11): a folder a save's moves leave with no song has the
    dismissals about it follow its songs, as the local follow makes them (attention.follows), and
    the save logs each: restored under the old folder's key, dismissed under the new one's."""
    made, rows, standing, logged = FOLLOW_CASES[case]
    wrote = [
        Wrote("move", {"from": c[1], "to": c[2], "hash": digest(c[1])})
        if c[0] == "move"
        else Wrote("trash", {"path": c[1], "hash": digest(c[1])})
        for c in made
    ]
    got = journal.followed(wrote, rows, standing.__contains__)
    assert [(w.kind, w.change["key"]) for w in got] == logged


def test_the_dismissals_in_effect_are_read_from_ignored_json(tmp_path):
    """The folder dismissals in effect, by their keys: each kind about a folder, the newest of a
    kind and folder counting (a restoral over its dismissal); a song's or a name's never."""
    from musikata_core import rootfiles

    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    t1, t2 = "2026-12-12T10:00:00Z", "2026-12-12T11:00:00Z"
    kept = [
        rootfiles.Dismissal("cover-none", "LD", None, 1.0, t1),
        rootfiles.Dismissal("album-differs", "LD", None, 1.0, t1),
        rootfiles.Dismissal("album-differs", "LD", None, 0.0, t2),  # restored since
        rootfiles.Dismissal("path-differs", ".", None, 1.0, t1),
        rootfiles.Dismissal("same-song", "LD/01.flac", H1, 1.0, t1),
        rootfiles.Dismissal("names-artist", "LD", None, None, t1),
    ]
    rootfiles.save_ignored(rootfiles.ignored_of(str(root)), kept)
    standing = journal.folder_dismissals(str(root))
    assert sorted(k for k in ("cover-none:LD", "album-differs:LD", "path-differs:.",
                              "same-song:LD/01.flac", "names-artist:LD") if standing(k)) == [
        "cover-none:LD", "path-differs:."
    ]  # fmt: skip
    assert not journal.folder_dismissals(str(tmp_path / "none"))("cover-none:LD")


def test_each_kind_s_description_says_what_it_holds():
    one, two = [{"path": "a", "setting": "tags.x"}], [{"path": "a"}, {"path": "b"}]
    assert journal.describe("tags", [{"fields": {"year": 1}}]) == "Year on 1 song"
    assert journal.describe("rating", two) == "Rating on 2 songs"
    assert journal.describe("trash", one) == "Moved to the trash: 1 file"
    assert journal.describe("settings", one) == "Settings: tags.x"
    four = [{"setting": f"s{i}"} for i in range(4)]
    assert journal.describe("settings", four) == "Settings: s0, s1, s2 and more"
    assert journal.describe("exclude", one) == "Excluded: a"
    assert journal.describe("include", [{"path": str(i)} for i in range(4)]) == (
        "Included again: 0, 1, 2 and more"
    )
    assert journal.describe("dismiss", one) == "Dismissed: 1 entry"
    assert journal.describe("restore", two) == "Restored: 2 entries"
    assert journal.describe("move", two) == "Moved: 2 files"


# ---------- a save's entries


def test_a_save_s_kinds_are_entries_in_order_moves_first_and_trashes_last():
    wrote = [
        Wrote("trash", {"path": "a"}),
        Wrote("tags", {"path": "b", "fields": {"year": 1}}),
        Wrote("move", {"from": "c", "to": "d", "hash": H1}),
        Wrote("tags", {"path": "e", "fields": {"title": "x"}}),
        Wrote("rating", {"path": "b", "stars": 3}),
    ]
    got = journal.parts(wrote)
    assert [p.kind for p in got] == ["move", "tags", "rating", "trash"]
    assert [len(p.changes) for p in got] == [1, 2, 1, 1]


def test_a_save_past_what_an_entry_holds_is_split_under_it_each_change_whole():
    changes = [Wrote("tags", {"path": f"s{i}", "fields": {"lyrics": "x" * 90}}) for i in range(10)]
    one = journal._bytes(changes[0].change)
    got = journal.parts(changes, most=3 * one)
    assert [len(p.changes) for p in got] == [3, 3, 3, 1]
    assert [c["path"] for p in got for c in p.changes] == [f"s{i}" for i in range(10)]
    alone = journal.parts(changes[:2], most=one - 1)  # one past it: alone in an entry
    assert [len(p.changes) for p in alone] == [1, 1]


# ---------- the journal


@dataclasses.dataclass
class Copy:
    """One copy's folder as the scan reads it (`disk`), its log, keeper and record."""

    disk: dict[str, Row]
    journal: Journal
    log: logs.Log
    keeper: MemoryKeeper
    saved: list[record.Record]
    grew: list[int]


def copy(disk: dict[str, Row] | None = None, paired: bool = True, attach: bool = True) -> Copy:
    disk = dict(
        disk
        or {
            SONG: Row(SONG, 10, H1, None, digest("ns"), {"year": 2018}, 1),
            OTHER: Row(OTHER, 20, H2, None, digest("ns2"), {"title": "K"}, 2),
        }
    )
    log = logs.Log(OWN)
    keeper = MemoryKeeper()
    saved: list[record.Record] = []
    grew: list[int] = []
    j = Journal(now_ms=lambda: 1_700_000_000_000, name=lambda: "Desk‮top", paired=lambda: paired)
    if attach:
        rec = record.start(LIBRARY, OWN, ME, disk.values())
        j.attach(log, keeper, ME, record=rec, save_record=saved.append, look=disk.get,
                 grew=lambda: grew.append(1))  # fmt: skip
    return Copy(disk, j, log, keeper, saved, grew)


def test_nothing_is_logged_until_attached_nor_while_the_library_isn_t_paired():
    for c in (copy(attach=False), copy(paired=False)):
        got = c.journal.log([Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 1}})])
        assert got.entries == [] and c.keeper.entries == {} and c.grew == []
        assert not c.journal.logging
    c = copy()
    assert c.journal.logging and c.journal.log([]).entries == []
    c.journal.detach()
    assert not c.journal.logging and c.journal.record is None


def test_a_save_of_one_kind_is_one_entry_with_no_part_applied_as_this_copy_s():
    c = copy()
    c.disk[SONG] = dataclasses.replace(c.disk[SONG], fields={"year": 2019}, nonsound=digest("n2"))
    got = c.journal.log([Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 2019}})])
    (e,) = got.entries
    assert (e.log, e.n, e.kind, e.computer) == (OWN, 1, "tags", ME)
    assert "part" not in e.obj and "name" not in e.obj and e.obj["description"] == "Year on 1 song"
    assert c.keeper.entries[OWN, 1] == e.data
    assert c.log.highest(OWN) == 1 and c.log.applied[OWN] == 1 and c.grew == [1]
    assert got.stopped == ""


def test_an_entry_that_places_a_file_carries_the_author_s_name_cleaned():
    c = copy()
    c.disk[OTHER + ".b"] = Row(OTHER + ".b", 20, H2, None, None, {"title": "K"})
    del c.disk[OTHER]
    (e,) = c.journal.log([Wrote("move", {"from": OTHER, "to": OTHER + ".b", "hash": H2})]).entries
    assert e.obj["name"] == "Desktop"


def test_a_save_of_several_kinds_is_entries_marked_as_its_parts():
    c = copy()
    wrote = [Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 2019}}),
             Wrote("rating", {"path": SONG, "hash": H1, "stars": 4})]  # fmt: skip
    got = c.journal.log(wrote).entries
    assert [(e.n, e.kind, e.obj["part"]) for e in got] == [(1, "tags", [1, 2]),
                                                           (2, "rating", [2, 2])]  # fmt: skip
    assert got[1].seen == {OWN: 1}


def test_the_record_is_brought_up_with_the_save_so_the_next_scan_logs_nothing():
    c = copy()
    before = c.journal.record
    assert before is not None
    moved = "Lumen Drift/Signal Fires.flac"
    c.disk[moved] = dataclasses.replace(c.disk.pop(SONG), path=moved, fields={"year": 2019},
                                        added=None)  # fmt: skip  # its fingerprint as it was
    del c.disk[OTHER]
    c.disk["cover.jpg"] = Row("cover.jpg", 3, None, digest_bytes(b"new"))
    wrote = [
        Wrote("move", {"from": SONG, "to": moved, "hash": H1}),
        Wrote("tags", {"path": moved, "hash": H1, "fields": {"year": 2019}}),
        Wrote("trash", {"path": OTHER, "hash": H2}),
        Wrote("file", {"path": "cover.jpg", "sha256": digest_bytes(b"new"), "size": 3}),
    ]
    got = c.journal.log(wrote)
    rec = c.journal.record
    assert rec is not None and c.saved == [rec]
    assert rec.rows == dict(sorted(c.disk.items())) | {
        moved: dataclasses.replace(c.disk[moved], added=1)
    }
    assert rec.rows[moved].added == 1  # when it was added, kept through the move
    assert (rec.log, rec.n) == (OWN, 4) and rec.seen[OWN] == (4, got.entries[-1].fingerprint)
    diff = record.difference(rec.rows, c.disk, whole=lambda p: None)
    assert diff.changes == ()


def test_the_record_keeps_what_it_had_seen_of_other_logs_and_its_added_times():
    c = copy()
    rec = c.journal.record
    assert rec is not None
    other = log_id(2)
    seen = dataclasses.replace(rec, seen={other: (7, digest("x"))})
    c.journal.attach(c.log, c.keeper, ME, record=seen, save_record=c.saved.append, look=c.disk.get)
    c.journal.log([Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 2018}})])
    after = c.journal.record
    assert after is not None and after.seen[other] == (7, digest("x"))
    assert after.rows[SONG].added == 1


def test_a_folder_excluded_is_forgotten_by_the_record_its_exclusion_logged():
    c = copy()
    got = c.journal.log([journal.excluded("Lumen Drift")])
    assert [e.kind for e in got.entries] == ["exclude"]
    rec = c.journal.record
    assert rec is not None and set(rec.rows) == {OTHER}


def test_an_entry_that_can_t_be_made_or_kept_stops_the_logging_the_record_as_it_was():
    c = copy()
    rec = c.journal.record
    c.log.mark_applied(OWN, 3)  # made more of its own log than it holds: OwnLogCut
    got = c.journal.log([Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 1}})])
    assert got.entries == [] and "held to 0 of 3" in got.stopped
    assert c.journal.record == rec and c.saved == []
    c = copy()
    rec = c.journal.record
    c.keeper.fail.add("keep")
    got = c.journal.log([Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 1}})])
    assert got.entries == [] and "couldn't be kept" in got.stopped
    assert c.journal.record == rec and c.log.highest(OWN) == 0 and c.grew == []


def test_a_save_stopped_partway_keeps_the_entries_made_but_leaves_the_record():
    c = copy()
    rec = c.journal.record
    big = {"path": SONG, "hash": H1, "fields": {"lyrics": "x" * (logs.MAX_ENTRY + 1)}}
    wrote = [Wrote("move", {"from": OTHER, "to": "x.flac", "hash": H2}), Wrote("tags", big)]
    got = c.journal.log(wrote)
    assert [e.kind for e in got.entries] == ["move"] and "past" in got.stopped
    assert c.journal.record == rec and c.grew == [1]


def test_without_a_record_only_the_log_is_written():
    c = copy()
    c.journal.attach(c.log, c.keeper, ME)
    assert c.journal.rows()(SONG) is None
    got = c.journal.log([Wrote("rating", {"path": SONG, "hash": H1, "stars": 2})])
    assert len(got.entries) == 1 and c.journal.record is None


def test_the_record_s_rows_answer_reported_for_a_trashed_file_s_whole_hash():
    c = copy()
    assert c.journal.rows()(SONG) == c.disk[SONG]


# ---------- a save in parts lands as one


def _entries(c: Copy) -> list[logs.Entry]:
    return [logs.read(c.keeper.entries[OWN, n]) for n in range(1, c.log.highest(OWN) + 1)]


def test_a_receiver_lands_a_save_s_parts_only_once_it_holds_them_all():
    c = copy()
    c.journal.log([Wrote("rating", {"path": "a", "hash": H1, "stars": 1})])
    c.journal.log([Wrote("tags", {"path": SONG, "hash": H1, "fields": {"year": 1}}),
                   Wrote("rating", {"path": SONG, "hash": H1, "stars": 3}),
                   Wrote("trash", {"path": OTHER, "hash": H2})])  # fmt: skip
    c.journal.log([Wrote("rating", {"path": "b", "hash": H1, "stars": 2})])
    every = _entries(c)
    assert [journal.part_of(e) for e in every] == [None, (1, 3), (2, 3), (3, 3), None]
    assert journal.complete(every) == every
    assert journal.complete(every[:3]) == every[:1]  # the save's last part not held: none of it
    assert journal.complete(every[:1]) == every[:1]
    assert journal.complete(every[2:]) == every[2:]  # its first part applied already: the rest
    theirs = copy()
    theirs.journal.attach(logs.Log(log_id(2)), theirs.keeper, computer_id(2))
    theirs.journal.log([Wrote("tags", {"path": "x", "hash": H1, "fields": {"year": 1}}),
                        Wrote("rating", {"path": "x", "hash": H1, "stars": 3})])  # fmt: skip
    other = [logs.read(theirs.keeper.entries[log_id(2), n]) for n in (1, 2)]
    mixed = [every[0], other[0], every[1], every[2]]
    assert journal.complete(mixed) == [every[0]]  # each log cut on its own
    assert journal.complete([every[0], *other]) == [every[0], *other]


def test_a_part_not_of_its_shape_is_taken_as_a_save_of_one():
    c = copy()
    for bad in ([1], [0, 2], [2, 1], [1, 1], ["1", "2"], [1, True], "1/2", None):
        log = logs.Log(log_id(9))
        e = log.make(ME, 1, "tags", "x", [], extra={"part": bad})
        assert journal.part_of(e) is None, bad
    assert c


@pytest.mark.slow
def test_a_save_past_64_mib_is_split_into_entries_under_it_that_land_as_one():
    c = copy()
    lyric = "la " * 2_000_000  # some 6 MB a song
    wrote = [Wrote("tags", {"path": f"s{i}.flac", "hash": H1, "fields": {"lyrics": lyric}})
             for i in range(12)]  # fmt: skip
    got = c.journal.log(wrote)
    assert got.stopped == "" and len(got.entries) == 2
    assert all(len(e.data) <= logs.MAX_ENTRY for e in got.entries)
    assert [e.obj["part"] for e in got.entries] == [[1, 2], [2, 2]]
    assert sum(len(e.obj["changes"]) for e in got.entries) == 12
    assert journal.complete(got.entries[:1]) == []
    assert journal.complete(got.entries) == got.entries


def test_a_playlist_s_file_made_renamed_or_trashed_is_a_file_a_move_or_a_trash():
    lines = ((SONG, H1),)
    made = journal.new_file("P.m3u8", b"#EXTM3U\n", lines=lines)
    assert (made.kind, dict(made.change), made.lines) == (
        "file",
        {"path": "P.m3u8", "sha256": digest_bytes(b"#EXTM3U\n"), "size": 8},
        lines,
    )
    assert journal.new_file("S.m3u8", b"x", rule="{}").rule == "{}"
    assert journal.moved("P.m3u8", "Q.m3u8", H2) == Wrote(
        "move", {"from": "P.m3u8", "to": "Q.m3u8", "hash": H2}
    )
    assert journal.trashed("P.m3u8", H2) == Wrote("trash", {"path": "P.m3u8", "hash": H2})


def test_the_record_keeps_a_playlist_s_list_or_rule_through_its_changes():
    plain = {
        "P.m3u8": Row("P.m3u8", 8, None, digest("p")),
        "Q.m3u8": Row("Q.m3u8", 8, None, digest("p")),
    }
    lines = ((SONG, H1),)
    rows = journal.rows_after({}, [journal.new_file("P.m3u8", b"x", lines=lines)], plain.get)
    assert rows["P.m3u8"].lines == lines and rows["P.m3u8"].playlist
    del plain["P.m3u8"]
    moved = journal.rows_after(rows, [journal.moved("P.m3u8", "Q.m3u8", digest("p"))], plain.get)
    assert set(moved) == {"Q.m3u8"} and moved["Q.m3u8"].lines == lines
    plain["P.m3u8"] = plain["Q.m3u8"]
    rows = journal.rows_after({}, [journal.rule("P.m3u8", "{}")], plain.get)
    assert rows["P.m3u8"].rule == "{}" and rows["P.m3u8"].lines is None
    again = journal.rows_after(rows, [journal.playlist("P.m3u8", lines)], plain.get)
    assert again["P.m3u8"].lines == lines and again["P.m3u8"].rule is None


def test_a_dismissal_s_key_is_worked_out_from_the_folder(tmp_path):
    root = str(tmp_path)
    (tmp_path / "notes.txt").write_bytes(b"some notes")
    tags = Tags(title="Signal Fires", year=2019)
    song = journal.key_of(root, "misnamed", SONG, H1, lambda p: tags)
    assert song == journal.dismissal_key("misnamed", hash=H1, fields={"title": "Signal Fires",
                                                                      "year": 2019})  # fmt: skip
    unknown = journal.key_of(root, "misnamed", SONG, H1, lambda p: None)
    assert unknown == journal.dismissal_key("misnamed", hash=H1)
    assert journal.key_of(root, "junk", "notes.txt", None, lambda p: None) == (
        f"junk:10:{digest_bytes(b'some notes')}"
    )
    assert journal.key_of(root, "album", "Lumen Drift", None, lambda p: None) == "album:Lumen Drift"


# ---------- the change history's entries of sync


def _row(path: str, ident: str, **fields: object) -> Row:
    return Row(path, 10, ident, None, None, fields)


def test_a_received_batch_s_files_keep_what_undo_can_put_back():
    from musikata_core.sync import apply

    song = (SONG, H1)
    steps = [
        apply.Step("tags", SONG, song, was=_row(SONG, H1, year=2018, genre=["A"], cover="c1"),
                   now=_row(SONG, H1, year=2019, genre=["A"], cover="c2", title="T")),
        apply.Step("tags", OTHER, (OTHER, H2), was=_row(OTHER, H2, cover="c1"),
                   now=_row(OTHER, H2, cover="c2")),  # a picture alone: nothing to put back
        apply.Step("move", "a.flac", ("a.flac", H2), to="b.flac"),
        apply.Step("place", "new.flac", ("new.flac", H1), now=_row("new.flac", H1)),
        apply.Step("place", "other.flac", ("other.flac", H2)),
        apply.Step("trash", "gone.flac", ("gone.flac", H2), was=_row("gone.flac", H2)),
        apply.Step("trash", "went.flac", ("went.flac", "")),
        apply.Step("outside", SONG, song),
    ]  # fmt: skip
    files = journal.received_files(steps)
    assert [(f.path, f.fields()) for f in files] == [
        (SONG, ["title", "year"]), ("b.flac", ["path"]), ("new.flac", ["added"]),
        ("other.flac", ["added"]), ("gone.flac", ["trashed"]), ("went.flac", ["trashed"]),
    ]  # fmt: skip
    assert files[0].old == {"title": None, "year": 2018} and files[0].new["year"] == 2019
    assert (files[1].moved_from, files[3].hash, files[5].hash) == ("a.flac", H2, None)
    when = datetime(2026, 12, 12, 20, tzinfo=UTC)
    e = journal.received_entry(steps, [computer_id(2)], {computer_id(2): "Laptop"}, ME, when)
    assert e is not None and (e.action, e.from_, e.computer) == ("received", (computer_id(2),), ME)
    assert e.description.startswith("From Laptop: tags of 2 songs, 2 songs added")
    assert journal.received_entry(steps[1:2], [computer_id(2)], {}, ME, when) is None


def test_what_a_scan_found_is_said_found_on_this_computer_undoable_where_its_old_value_is_known():
    changes = [
        record.Change("tags", "", ({"path": SONG, "hash": H1, "fields": {"year": 2019}},
                                   {"path": "unknown.flac", "hash": H2, "fields": {"year": 1}},
                                   {"path": OTHER, "hash": H2, "fields": {"cover": "x"}})),
        record.Change("move", "", ({"from": "a.flac", "to": "b.flac", "hash": H2},)),
        record.Change("file", "", ({"path": "n.flac", "sha256": H1, "size": 1, "hash": H2},
                                   {"path": "n.pdf", "sha256": H1, "size": 1})),
        record.Change("missing", "", ({"path": "m.flac", "hash": H1, "size": 1},)),
        record.Change("replace", "", ({"path": "r.flac", "hash": H1, "new": {}},)),
        record.Change("outside", "", ({"path": SONG, "hash": H1},)),
        record.Change("playlist", "", ({"path": "p.m3u8", "lines": []},)),
        record.Change("rule", "", ({"path": "s.m3u8", "rule": "{}"},)),
    ]  # fmt: skip
    rows = {SONG: _row(SONG, H1, year=2018), OTHER: _row(OTHER, H2, cover="y")}
    assert journal.found_text("Desktop", changes) == (
        "Found on Desktop: tags of 3 songs, 1 song changed outside MusiKata, 2 files added,"
        " 1 file replaced, 1 file moved, 1 file missing, 1 playlist changed, 1 smart playlist"
        " changed"
    )
    assert journal.found_text("Desktop", []) == "Found on Desktop: nothing changed"
    files = journal.found_files(rows, changes)
    assert [(f.path, f.fields()) for f in files] == [
        (SONG, ["year"]), ("b.flac", ["path"]), ("n.flac", ["added"]), ("n.pdf", ["added"]),
        ("m.flac", ["deleted"]),
    ]  # fmt: skip
    assert files[0].old == {"year": 2018} and files[3].hash == H1
    when = datetime(2026, 12, 12, 20, tzinfo=UTC)
    e = journal.found_entry(rows, changes, "Desktop", ME, when)
    assert e is not None and e.action == "found" and e.description.startswith("Found on Desktop")
    assert journal.found_entry(rows, changes[4:], "Desktop", ME, when) is None


def test_sync_s_history_entries_are_written_unless_the_history_is_off_and_read_back(tmp_path):
    root = str(tmp_path)
    when = datetime(2026, 12, 12, 20, tzinfo=UTC)
    added = history.FileChange("new.flac", H1, {}, added=True)
    e = history.Entry("", when, ME, "received", "From Laptop: 1 song added", (added,),
                      from_=(computer_id(2),))  # fmt: skip
    assert journal.keep_history(root, e, on=False) is None
    assert journal.keep_history(root, None, on=True) is None
    kept = journal.keep_history(root, e, on=True)
    assert kept is not None
    back = history.read(history.folder_of(root), kept.name)
    assert isinstance(back, history.Entry)
    assert back.from_ == (computer_id(2),) and back.files[0].added and back.problems == ()


# ---------- the simulation's copies, saving through the journal


def test_the_simulation_s_copies_save_through_the_journal_so_no_scan_logs_a_save_again():
    """syncsim: a copy's change is written to its disk first, as a save writes it, then logged
    through the journal, its record brought up with it; a change MusiKata couldn't save (a move
    onto a name a file holds) is logged as it came. Every copy ends the same."""
    from syncsim import PATHS, rows_of
    from test_sync_merge import a_sim, held

    sim = a_sim(3, 7)
    for change in (
        lambda: sim.edit(0, PATHS[0], year=9, title="Low Water"),
        lambda: sim.rate(1, PATHS[1], 4),
        lambda: sim.add(2, "New/Neap Tide.flac", "neap", year=3),
        lambda: sim.move(0, PATHS[1], "Elsewhere/Kindling.flac"),
        lambda: sim.outside(1, PATHS[0], "gain"),
        lambda: sim.replace(2, "New/Neap Tide.flac", "neap again"),
        lambda: sim.value(0, logs.EXCLUDE, "Live"),
        lambda: sim.trash(1, "Elsewhere/Kindling.flac"),
    ):
        change()
        sim.heal()
    assert sim.saves == 8
    for c in sim.copies:
        assert c.record is not None
        diff = record.difference(c.record.rows, dict(rows_of(c.disk.files)),
                                 whole=lambda p: None)  # fmt: skip
        assert diff.changes == () and diff.waiting == (), c.n
    sim.move(2, PATHS[0], "New/Neap Tide.flac")  # a name a file holds: no save makes it
    assert sim.saves == 8
    sim.heal()
    disks = [held(c.disk.files) for c in sim.copies]
    assert all(d == disks[0] for d in disks)
    assert all(c.lost == [] and c.impossible == [] for c in sim.copies)


def test_a_save_in_parts_lands_on_another_copy_only_once_it_holds_every_part():
    """A8.10: a save of two kinds is two entries, marked as its parts; a copy holding the first
    alone applies neither, and both once the second comes."""
    from syncsim import PATHS
    from test_sync_merge import a_sim

    sim = a_sim(2, 3)
    sim.cut(1)
    c0, c1 = sim.copies
    j = Journal(now_ms=c0.clock.ms, name=lambda: c0.name)
    j.attach(c0.log, c0.keeper, c0.computer, record=c0.record, look=c0.disk.look)
    hash_ = c0.disk.files[PATHS[0]].hash
    got = j.log([Wrote("tags", {"path": PATHS[0], "hash": hash_, "fields": {"year": 7}}),
                 Wrote("rating", {"path": PATHS[0], "hash": hash_, "stars": 5})])  # fmt: skip
    first, second = got.entries
    for e in (first, second):
        c1.keeper.keep(e)
        c1.log.add(e, c1.clock.ms())
        sim._apply(1)
        if e is first:
            assert c1.log.applied.get(c0.log.own, 0) == 0
            assert c1.disk.files[PATHS[0]].fields.get("year") == 1
    assert c1.log.applied[c0.log.own] == 2
    assert dict(c1.disk.files[PATHS[0]].fields) == {"year": 7, "rating": 5}


def test_a_copy_with_sync_off_logs_its_saves_as_ever_and_sends_them_once_back():
    """R20.13: the log is kept while sync is off (no connection: cut off here) or paused; only
    the exchange waits."""
    from syncsim import PATHS
    from test_sync_merge import a_sim

    sim = a_sim(2, 5)
    sim.cut(0)
    sim.edit(0, PATHS[0], year=4)
    sim.run()
    assert sim.saves == 1 and sim.copies[0].log.highest(sim.copies[0].log.own) == 1
    assert sim.copies[1].disk.files[PATHS[0]].fields["year"] == 1
    sim.join(0)
    sim.heal()
    assert sim.copies[1].disk.files[PATHS[0]].fields["year"] == 4


def test_a_folder_moved_on_one_copy_takes_its_dismissals_along_on_every_copy():
    """Decision 6 of Dec 12 (R20.24): copy 0 dismisses a problem about Lumen Drift/, then moves the
    folder's songs to another folder (Organize): its save carries the dismissal along, logged with
    it, and every other copy, applying the save, holds the dismissal under the new folder and none
    under the old."""
    from syncsim import PATHS
    from test_sync_merge import a_sim

    from musikata_core.sync import merge

    sim = a_sim(3, 11)
    old, new = "cover-small:Lumen Drift", "cover-small:Lumen Drift (2019)"
    sim.value(0, logs.DISMISS, old)
    sim.heal()
    assert all(c.folder.values.get((merge.DISMISSED, old)) is True for c in sim.copies)
    sim.organize(0, {p: p.replace("Lumen Drift/", "Lumen Drift (2019)/") for p in PATHS[:2]})
    sim.heal()
    for c in sim.copies:
        assert sorted(c.disk.files) == sorted(f"Lumen Drift (2019)/{p[12:]}" for p in PATHS[:2])
        assert c.folder.values.get((merge.DISMISSED, new)) is True, c.n
        assert c.folder.values.get((merge.DISMISSED, old)) is False, c.n
