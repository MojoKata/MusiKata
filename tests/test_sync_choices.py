"""A choice on one of sync's listings as a save (src/musikata_core/sync/choices.py; R20.23, A8.11):
the files it writes for each kind of listing, its one entry in Change history whatever files it
wrote, the parts it is logged as, what they land as, and its Undo, which lists the problem again.

Why: a choice is the one place a person says which of two changes stands. One that wrote the file
and not the log comes undone at the next sync; one logged and not written leaves this computer the
only one without it; and one whose Undo doesn't list the problem again loses the other value."""

import os
import shutil

import pytest
from test_sync_saves import MP3, OWN, SONG, lib, made  # noqa: F401 (fixtures)

from musikata_core import art, history, scanner, tags
from musikata_core.sync import choices, journal, listings, merge, record
from musikata_core.sync import log as logs

A, B = "a1a1a1a1-0000-4000-8000-000000000001", "b2b2b2b2-0000-4000-8000-000000000002"
PA, PB = "aaaaaaaa-0000-4000-8000-00000000000a", "bbbbbbbb-0000-4000-8000-00000000000b"
THEN = 1_765_000_000_000


def apart(lib, kind, *changes):  # noqa: F811
    """Entries of two other copies, each change made without seeing the other's, held here."""
    out = []
    for (log_, computer), change in zip(((A, PA), (B, PB)), changes, strict=True):
        what, body = change if isinstance(change, tuple) else (kind, change)
        other = logs.Log(log_)
        e = other.make(computer, THEN + (1000 if log_ == B else 0), what, "", [body],
                       **({"name": "Laptop"} if what in logs.PLACING else {}))  # fmt: skip
        lib.keeper.keep(e)
        lib.log.add(e, THEN)
        lib.log.mark_applied(e.log, e.n)
        out.append(e)
    return out


def held(lib):  # noqa: F811
    return [logs.read(lib.keeper.read(k, n)) for k, c in sorted(lib.log.chains.items())
            for n in range(c.base + 1, c.highest + 1)]  # fmt: skip


def landed(lib, base):  # noqa: F811
    return merge.land(base, held(lib))


def listed(lib, base):  # noqa: F811
    return listings.worked_out(landed(lib, base).conflicts)


def base_of(lib):  # noqa: F811
    rows = {p: r if r.sha256 else _whole(lib, r) for p, r in lib.scanned().items()}
    return record.Snapshot("", "", {}, rows, {}).base


def _whole(lib, row):  # noqa: F811
    import dataclasses

    return dataclasses.replace(row, sha256=scanner.whole_hash(lib.full(row.path)))


class Bin:
    """A trash that says where it put each file."""

    def __init__(self, folder):
        self.folder, self.went = folder, []
        os.makedirs(folder)

    def __call__(self, full):
        to = os.path.join(self.folder, f"{len(self.went)}-{os.path.basename(full)}")
        shutil.move(full, to)
        self.went.append(os.path.basename(full))
        return to


def save(job):
    return tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


def here(lib):  # noqa: F811
    """Where a song is now, as the app finds it: at its path, else by its audio."""

    def where(path, hash_):
        if os.path.exists(lib.full(path)):
            return path
        return next((p for p, r in lib.scanned().items() if hash_ and r.hash == hash_), None)

    return where


def choose(lib, listing, value, trash, described="Kept 2018 for Neap Tide", **more):  # noqa: F811
    return choices.choose(
        listing, value, lib.root, here(lib), art.writer(save, trash), record=lib.recording(),
        described=described, trash=trash, **more,
    ).run()  # fmt: skip


def undo(lib, name, trash):  # noqa: F811
    entry = history.read(history.folder_of(lib.root), name)
    plan = history.plan(entry, lib.root, history.finder(lib.index.read()))
    rec = lib.recording(name)
    took = choices.undoing(entry, lib.journal, rec)
    return took, history.undo(plan, lib.root, False, save, rec, trash=trash)


def kinds(lib, since):  # noqa: F811
    return [e.kind for e in lib.entries(since)]


def nothing_to_scan(lib):  # noqa: F811
    """The record brought up with the save: a scan finds nothing to log."""
    return record.difference(lib.journal.record.rows, lib.scanned()).changes == ()


# ---------- each kind of listing, chosen and undone


def test_a_field_chosen_is_written_kept_and_logged_and_its_undo_lists_it_again(lib, tmp_path):  # noqa: F811
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    apart(lib, logs.TAGS, {"path": SONG, "hash": hash_, "fields": {"year": 2018}},
          {"path": SONG, "hash": hash_, "fields": {"year": 2019}})  # fmt: skip
    save(choices.jobs(listed(lib, base)[0], 2019, lib.root, here(lib))[0])  # as sync landed it
    lib.journal.taken(record.start("lib", OWN, "me", lib.scanned().values()))
    (listing,) = listed(lib, base)
    at = lib.log.highest(OWN)
    out = choose(lib, listing, 2018, bin_)
    assert tags.read(lib.full(SONG))[0].year == 2018 and len(out.saved) == 1
    assert kinds(lib, at) == ["tags", "settle"] and nothing_to_scan(lib)
    assert [journal.part_of(e) for e in lib.entries(at)] == [(1, 2), (2, 2)]
    assert listed(lib, base) == [] and landed(lib, base).library.files[SONG].fields["year"] == 2018
    entry = history.read(history.folder_of(lib.root), out.entry)
    assert (entry.action, entry.description) == ("settle", "Kept 2018 for Neap Tide")
    assert choices.read(entry.settle) == choices.Kept(listing, 2018)

    at = lib.log.highest(OWN)
    took, undone = undo(lib, out.entry, bin_)
    assert took and kinds(lib, at) == ["tags", "unsettle"] and nothing_to_scan(lib)
    assert tags.read(lib.full(SONG))[0].year == 2019
    (again,) = listed(lib, base)
    assert {r.value for r in again.rows} == {2018, 2019} and again.id == listing.id
    assert landed(lib, base).library.files[SONG].fields["year"] == 2019

    at = lib.log.highest(OWN)  # and the Undo undone: chosen again
    took, _ = undo(lib, undone.entry, bin_)
    assert took and kinds(lib, at) == ["tags", "settle"]
    assert listed(lib, base) == [] and tags.read(lib.full(SONG))[0].year == 2018


def test_the_value_every_copy_holds_chosen_writes_no_file_and_is_still_undone(lib, tmp_path):  # noqa: F811
    """Decision 7 of Dec 11: its entry has no files, and Undo all the same."""
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    now = tags.read(lib.full(SONG))[0].year
    apart(lib, logs.TAGS, {"path": SONG, "hash": hash_, "fields": {"year": 2001}},
          {"path": SONG, "hash": hash_, "fields": {"year": now}})  # fmt: skip
    (listing,) = listed(lib, base)
    before = lib.look(SONG).sha256, os.stat(lib.full(SONG)).st_size
    out = choose(lib, listing, now, bin_)
    entry = history.read(history.folder_of(lib.root), out.entry)
    assert entry.files == () and kinds(lib, 0) == ["settle"] and listed(lib, base) == []
    assert (lib.look(SONG).sha256, os.stat(lib.full(SONG)).st_size) == before
    lib.index.write(lambda c: history.sync(c, [entry.name], [entry])).result()
    (row,) = history.rows(lib.index.read(), 10, 3)
    assert (row.file_count, row.description) == (0, "Kept 2018 for Neap Tide")
    took, undone = undo(lib, out.entry, bin_)
    assert took and undone.entry and kinds(lib, 1) == ["unsettle"]
    assert [x.id for x in listed(lib, base)] == [listing.id]


def test_a_place_chosen_moves_the_song_and_its_undo_moves_it_back(lib, tmp_path):  # noqa: F811
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    apart(lib, logs.MOVE, {"from": SONG, "to": "X/a.flac", "hash": hash_},
          {"from": SONG, "to": "Y/b.flac", "hash": hash_})  # fmt: skip
    os.makedirs(lib.full("Y"))
    os.rename(lib.full(SONG), lib.full("Y/b.flac"))  # the latest, as sync landed it
    lib.journal.taken(record.start("lib", OWN, "me", lib.scanned().values()))
    (listing,) = listed(lib, base)
    out = choose(lib, listing, "X/a.flac", bin_)
    assert os.path.exists(lib.full("X/a.flac")) and kinds(lib, 0) == ["move", "settle"]
    assert listed(lib, base) == [] and "X/a.flac" in landed(lib, base).library.files
    took, _ = undo(lib, out.entry, bin_)
    assert took and os.path.exists(lib.full("Y/b.flac")) and nothing_to_scan(lib)
    assert len(listed(lib, base)) == 1 and "Y/b.flac" in landed(lib, base).library.files


def test_the_trash_chosen_is_the_choices_own_and_its_undo_brings_the_song_back(lib, tmp_path):  # noqa: F811
    """Its `trash` isn't logged apart from the settle, or the Undo would leave it standing: undone,
    the library holds the song again, which sync restores from a trash."""
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    apart(lib, "", (logs.TRASH, {"path": SONG, "hash": hash_}),
          (logs.TAGS, {"path": SONG, "hash": hash_, "fields": {"year": 2019}}))  # fmt: skip
    (listing,) = listed(lib, base)
    out = choose(lib, listing, merge.TRASH, bin_)
    assert bin_.went == [os.path.basename(SONG)] and kinds(lib, 0) == ["settle"]
    assert nothing_to_scan(lib) and SONG not in lib.journal.record.rows
    assert listed(lib, base) == [] and SONG not in landed(lib, base).library.files
    took, undone = undo(lib, out.entry, bin_)
    assert took and kinds(lib, 1) == ["unsettle"] and undone.entry
    assert SONG in landed(lib, base).library.files and len(listed(lib, base)) == 1


def test_the_change_kept_over_a_trash_writes_nothing(lib, tmp_path):  # noqa: F811
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    apart(lib, "", (logs.TRASH, {"path": SONG, "hash": hash_}),
          (logs.TAGS, {"path": SONG, "hash": hash_, "fields": {"year": 2019}}))  # fmt: skip
    (listing,) = listed(lib, base)
    (kept,) = [r.value for r in listing.rows if r.value != merge.TRASH]
    choose(lib, listing, kept, bin_)
    assert bin_.went == [] and kinds(lib, 0) == ["settle"] and listed(lib, base) == []
    assert SONG in landed(lib, base).library.files


def two_files(lib):  # noqa: F811
    """Two different files added apart at one path, landed: the later renamed."""
    paths = []
    for n, name in enumerate(("N/x.mp3", "N/x (Laptop).mp3")):
        os.makedirs(lib.full("N"), exist_ok=True)
        shutil.copyfile(lib.full(MP3), lib.full(name))
        with open(lib.full(name), "r+b") as f:
            f.seek(-40, os.SEEK_END)
            f.write(bytes([n + 1]) * 8)  # other audio
        paths.append(lib.full(name))
    rows = [(lib.look(p[len(lib.root) + 1 :].replace(os.sep, "/")), scanner.whole_hash(p))
            for p in paths]  # fmt: skip
    return [{"path": "N/x.mp3", "hash": r.hash, "sha256": sha, "size": r.size} for r, sha in rows]


def test_of_two_files_at_one_path_the_one_left_goes_to_the_trash(lib, tmp_path):  # noqa: F811
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    apart(lib, logs.FILE, *two_files(lib))
    lib.journal.taken(record.start("lib", OWN, "me", lib.scanned().values()))
    (listing,) = listed(lib, base)
    keep = next(r.value for r in listing.rows if r.value["path"] != "N/x.mp3")
    out = choose(lib, listing, [keep], bin_)
    assert bin_.went == ["x.mp3"] and kinds(lib, 0) == ["settle"] and nothing_to_scan(lib)
    files = [p for p in landed(lib, base).library.files if p.startswith("N/")]
    assert listed(lib, base) == [] and len(files) == 1
    took, _ = undo(lib, out.entry, bin_)
    assert took and len([p for p in landed(lib, base).library.files if p.startswith("N/")]) == 2
    assert len(listed(lib, base)) == 1


@pytest.mark.parametrize(
    ("kind", "one", "two", "scope"),
    [(logs.SETTINGS, {"setting": "tags.history_days", "value": 30},
      {"setting": "tags.history_days", "value": 60}, merge.SETTING),
     (logs.PLAYLIST, {"path": "R.m3u8", "lines": []},
      {"path": "R.m3u8", "lines": [[SONG, "h"]]}, merge.LIST)],
)  # fmt: skip
def test_a_value_beside_the_files_is_syncs_to_write(lib, tmp_path, kind, one, two, scope):  # noqa: F811
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    apart(lib, kind, one, two)
    (listing,) = listed(lib, base)
    lost = next(r.value for r in listing.rows if not r.landed)
    out = choose(lib, listing, lost, bin_)
    assert kinds(lib, 0) == ["settle"] and out.entry and listed(lib, base) == []
    ((key, value),) = [x for x in landed(lib, base).library.values.items() if x[0][0] == scope]
    assert merge.canonical(value) == merge.canonical(lost)


# ---------- what it can't write, and what it keeps


def listing_of(field, *values, songs=((SONG, None),)):
    rows = tuple(listings.Row(v, (PA,), ((A, n + 1),), THEN, tuple(songs), n == 0)
                 for n, v in enumerate(values))  # fmt: skip
    return listings.Listing("f" * 64, field, rows, tuple(songs))


def test_the_files_each_choice_writes(tmp_path):
    root, where = str(tmp_path), lambda p, h: None if p == "gone.flac" else p
    of = lambda f, v, **kw: choices.jobs(listing_of(f, v, "other"), v, root, where, **kw)  # noqa: E731
    changes = lambda js: [dict(j.changes) for j in js]  # noqa: E731
    assert changes(of("genre", ["Ambient"])) == [{"genres": ["Ambient"]}]
    assert changes(of("rating", None)) == [{"rating": 0}]
    assert changes(of("cover", None)) == [{"cover": None}]
    (cover,) = of("cover", "e" * 64, picture=lambda sha: b"\xff\xd8\xff" + sha.encode())
    assert cover.changes["cover"].data.endswith(b"e" * 64)
    assert of("cover", "e" * 64) == []  # a picture this copy hasn't: sync's to fetch
    for field, value in (("outside", ["s", "n"]), ("others", []), ("later", 1), ("track", "x/y"),
                         ("deletes", "trash"), ("place", "../up.flac"), ("place", 3),
                         ("trash", "tags")):  # fmt: skip
        assert of(field, value) == [], field
    two = listing_of("title", "One", "Two", songs=((SONG, None), ("gone.flac", "h")))
    assert len(choices.jobs(two, "One", root, where)) == 1  # one isn't here
    assert choices.jobs(two, "One", root, where, songs=[("gone.flac", "h")]) == []
    assert choices.jobs(listing_of("place", SONG, "o"), SONG, root, where) == []  # there already


def test_a_choice_for_some_of_its_songs_keeps_which():
    x = listing_of("title", "One", "Two", songs=((SONG, "h"), ("b.flac", None)))
    doc = choices.kept(x, "One", [(SONG, "h")], undo=True)
    assert choices.read(doc) == choices.Kept(x, "One", ((SONG, "h"),), True)


@pytest.mark.parametrize(
    "doc",
    [None, {}, {"value": 1}, {"listing": {}, "value": 1}, {"listing": 3, "value": 1},
     {"listing": listings.to_json(listing_of("title", "a", "b"))},
     {"listing": listings.to_json(listing_of("title", "a", "b")), "value": 1, "songs": [["p"]]},
     {"listing": listings.to_json(listing_of("title", "a", "b")), "value": 1, "songs": "p"}],
)  # fmt: skip
def test_a_choice_kept_not_of_its_shape_is_none(doc):
    assert choices.read(doc) is None


def test_a_file_that_cant_be_written_now_leaves_the_choice_made(lib, tmp_path):  # noqa: F811
    """Open in another program: the choice is logged, and sync writes the file when it lands."""
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    apart(lib, logs.TAGS, {"path": SONG, "hash": hash_, "fields": {"year": 2018}},
          {"path": SONG, "hash": hash_, "fields": {"year": 2019}})  # fmt: skip
    (listing,) = listed(lib, base)

    def locked(job):
        raise tags.WriteError(job.path, "it is in use")

    out = choices.choose(listing, 2018, lib.root, here(lib), locked, record=lib.recording(),
                         described="", trash=bin_).run()  # fmt: skip
    assert len(out.failed) == 1 and out.entry and kinds(lib, 0) == ["settle"]
    assert landed(lib, base).library.files[SONG].fields["year"] == 2018


def test_an_undo_says_when_a_choice_cant_be_taken_back(lib):  # noqa: F811
    """A trash whose settle is no longer in the log stays one; a field's rows say it all; an entry
    that was no choice, or a choice with nothing to name, is an ordinary Undo."""
    entry = lambda x, value: history.Entry(  # noqa: E731
        "n", lib.clock.now(), "me", "settle", "", (), settle=choices.kept(x, value)
    )
    trash, year = listing_of("trash", "trash", "tags"), listing_of("year", 1, 2)
    nobodys = listings.Listing("e" * 64, "year", tuple(
        listings.Row(v, (), (), None, (), False) for v in (1, 2)))  # fmt: skip
    plain = history.Entry("n", lib.clock.now(), "me", "edit-tags", "", ())
    for e, log_, took in ((entry(trash, "trash"), lib.journal, False), (plain, lib.journal, False),
                          (entry(year, 1), lib.journal, True), (entry(year, 1), None, True),
                          (entry(nobodys, 1), None, False)):  # fmt: skip
        rec = lib.recording()
        assert choices.undoing(e, log_, rec) is took and rec.settles is took


def test_the_latest_choice_of_a_listing_is_the_one_its_undo_names(lib):  # noqa: F811
    x, y = listing_of("year", 1, 2), listing_of("title", "a", "b")
    y = listings.Listing("a" * 64, "title", y.rows, y.songs)
    for listing, value in ((x, 1), (y, "a"), (x, 2)):
        lib.journal.log(choices.settled(listing, value))
    assert lib.journal.settle_of(x.id) == (OWN, 3) and lib.journal.settle_of(y.id) == (OWN, 2)
    assert lib.journal.settle_of("0" * 64) is None
    lib.journal.detach()
    assert lib.journal.settle_of(x.id) is None


def test_with_the_history_off_a_choice_is_logged_all_the_same(lib, tmp_path):  # noqa: F811
    x = listing_of("setting", 1, 2, songs=())
    x = listings.Listing(x.id, "setting", x.rows, (), "a.b")
    rec = history.Recording(lib.root, lambda: "me", lib.clock, keeps=False, journal=lib.journal)
    out = choices.choose(x, 1, lib.root, here(lib), save, record=rec, described="",
                         trash=Bin(tmp_path / "Bin")).run()  # fmt: skip
    assert out.entry is None and kinds(lib, 0) == ["settle"]


def test_an_entrys_choice_not_of_its_shape_is_left_out_and_its_files_kept():
    name = "20261219T204512123Z-me.json"
    doc = '{"format": 1, "files": %s, "settle": %s}'
    files = '[{"path": "a.flac", "fields": {"title": "x"}}]'
    found = history.parse(name, doc % (files, "3"))
    assert found.settle is None and len(found.files) == 1 and "settle isn't" in found.problems[-1]
    assert isinstance(history.parse(name, doc % ("[]", "3")), history.Broken)
    assert history.parse(name, doc % ("[]", "{}")).files == ()  # a choice that wrote none


# ---------- the listings that aren't conflicts (R20.14 to R20.17)


def test_a_missing_song_sent_back_writes_nothing_and_trashed_takes_this_copys(lib, tmp_path):  # noqa: F811
    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    other = logs.Log(A)
    e = other.make(PA, THEN, logs.MISSING, "", [{"path": SONG, "hash": hash_, "size": 1}])
    lib.keeper.keep(e)
    lib.log.add(e, THEN)
    lib.log.mark_applied(e.log, e.n)
    gone = lambda: listings.missing(held(lib), (), landed(lib, base).names)  # noqa: E731
    (listing,) = gone()
    back = choose(lib, listing, listings.SEND, bin_)
    assert bin_.went == [] and kinds(lib, 0) == ["settle"] and gone() == []
    assert undo(lib, back.entry, bin_)[0] and gone() == [listing]
    out = choose(lib, listing, listings.TRASH, bin_)
    assert bin_.went == [os.path.basename(SONG)] and gone() == [] and nothing_to_scan(lib)
    assert SONG not in landed(lib, base).library.files
    assert undo(lib, out.entry, bin_)[0] and SONG in landed(lib, base).library.files


def test_deletes_kept_log_the_songs_here_again_and_cant_be_undone(lib, tmp_path):  # noqa: F811
    from musikata_core.sync import apply

    base, bin_ = base_of(lib), Bin(tmp_path / "Bin")
    hash_ = lib.look(SONG).hash
    hold = apply.Hold(PA, ((SONG, hash_), ("gone.flac", "h")), (), ((A, 1),), THEN).listing
    at = lib.log.highest(OWN)
    rows = lambda: [_whole(lib, lib.look(SONG))]  # noqa: E731
    out = choose(lib, hold, apply.KEEP, bin_, kept_here=rows)
    assert kinds(lib, at) == ["file", "settle"] and SONG in landed(lib, base).library.files
    (kept,) = apply.settled(held(lib)).entries.values()
    assert kept[1] == apply.KEEP
    assert undo(lib, out.entry, bin_)[0] is False
    at = lib.log.highest(OWN)
    choose(lib, hold, apply.TRASH_IT, bin_, kept_here=rows)
    assert kinds(lib, at) == ["settle"] and bin_.went == []  # sync's batch lets them go


def test_a_song_only_here_is_sent_as_a_new_file_or_goes_to_this_trash(lib, tmp_path):  # noqa: F811
    bin_, song = Bin(tmp_path / "Bin"), (SONG, lib.look(SONG).hash)
    row = lambda: _whole(lib, lib.look(SONG))  # noqa: E731
    make = lambda value, r=row: choices.only_here(  # noqa: E731
        song, value, lib.root, r, record=lib.recording(), described="Sent Neap Tide", trash=bin_
    )
    out = make(listings.SEND).run()
    (e,) = lib.entries(0)
    assert e.kind == logs.FILE and e.obj["changes"][0]["sha256"] == scanner.whole_hash(
        lib.full(SONG)
    )
    entry = history.read(history.folder_of(lib.root), out.entry)
    plan = history.plan(entry, lib.root, history.finder(lib.index.read()))
    assert [f.change.path for f in plan.added] == [SONG]  # its Undo asks, then trashes it
    assert make(listings.SEND, lambda: None).run().entry and kinds(lib, 1) == []  # can't be read
    make(listings.TRASH).run()
    assert bin_.went == [os.path.basename(SONG)] and nothing_to_scan(lib)


def test_rename_everywhere_moves_what_is_here_and_logs_the_moves_of_what_isnt(lib):  # noqa: F811
    hash_ = lib.look(SONG).hash
    renamed = {SONG: "LD/01 renamed.flac", "Aux/a?.flac": "Aux_/a_.flac", "no/hash.flac": "x.flac"}
    idents = {SONG: hash_, "Aux/a?.flac": "c" * 64}
    out = choices.rename(renamed, idents, lib.root, record=lib.recording(),
                         described="Renamed 2 songs").run()  # fmt: skip
    (e,) = lib.entries(0)
    assert e.kind == logs.MOVE and nothing_to_scan(lib)
    assert {c["from"]: c["to"] for c in e.obj["changes"]} == {
        p: to for p, to in renamed.items() if p in idents
    }
    entry = history.read(history.folder_of(lib.root), out.entry)
    assert [(f.moved_from, f.path) for f in entry.files] == [(SONG, "LD/01 renamed.flac")]
    nobody = {"Aux/b?.flac": "Aux_/b_.flac"}
    choices.rename(nobody, {"Aux/b?.flac": "d" * 64}, lib.root, record=lib.recording(),
                   described="").run()  # fmt: skip
    assert kinds(lib, 1) == ["move"]
