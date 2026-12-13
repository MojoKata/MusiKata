"""The scan (src/musikata_core/scanner.py; A2.2, A2.3, R2.3): what the walk skips, the audio hash
that retagging doesn't change, and a scan that reads only what changed, finds moves by hash, and
keeps a row for a file it couldn't read.

Why: the scan is how the index stays a copy of the files (A1.4). A scan that read every file each
time would take minutes at 50,000 songs; one that lost a move would lose the song's plays; one
that hashed the tags would call every retagged song new."""

import dataclasses
import logging
import os
import shutil
import stat
import sys
import types
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import mutagen
import pytest
from fakes import FakeClock, wav

from musikata_core import albums, art, db, scanner, tags, workers
from musikata_core.tags import safe

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402


def _touch(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_the_walk_skips_hidden_ignored_and_settings_folders_and_the_roots_own(tmp_path):
    """R2.3.1, R20.15: every file the scan doesn't skip, songs and every other kind, each saying
    whether it is a song."""
    r = str(tmp_path)
    for p in ("a/1.mp3", "a/.hidden.mp3", ".hidden/2.mp3", "b/3.flac", "b/notes.txt",
              "skip/4.mp3", "ignored/5.mp3", "ignored/.musikataignore", ".musikata/6.mp3",
              "c/d/7.OPUS"):  # fmt: skip
        _touch(os.path.join(r, p))
    found = [(s.path, s.song) for s in scanner.walk(r, skip=["skip"])]
    assert found == [("a/1.mp3", True), ("b/3.flac", True), ("b/notes.txt", False),
                     ("c/d/7.OPUS", True)]  # fmt: skip


def _going_after_listing(monkeypatch, *paths):
    """The files at `paths` removed just after their folder is listed, as a file can go at any
    time: the walk then holds their entries, and finds them gone when it looks at them."""
    listed = os.scandir

    def scandir(folder):
        entries = list(listed(folder))
        for path in paths:
            if os.path.exists(path) and os.path.dirname(path) == os.fspath(folder):
                os.remove(path)
        return iter(entries)

    monkeypatch.setattr(os, "scandir", scandir)


def test_a_file_gone_between_the_listing_and_its_look_is_passed_by_not_a_failed_walk(
    tmp_path, monkeypatch
):
    """A file removed while the walk goes (a download's part file, an editor's temporary) is
    passed by like any file gone, and the walk goes on: in the root, never the scan failed, and in
    a folder, never the rest of that folder lost (A2.2)."""
    r = str(tmp_path)
    for p in ("a.mp3", "gone.txt", "z.mp3", "f/1.mp3", "f/gone.txt", "f/9.mp3"):
        _touch(os.path.join(r, p))
    _going_after_listing(monkeypatch, os.path.join(r, "gone.txt"), os.path.join(r, "f", "gone.txt"))
    assert [s.path for s in scanner.walk(r)] == ["a.mp3", "f/1.mp3", "f/9.mp3", "z.mp3"]


def test_settings_list_of_ignored_folders_passes_by_a_file_gone_after_the_listing(
    tmp_path, monkeypatch
):
    root = tmp_path / "Music"
    (root / "A").mkdir(parents=True)
    (root / "A" / scanner.IGNORE).write_text("")
    _touch(str(root / "gone.txt"))
    _going_after_listing(monkeypatch, str(root / "gone.txt"))
    assert scanner.ignored_folders(str(root)) == ["A"]


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform.startswith("win"), reason="links")
def test_links_are_followed_and_one_leading_back_is_skipped_and_logged(tmp_path, caplog):
    music, other = tmp_path / "Music", tmp_path / "Elsewhere"
    _touch(str(music / "a" / "1.mp3"))
    _touch(str(other / "2.mp3"))
    os.symlink(other, music / "linked")
    os.symlink(music / "a", music / "a" / "back")
    caplog.set_level(logging.INFO)
    assert [s.path for s in scanner.walk(str(music))] == ["a/1.mp3", "linked/2.mp3"]
    assert "leads back" in caplog.text


def test_the_walk_notes_each_folders_images_for_its_albums_covers(tmp_path):
    r = str(tmp_path)
    for p in ("a/1.mp3", "a/cover.jpg", "a/Back.PNG", "a/.hidden.jpg", "a/notes.txt", "b/2.flac",
              "c/folder.webp", "top.jpg"):  # fmt: skip
        _touch(os.path.join(r, p))
    images = {}
    found = [s.path for s in scanner.walk(r, images=images) if s.song]
    assert found == ["a/1.mp3", "b/2.flac"]
    assert {k: sorted(i.name for i in v) for k, v in images.items()} == {
        "a": ["Back.PNG", "cover.jpg"], "b": [], "c": ["folder.webp"], "": ["top.jpg"]
    }  # fmt: skip
    assert images["a"][0].size == 1


def test_the_plan_reads_only_what_changed_or_is_new_and_lists_what_went():
    seen = [scanner.Seen("a.mp3", 1, 1), scanner.Seen("b.mp3", 2, 2), scanner.Seen("c.mp3", 3, 3)]
    indexed = {"a.mp3": (1, 1), "b.mp3": (2, 9), "gone.mp3": (4, 4)}
    plan = scanner.plan(seen, indexed)
    assert [s.path for s in plan.read] == ["b.mp3", "c.mp3"] and plan.gone == ["gone.mp3"]


def test_the_plan_reads_again_a_file_that_failed_though_its_size_and_time_are_the_same():
    """R2.3: what made a read fail is often outside the file (a permission fixed with chmod, a
    drive that answered late), and fixing it changes neither the size nor the time."""
    seen = [scanner.Seen("a.mp3", 1, 1), scanner.Seen("b.mp3", 2, 2)]
    indexed = {"a.mp3": (1, 1), "b.mp3": (2, 2)}
    plan = scanner.plan(seen, indexed, failed={"b.mp3", "gone.mp3"})
    assert [s.path for s in plan.read] == ["b.mp3"] and plan.gone == []


@pytest.fixture(scope="module")
def audio(tmp_path_factory):
    d = tmp_path_factory.mktemp("audio")
    out = {}
    for kind, (ext, *_rest) in demo.KINDS.items():
        out[kind] = str(d / f"{kind}.{ext}")
        demo.encode(out[kind], kind, 2.0, 330)
    return out


SONG = {"title": "Signal Fires", "artist": "Lumen Drift", "album": "Glass Harbor", "track": 4,
        "tracktotal": 10, "year": 2019, "genre": ["Electronic"], "rating": 3}  # fmt: skip


@pytest.mark.slow
@pytest.mark.parametrize("kind", list(demo.KINDS))
def test_the_audio_hash_stays_when_the_tags_change_and_copies_match(audio, tmp_path, kind):
    a, b = str(tmp_path / ("a" + audio[kind][-5:])), str(tmp_path / ("b" + audio[kind][-5:]))
    shutil.copyfile(audio[kind], a)
    shutil.copyfile(audio[kind], b)
    before = scanner.audio_hash(a, kind)
    demo.tag(a, demo.Song(a, kind, dict(SONG), cover=(11, 64)))
    with open(a, "rb") as fa, open(b, "rb") as fb:
        assert fa.read() != fb.read()  # FLAC may keep its size, by its padding
    assert scanner.audio_hash(a, kind) == before == scanner.audio_hash(b, kind)
    with open(a, "rb") as f:
        start, end = scanner.audio_range(f, os.path.getsize(a), kind)
    assert 0 <= start < end <= os.path.getsize(a)


def test_an_mp3s_id3v1_and_ape_tags_are_outside_its_audio(tmp_path):
    body = b"\xff\xfb" + b"\x11" * 1000
    ape = b"APETAGEX" + (2000).to_bytes(4, "little") + (64).to_bytes(4, "little") + b"\0" * 16
    v2 = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 10]) + b"\0" * 10
    data = v2 + body + b"\0" * 32 + ape + b"TAG" + b"\0" * 125
    path = tmp_path / "x.mp3"
    path.write_bytes(data)
    with open(path, "rb") as f:
        start, end = scanner.audio_range(f, len(data), "mp3")
    assert (start, end) == (len(v2), len(v2) + len(body))


def test_damaged_files_give_a_range_inside_them_whatever_their_kind(tmp_path):
    for kind in ("flac", "aac", "wav", "aiff", "vorbis", "opus", "mp3"):
        path = tmp_path / f"x.{kind}"
        for data in (b"", b"fLaC\x00", b"\x00\x00\x00\x08mdat", b"OggS" + b"\x00" * 40, b"ID3\x04"):
            path.write_bytes(data)
            with open(path, "rb") as f:
                start, end = scanner.audio_range(f, len(data), kind)
            assert 0 <= start <= end <= len(data), (kind, data)


def _library(tmp_path, audio):
    music = tmp_path / "Music"
    for n, kind in enumerate(("flac", "mp3", "aac", "opus"), 1):
        path = str(
            music
            / "Lumen Drift"
            / "Glass Harbor"
            / f"{n:02d} - Song.{audio[kind][-4:].lstrip('.')}"
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(audio[kind], path)
        demo.tag(
            path, demo.Song(path, kind, {**SONG, "track": n, "genre": ["Electronic", "Ambient"]})
        )
    return str(music)


def _rows(index):
    return {r[0]: r[1:] for r in index.read().execute("SELECT path, id, title, error FROM song")}


@pytest.mark.slow
def test_a_scan_fills_the_index_and_a_second_reads_nothing(audio, tmp_path):
    music = _library(tmp_path, audio)
    index = db.Index(str(tmp_path / "musikata.db"))
    progress = []
    with ThreadPoolExecutor(2) as pool:
        first = scanner.scan(music, index, pool, progress=lambda d, n: progress.append((d, n)))
        second = scanner.scan(music, index, pool)
    assert (first.added, first.unreadable) == (4, 0) and progress == [(4, 4)]
    album = index.read().execute("SELECT artist, title, songs, genre FROM album").fetchall()
    assert album == [("Lumen Drift", "Glass Harbor", 4, "Electronic")]
    assert (second.added, second.changed, second.unchanged) == (0, 0, 4)
    genres = index.read().execute("SELECT genre FROM song_genre ORDER BY song_id, position")
    assert [g for (g,) in genres][:2] == ["Electronic", "Ambient"]
    index.close()


@pytest.mark.slow
def test_a_scan_finds_a_change_a_move_by_hash_a_removal_and_an_unreadable_file(audio, tmp_path):
    music = _library(tmp_path, audio)
    index = db.Index(str(tmp_path / "musikata.db"))
    with ThreadPoolExecutor(2) as pool:
        scanner.scan(music, index, pool)
        before = _rows(index)
        album = os.path.join(music, "Lumen Drift", "Glass Harbor")
        f = mutagen.File(os.path.join(album, "01 - Song.flac"))
        f["TITLE"] = "Retitled"
        f.save()
        os.rename(os.path.join(album, "02 - Song.mp3"), os.path.join(music, "Moved.mp3"))
        os.remove(os.path.join(album, "04 - Song.opus"))
        _touch(os.path.join(album, "05 - Broken.flac"), b"fLaC" + b"\xff" * 30)
        res = scanner.scan(music, index, pool)
    after = _rows(index)
    assert (res.changed, res.moved, res.removed, res.added, res.unreadable) == (1, 1, 1, 1, 1)
    assert after["Lumen Drift/Glass Harbor/01 - Song.flac"][1] == "Retitled"
    assert after["Moved.mp3"][0] == before["Lumen Drift/Glass Harbor/02 - Song.mp3"][0]
    assert "Lumen Drift/Glass Harbor/04 - Song.opus" not in after
    assert after["Lumen Drift/Glass Harbor/05 - Broken.flac"][2]  # its reason (R2.8)
    albums = index.read().execute("SELECT artist, title, songs FROM album").fetchall()
    assert albums == [("Lumen Drift", "Glass Harbor", 3)]  # one removed; the moved one's tags stay
    index.close()


@pytest.mark.slow
def test_the_scan_reads_on_the_worker_processes(audio, tmp_path):
    music = _library(tmp_path, audio)
    index = db.Index(str(tmp_path / "musikata.db"))
    with workers.pool(2) as pool:
        res = scanner.scan(music, index, pool)
    assert res.added == 4 and len(_rows(index)) == 4
    index.close()


def test_a_file_gone_before_its_read_is_a_row_with_the_reason(tmp_path):
    r = scanner.read_one(str(tmp_path), scanner.Seen("gone.flac", 1, 1))
    assert r.error and r.tags is None


def test_a_reader_failing_in_a_way_no_one_expected_is_a_row_not_a_failed_scan(
    tmp_path, monkeypatch, caplog
):
    """A bug in reading one file (the MP4 reader once took iTunes' cpil, a bool, for a list) costs
    that file, listed with what went wrong, and never the rest of the scan."""

    def broken(fh, path):
        raise TypeError("'bool' object is not subscriptable")

    monkeypatch.setattr(scanner, "read_whole", broken)
    _touch(str(tmp_path / "a.m4a"))
    r = scanner.read_one(str(tmp_path), scanner.Seen("a.m4a", 1, 1))
    assert r.error == "TypeError: 'bool' object is not subscriptable" and r.tags is None
    assert "a.m4a" in caplog.text


def test_an_unreadable_file_that_goes_takes_its_row_with_it(tmp_path):
    """A file that couldn't be read has no audio hash, so nothing can be a move of it: when it
    goes, its row goes too (A2.2, step 4), and never stays in the library as a song that isn't
    there."""
    music = tmp_path / "Music"
    _touch(str(music / "Broken.flac"), b"fLaC" + b"\xff" * 30)
    index = db.Index(str(tmp_path / "musikata.db"))
    with ThreadPoolExecutor(1) as pool:
        first = scanner.scan(str(music), index, pool)
        os.remove(music / "Broken.flac")
        second = scanner.scan(str(music), index, pool, hold=False)  # all of a 1-song library
    assert first.unreadable == 1 and second.removed == 1
    assert _rows(index) == {}
    index.close()


# ---------- partial scans (A2.4) ----------


def _scan(music, index, scope=None, **kw):
    with ThreadPoolExecutor(1) as pool:
        return scanner.scan(str(music), index, pool, scope=scope, **kw)


def _scope(*folders, known=None):
    return scanner.Scope(frozenset(folders), known or {})


@pytest.fixture
def lib(tmp_path):
    music = tmp_path / "Music"
    music.mkdir()
    index = db.Index(str(tmp_path / "musikata.db"))
    yield music, index
    index.close()


def test_a_partial_scan_reads_only_the_folders_named_passing_by_the_known_ones_under_them(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    wav(music / "A" / "Sub" / "2.wav", 2)
    wav(music / "B" / "3.wav", 3)
    known = _scan(music, index).folders
    assert set(known) == {"", "A", "A/Sub", "B"}
    wav(music / "A" / "4.wav", 4)
    wav(music / "A" / "Sub" / "5.wav", 5)
    wav(music / "B" / "6.wav", 6)
    os.remove(music / "B" / "3.wav")
    res = _scan(music, index, _scope("A", known=known))
    assert (res.added, res.removed, res.unchanged) == (1, 0, 1)
    assert [s.path for s in res.read] == ["A/4.wav"]
    assert set(res.folders) == {"A"} and res.gone_folders == set()
    assert set(_rows(index)) == {"A/1.wav", "A/4.wav", "A/Sub/2.wav", "B/3.wav"}


@pytest.mark.parametrize("partial", [False, True], ids=["whole", "folder"])
def test_every_scan_reads_again_a_file_that_failed_though_it_didnt_change(
    lib, monkeypatch, partial
):
    """R2.3: a file that couldn't be read for a reason outside it (its permission, fixed with
    chmod, which changes neither its size nor its time) is read again by the next scan, a whole one
    or its folder's, and is a song like any other once it reads."""
    music, index = lib
    wav(music / "A" / "1.wav", 1, "One")
    wav(music / "A" / "2.wav", 2, "Two")
    read_whole = scanner.read_whole

    def refused(fh, path):
        if path.endswith("2.wav"):
            raise PermissionError(13, "Permission denied", path)
        return read_whole(fh, path)

    monkeypatch.setattr(scanner, "read_whole", refused)
    known = _scan(music, index).folders
    assert _rows(index)["A/2.wav"][1:] == (None, "Permission denied")
    monkeypatch.setattr(scanner, "read_whole", read_whole)  # the permission fixed
    res = _scan(music, index, _scope("A", known=known) if partial else None)
    assert [s.path for s in res.read] == ["A/2.wav"] and (res.changed, res.unreadable) == (1, 0)
    assert _rows(index)["A/2.wav"][1:] == ("Two", None)


def test_a_folder_new_under_a_named_one_is_walked_whole_and_one_gone_takes_its_rows(lib):
    music, index = lib
    wav(music / "A" / "Old" / "1.wav", 1)
    wav(music / "A" / "Old" / "Deep" / "2.wav", 2)
    known = _scan(music, index).folders
    shutil.rmtree(music / "A" / "Old")
    wav(music / "A" / "New" / "Deep" / "3.wav", 3)
    # named twice: walked once; the removals, not R2.10.1's question, are the subject
    res = _scan(music, index, _scope("A", "A/New", known=known), hold=False)
    assert (res.added, res.removed) == (1, 2)
    assert set(res.folders) == {"A", "A/New", "A/New/Deep"}
    assert res.gone_folders == {"A/Old", "A/Old/Deep"}
    assert set(_rows(index)) == {"A/New/Deep/3.wav"}


def test_a_named_folder_ignored_hidden_or_gone_takes_its_rows_and_its_folders_with_it(lib):
    music, index = lib
    for n, path in enumerate(("A/1.wav", "A/Sub/2.wav", "B/3.wav", "C/4.wav", "D/5.wav")):
        wav(music / path, n)
    known = _scan(music, index).folders
    _touch(str(music / "A" / scanner.IGNORE), b"")
    os.rename(music / "B", music / ".B")
    shutil.rmtree(music / "C")
    res = _scan(music, index, _scope("", "A", "B", "C", known=known), hold=False)
    assert res.removed == 4 and set(_rows(index)) == {"D/5.wav"}
    assert res.gone_folders == {"A", "A/Sub", "B", "C"} and set(res.folders) == {""}  # D passed by


def test_what_puts_a_folder_outside_the_library_now(tmp_path):
    root = str(tmp_path)
    for p in ("a/b/x", ".hidden/x", "skip/x", "ignored/in/x"):
        _touch(os.path.join(root, p))
    _touch(os.path.join(root, "ignored", scanner.IGNORE), b"")
    assert not scanner.outside(root, "") and not scanner.outside(root, "a/b")
    assert scanner.outside(root, ".hidden") and scanner.outside(root, "skip", ["skip/"])
    assert scanner.outside(root, "ignored/in") and scanner.outside(root, "a/gone")
    assert scanner.outside(root, "a/b/x")  # a file, not a folder
    assert scanner.outside(str(tmp_path / "none"), "")


def test_the_hidden_attribute_is_windows_hidden_flag(monkeypatch):
    """R2.3.1 on Windows: the walk reads the attribute from each entry's stat; elsewhere stat has
    no attributes, and nothing is hidden by them."""
    monkeypatch.setattr(stat, "FILE_ATTRIBUTE_HIDDEN", 2, raising=False)
    assert scanner._hidden_attribute(types.SimpleNamespace(st_file_attributes=2 | 32))
    assert not scanner._hidden_attribute(types.SimpleNamespace(st_file_attributes=32))
    assert not scanner._hidden_attribute(types.SimpleNamespace())


def test_a_move_between_two_named_folders_keeps_its_row(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    (music / "B").mkdir()
    known = _scan(music, index).folders
    before = _rows(index)["A/1.wav"][0]
    os.rename(music / "A" / "1.wav", music / "B" / "1.wav")
    res = _scan(music, index, _scope("A", "B", known=known))
    assert (res.moved, res.added, res.removed) == (1, 0, 0)
    assert _rows(index) == {"B/1.wav": (before, None, None)}


def test_a_move_into_a_named_folder_from_one_not_named_keeps_its_row(lib):
    """The file's old folder may be rescanned later, or not at all: the new file takes the row
    of the song with its hash whose file is gone, wherever that was (A2.2, A2.4)."""
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    wav(music / "A" / "2.wav", 2)
    wav(music / "C" / "2.wav", 2)  # a copy, still there: not taken
    (music / "B").mkdir()
    known = _scan(music, index).folders
    rows = _rows(index)
    os.rename(music / "A" / "1.wav", music / "B" / "1.wav")
    res = _scan(music, index, _scope("B", known=known))
    assert (res.moved, res.added) == (1, 0) and _rows(index)["B/1.wav"][0] == rows["A/1.wav"][0]
    res = _scan(music, index, _scope("A", known=known))  # its old folder, later: nothing gone
    assert (res.moved, res.removed, res.unchanged) == (0, 0, 1)
    assert set(_rows(index)) == {"A/2.wav", "B/1.wav", "C/2.wav"}


def test_a_copy_then_its_original_removed_is_a_move_whichever_folder_is_scanned_first(lib):
    """A move between drives (a folder joined by a link, R2.3.2) copies, then removes: the copy's
    folder is rescanned while the original is still there, and the original's later. The song
    keeps its row (A2.2) at its new path, and the copy's row goes."""
    music, index = lib
    wav(music / "A" / "1.wav", 1, "Signal Fires")
    wav(music / "A" / "2.wav", 2)
    (music / "B").mkdir()
    known = _scan(music, index).folders
    rows = _rows(index)
    shutil.copy2(music / "A" / "1.wav", music / "B" / "1.wav")
    shutil.copy2(music / "A" / "2.wav", music / "B" / "2.wav")
    res = _scan(music, index, _scope("B", known=known))
    assert res.added == 2 and set(res.copied.values()) == {"B/1.wav", "B/2.wav"}
    os.remove(music / "A" / "1.wav")
    os.remove(music / "B" / "2.wav")  # the copy goes instead: the original stays itself
    copied = res.copied
    res = _scan(music, index, _scope("A", "B", known=known), copied=copied)
    assert (res.moved, res.removed) == (1, 1) and res.copied == {}
    after = _rows(index)
    assert after == {
        "B/1.wav": (rows["A/1.wav"][0], "Signal Fires", None),
        "A/2.wav": rows["A/2.wav"],
    }
    fts = index.read().execute("SELECT rowid FROM song_fts WHERE song_fts MATCH 'signal'")
    assert [r for (r,) in fts] == [rows["A/1.wav"][0]]


def test_a_copy_whose_original_stays_stays_a_song_of_its_own(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    (music / "B").mkdir()
    known = _scan(music, index).folders
    shutil.copy2(music / "A" / "1.wav", music / "B" / "1.wav")
    copied = _scan(music, index, _scope("B", known=known)).copied
    res = _scan(music, index, _scope("A", known=known), copied=copied)
    assert (res.moved, res.removed, res.unchanged) == (0, 0, 1) and res.copied == copied
    assert set(_rows(index)) == {"A/1.wav", "B/1.wav"}
    assert not scanner.take_over(index.read(), "A/none.wav", "B/1.wav", None)


def test_a_file_musikata_wrote_itself_isnt_read_again(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    known = _scan(music, index).folders
    wav(music / "A" / "1.wav", 1, "Retitled")  # as a later slice's write would
    st = os.stat(music / "A" / "1.wav")
    expected = {"A/1.wav": (st.st_size, st.st_mtime_ns)}
    res = _scan(music, index, _scope("A", known=known), expected=expected)
    assert (res.changed, res.unchanged, res.read) == (0, 1, [])
    res = _scan(music, index, _scope("A", known=known))  # unknown to it: read
    assert res.changed == 1 and _rows(index)["A/1.wav"][1] == "Retitled"


def test_a_partial_scan_of_a_root_that_isnt_there_takes_nothing_for_removed(lib, caplog):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    known = _scan(music, index).folders
    shutil.rmtree(music)
    res = _scan(music, index, _scope("", "A", known=known))
    assert res.removed == 0 and set(_rows(index)) == {"A/1.wav"} and "isn't there" in caplog.text


def test_a_partial_scan_keeps_albums_search_and_the_covers_of_folders_it_didnt_walk(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1, "Undertow")
    wav(music / "B" / "2.wav", 2, "Neap Tide")
    _touch(str(music / "A" / "cover.jpg"))
    known = _scan(music, index).folders
    index.write(lambda c: c.execute("UPDATE song SET album = 'X', albumartist = 'Y'")).result()
    index.write(lambda c: [albums.place(c, i, albums.Touched()) for i in (1, 2)]).result()
    t = albums.Touched()
    t.albums.update(r for (r,) in index.read().execute("SELECT id FROM album"))
    index.write(lambda c: albums.refresh(c, t, {"A": [art.Image("cover.jpg", 1, 1)], "B": []}))
    wav(music / "B" / "2.wav", 2, "Spring Tide")
    _scan(music, index, _scope("B", known=known))
    c = index.read()
    assert c.execute("SELECT title, songs, folder_image FROM album").fetchall() == [
        ("X", 1, "A/cover.jpg")
    ]  # B/2.wav read again: its album tag gone; A's cover kept, A not walked
    found = c.execute(
        "SELECT path FROM song JOIN song_fts ON song_fts.rowid = song.id"
        " WHERE song_fts MATCH 'spring'"
    )
    assert [p for (p,) in found] == ["B/2.wav"]


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform.startswith("win"), reason="links")
def test_a_link_new_in_a_named_folder_leading_back_to_a_known_one_is_skipped(lib, caplog):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    (music / "B").mkdir()
    known = _scan(music, index).folders
    os.symlink(music / "A", music / "B" / "back")
    os.symlink(music / "B", music / "B" / "self")
    caplog.set_level(logging.INFO)
    res = _scan(music, index, _scope("B", known=known))
    assert res.added == 0 and set(res.folders) == {"B"} and "leads back" in caplog.text


# ---------- a root that isn't there (R2.10, R2.10.1) ----------


def _songs(music, n, folder="A", start=0):
    for i in range(start, start + n):
        wav(music / folder / f"{i}.wav", i)


def test_a_root_that_isnt_there_is_scanned_without_taking_any_song_for_removed(tmp_path):
    music = tmp_path / "Music"
    _songs(music, 3)
    index = db.Index(str(tmp_path / "musikata.db"))
    known = _scan(music, index).folders
    shutil.move(music, tmp_path / "unplugged")
    whole = _scan(music, index)
    partial = _scan(music, index, _scope("A", known=known))
    assert whole.missing and partial.missing and whole.removed == partial.removed == 0
    assert set(_rows(index)) == {"A/0.wav", "A/1.wav", "A/2.wav"}
    assert not music.exists()
    index.close()


class _Unplugging:
    """A pool that unplugs the root (moves it away) as the files are read: the root goes while it
    is scanned."""

    def __init__(self, music, away):
        self.music, self.away = music, away

    def map(self, fn, *args):
        out = [fn(*a) for a in zip(*args, strict=True)]
        shutil.move(self.music, self.away)
        return out


def test_a_root_that_goes_while_it_is_scanned_loses_nothing(tmp_path):
    music = tmp_path / "Music"
    _songs(music, 4)
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)
    os.remove(music / "A" / "3.wav")  # gone, but not taken out: the root went meanwhile
    wav(music / "A" / "new.wav", 9)  # read as the root goes
    res = scanner.scan(str(music), index, _Unplugging(music, tmp_path / "away"))
    assert res.missing and res.removed == 0 and res.added == 1
    assert "A/3.wav" in _rows(index)
    index.close()


def test_a_link_that_leads_nowhere_keeps_its_songs_and_is_named(tmp_path, caplog):
    music, usb = tmp_path / "Music", tmp_path / "usb"
    _songs(music, 1)
    _songs(usb, 2, "Archive")
    os.symlink(usb / "Archive", music / "Archive")
    index = db.Index(str(tmp_path / "musikata.db"))
    known = _scan(music, index).folders
    assert set(_rows(index)) == {"A/0.wav", "Archive/0.wav", "Archive/1.wav"}
    shutil.move(usb, tmp_path / "unplugged")
    caplog.set_level(logging.WARNING)
    whole = _scan(music, index, hold=False)
    partial = _scan(music, index, _scope("Archive", known=known), hold=False)
    assert whole.unreachable == {"Archive"} == partial.unreachable
    assert whole.removed == partial.removed == 0 and len(_rows(index)) == 3
    assert "the linked folder Archive can't be reached" in caplog.text
    shutil.move(tmp_path / "unplugged", usb)
    back = _scan(music, index)
    assert back.unreachable == set() and back.removed == 0
    index.close()


def test_a_linked_folder_that_cant_be_read_keeps_its_songs(tmp_path, monkeypatch):
    music, share = tmp_path / "Music", tmp_path / "share"
    _songs(share, 2, "Live")
    music.mkdir()
    os.symlink(share / "Live", music / "Live", target_is_directory=True)
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)
    real = os.scandir

    def asleep(path="."):
        if str(path).endswith("Live"):
            raise OSError(5, "Input/output error")  # a NAS gone to sleep
        return real(path)

    monkeypatch.setattr(scanner.os, "scandir", asleep)
    res = _scan(music, index, hold=False)
    assert res.unreachable == {"Live"} and res.removed == 0 and len(_rows(index)) == 2
    index.close()


def test_a_folder_under_a_link_that_leads_nowhere_names_the_link():
    assert scanner.unreachable_link("/nowhere", "") is None
    assert scanner.under("A/1.wav", {"A"}) and scanner.under("A", {"A"})
    assert not scanner.under("AB/1.wav", {"A"}) and not scanner.under("A/1.wav", set())


def test_more_than_a_quarter_and_more_than_20_gone_is_held_for_the_users_answer(tmp_path, caplog):
    music = tmp_path / "Music"
    _songs(music, 46, "A")
    _songs(music, 4, "B", start=46)
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)
    for i in range(20):  # 20 of 50: more than a quarter, but not more than 20
        os.remove(music / "A" / f"{i}.wav")
    res = _scan(music, index)
    assert res.held == [] and res.removed == 20 and len(_rows(index)) == 30
    for i in range(20, 41):  # 21 of 30: more than a quarter, and more than 20
        os.remove(music / "A" / f"{i}.wav")
    caplog.set_level(logging.WARNING)
    res = _scan(music, index)
    gone = sorted(f"A/{i}.wav" for i in range(20, 41))
    assert res.held == gone and res.songs == 30 and res.removed == 0
    assert len(_rows(index)) == 30 and "the user is asked" in caplog.text
    kept = _scan(music, index, keep=set(res.held))  # Keep them: not asked about again
    assert kept.held == [] and kept.removed == 0 and len(_rows(index)) == 30
    assert scanner.remove(str(music), index, res.held) == 21  # Remove
    assert set(_rows(index)) == {*(f"A/{i}.wav" for i in range(41, 46)),
                                 *(f"B/{i}.wav" for i in range(46, 50))}  # fmt: skip
    index.close()


def test_a_quarter_is_of_the_whole_library_whichever_scan_finds_them_gone(tmp_path):
    music = tmp_path / "Music"
    _songs(music, 25, "A")
    _songs(music, 59, "B", start=25)
    index = db.Index(str(tmp_path / "musikata.db"))
    known = _scan(music, index).folders
    for i in range(21):  # 21 of 84, though most of A: a quarter, not more
        os.remove(music / "A" / f"{i}.wav")
    res = _scan(music, index, _scope("A", known=known))
    assert res.held == [] and res.removed == 21
    for i in range(25, 47):  # 22 of the 63 left, though only B is scanned: more
        os.remove(music / "B" / f"{i}.wav")
    res = _scan(music, index, _scope("B", known=known))
    assert res.held == [f"B/{i}.wav" for i in range(25, 47)] and res.songs == 63
    assert res.removed == 0
    index.close()


def test_a_scan_asks_first_over_a_quarter_and_over_20_gone():
    assert not scanner.asks_first(0, 0) and not scanner.asks_first(1, 1)
    assert not scanner.asks_first(20, 40)  # over a quarter, not over 20
    assert scanner.asks_first(21, 40) and scanner.asks_first(21, 21)  # over both
    assert not scanner.asks_first(21, 84)  # a quarter, not more
    assert scanner.asks_first(21, 83)
    assert not scanner.asks_first(30, 200)  # over 20, under a quarter


def test_songs_taken_out_on_remove_are_those_still_gone_while_the_root_is_there(tmp_path):
    music = tmp_path / "Music"
    _songs(music, 3)
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)
    os.remove(music / "A" / "0.wav")
    assert scanner.remove(str(tmp_path / "gone"), index, ["A/0.wav"]) == 0  # no root: nothing
    assert scanner.remove(str(music), index, ["A/0.wav", "A/1.wav", "A/9.wav"]) == 1
    assert set(_rows(index)) == {"A/1.wav", "A/2.wav"}  # A/1.wav is there; A/9.wav never was
    index.close()


# ---------- MusiKata's own writes (A3.4, A2.4) ----------


def test_a_copy_a_write_left_behind_is_never_a_song_and_the_next_scan_removes_it(lib, caplog):
    """A3.4: a crash's copy, `.<name>.musikata-tmp`, goes at the next scan, whole or partial; one
    touched moments ago, maybe another MusiKata's write in progress, stays until it is old."""
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    for copy in (music / ".1.wav.musikata-tmp", music / "A" / ".1.wav.musikata-tmp"):
        shutil.copyfile(music / "A" / "1.wav", copy)
    st = os.stat(music / "A" / ".1.wav.musikata-tmp")
    clock = FakeClock(datetime.fromtimestamp(max(st.st_mtime, st.st_ctime), UTC))
    clock.advance(seconds=1)
    res = _scan(music, index, clock=clock)
    assert [s.path for s in res.read] == ["A/1.wav"]
    assert sorted(n for n in os.listdir(music / "A") if n.startswith(".")) == [
        ".1.wav.musikata-tmp"
    ]
    clock.advance(seconds=safe.LEFTOVER)
    caplog.set_level(logging.INFO)
    _scan(music, index, _scope("A", known=res.folders), clock=clock)
    assert os.listdir(music / "A") == ["1.wav"]
    assert (music / ".1.wav.musikata-tmp").exists()  # the root wasn't walked
    _scan(music, index, clock=clock)
    assert sorted(os.listdir(music)) == ["A"]
    assert "a copy a write left behind" in caplog.text
    assert set(_rows(index)) == {"A/1.wav"}


def test_a_file_musikata_wrote_has_its_row_updated_from_what_was_written_and_isnt_read_again(
    lib, caplog
):
    """A2.4: the write's own result is the row, so neither a scan nor a watched rescan reads the
    file again, even when it kept its modification time (R4.7.1)."""
    music, index = lib
    wav(music / "A" / "1.wav", 1, "Signal Fires")
    wav(music / "B" / "2.wav", 2, "Undertow")
    _scan(music, index)
    first = {p: (s, m) for p, s, m in index.read().execute("SELECT path, size, mtime_ns FROM song")}
    written = [
        tags.save(str(music / "A" / "1.wav"), {"title": "Tidewater", "genres": ["Folk", "Jazz"]},
                  audio_hash=scanner.audio_hash),
        tags.save(str(music / "B" / "2.wav"), {"album": "Glass Harbor"},
                  audio_hash=scanner.audio_hash, keep_mtime=True),
    ]  # fmt: skip
    outside = dataclasses.replace(written[0], path=str(music.parent / "elsewhere.wav"))
    res = index.write(lambda c: scanner.wrote(c, str(music), [*written, outside])).result()
    assert (res.added, res.changed) == (0, 2)
    assert "didn't index" in caplog.text and "isn't under" in caplog.text
    rows = {
        p: (t, a, s, m)
        for p, t, a, s, m in index.read().execute(
            "SELECT path, title, album, size, mtime_ns FROM song"
        )
    }
    assert rows["A/1.wav"] == ("Tidewater", None, written[0].size, written[0].mtime_ns)
    assert rows["B/2.wav"] == ("Undertow", "Glass Harbor", written[1].size, first["B/2.wav"][1])
    genres = index.read().execute(
        "SELECT genre FROM song_genre JOIN song ON song.id = song_id WHERE path = 'A/1.wav'"
        " ORDER BY position"
    )
    assert [g for (g,) in genres] == ["Folk", "Jazz"]
    assert _scan(music, index).read == []


def test_a_paths_place_under_the_root_or_none_outside_it(tmp_path):
    root = str(tmp_path / "Music")
    assert scanner.path_under(root, os.path.join(root, "A", "1.flac")) == "A/1.flac"
    assert scanner.path_under(root, os.path.join(root, "..Odd", "1.flac")) == "..Odd/1.flac"
    for outside in (root, str(tmp_path / "Other" / "1.flac"), str(tmp_path)):
        assert scanner.path_under(root, outside) is None


def test_a_song_a_scan_finds_new_is_added_now_and_on_a_first_scan_when_its_file_was(tmp_path):
    """R8.9's "added in the last N days" (A2.1's `song.added`): a song a scan finds new was added
    at the scan's time, but on the library's first scan at its file's modification time, so a new
    library doesn't hold every song as added today; a song moved keeps its time."""
    from datetime import timedelta

    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)

    music = tmp_path / "Music"
    wav(music / "A" / "a.wav", 1)
    os.utime(music / "A" / "a.wav", (1_600_000_000, 1_600_000_000))
    index = db.Index(str(tmp_path / "m.db"))
    clock = FakeClock(now)
    with ThreadPoolExecutor(2) as pool:
        scanner.scan(str(music), index, pool, clock=clock)
        wav(music / "B" / "b.wav", 2)
        os.utime(music / "B" / "b.wav", (1_600_000_000, 1_600_000_000))
        clock.advance(days=1)
        scanner.scan(str(music), index, pool, clock=clock)
        os.makedirs(music / "C")
        os.rename(music / "B" / "b.wav", music / "C" / "b.wav")  # a move keeps its time
        clock.advance(days=1)
        scanner.scan(str(music), index, pool, clock=clock)
    added = dict(index.read().execute("SELECT path, added FROM song"))
    index.close()
    assert added == {"A/a.wav": 1_600_000_000.0, "C/b.wav": (now + timedelta(days=1)).timestamp()}


def test_ignoring_a_folder_writes_its_musikataignore_and_its_songs_leave_at_once(tmp_path):
    """R2.11.1, R2.3.1: Ignore this folder writes the folder's .musikataignore, so no scan walks
    it, and its songs and folders leave the index at once, their files left where they are; an
    ignore file there already stays as it was, and the root itself can't be ignored."""
    root = tmp_path / "Music"
    wav(root / "Keep" / "a.wav", 1)
    wav(root / "Kindling" / "b.wav", 2)
    wav(root / "Kindling" / "Live" / "c.wav", 3)
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        with ThreadPoolExecutor(1) as pool:
            scanner.scan(str(root), index, pool, hold=False)
            path = scanner.ignore(str(root), "Kindling")
            assert path == str(root / "Kindling" / scanner.IGNORE)
            assert scanner.forget(index, "Kindling") == 2
            c = index.read()
            assert [p for (p,) in c.execute("SELECT path FROM song")] == ["Keep/a.wav"]
            assert sorted(p for (p,) in c.execute("SELECT path FROM folder")) == ["", "Keep"]
            assert (root / "Kindling" / "Live" / "c.wav").exists()
            (root / "Kindling" / scanner.IGNORE).write_text("kept")
            scanner.ignore(str(root), "Kindling")
            assert (root / "Kindling" / scanner.IGNORE).read_text() == "kept"
            assert scanner.scan(str(root), index, pool, hold=False).added == 0
            assert scanner.forget(index, "Gone") == 0
        with pytest.raises(ValueError):
            scanner.ignore(str(root), "")
    finally:
        index.close()


def test_settings_list_the_folders_a_musikataignore_keeps_out_and_let_one_back_in(tmp_path):
    """R2.11.1, R13.2: Settings lists the folders ignored, but not inside one, a hidden one or one
    the settings skip; taking a folder's .musikataignore away lets the next scan walk it."""
    root = tmp_path / "Music"
    for folder in ("A/Out", "A/Out/Deeper", "B", ".hidden/Out", "Skipped/Out", ".musikata"):
        (root / folder).mkdir(parents=True)
    for folder in ("A/Out", "A/Out/Deeper", ".hidden/Out", "Skipped/Out", "B"):
        (root / folder / scanner.IGNORE).write_text("")
    os.symlink(root / "A", root / "B" / "loop")  # a link back is looked in once
    assert scanner.ignored_folders(str(root), ("Skipped",)) == ["A/Out", "B"]
    assert scanner.unignore(str(root), "B") and not (root / "B" / scanner.IGNORE).exists()
    assert scanner.unignore(str(root), "B")  # none there: nothing to do
    assert scanner.ignored_folders(str(root), ("Skipped",)) == ["A/Out"]
    assert scanner.ignored_folders(str(tmp_path / "gone")) == []


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0,
                    reason="permissions: POSIX, not as root")  # fmt: skip
def test_an_ignore_file_that_cant_be_removed_says_so(tmp_path, caplog):
    folder = tmp_path / "Music" / "A"
    folder.mkdir(parents=True)
    (folder / scanner.IGNORE).write_text("")
    os.chmod(folder, 0o500)
    try:
        assert not scanner.unignore(str(tmp_path / "Music"), "A")
        assert "couldn't remove" in caplog.text
    finally:
        os.chmod(folder, 0o700)


# ---------- one file read again now (R2.8's Retry) ----------


def test_a_file_read_again_that_reads_is_a_song_like_any_other(lib, monkeypatch):
    music, index = lib
    wav(music / "A" / "1.wav", 1, "One")
    read_whole = scanner.read_whole

    def denied(fh, path):
        raise PermissionError(13, "Permission denied", path)

    monkeypatch.setattr(scanner, "read_whole", denied)
    _scan(music, index)
    monkeypatch.setattr(scanner, "read_whole", read_whole)  # the permission fixed
    with ThreadPoolExecutor(1) as pool:
        r = scanner.read_again(str(music), index, pool, "A/1.wav")
    assert r is not None and r.error is None
    assert _rows(index)["A/1.wav"][1:] == ("One", None)
    assert index.read().execute("SELECT error_cause, kind FROM song").fetchone() == (None, "wav")
    album = index.read().execute("SELECT count(*) FROM folder WHERE path = 'A'").fetchone()
    assert album == (1,)  # its folder summarized with it


def test_a_file_read_again_that_still_fails_has_its_new_error(lib, monkeypatch, caplog):
    music, index = lib
    (music / "A").mkdir()
    (music / "A" / "1.flac").write_bytes(b"fLaC" + b"\xff" * 30)
    _scan(music, index)
    before = _rows(index)["A/1.flac"]
    wav(music / "A" / "1.flac", 1)  # rewritten, but a WAV named .flac
    with ThreadPoolExecutor(1) as pool:
        r = scanner.read_again(str(music), index, pool, "A/1.flac")
    assert r is not None and r.cause == "misnamed"  # its bytes are another kind (R2.8)
    after = _rows(index)["A/1.flac"]
    assert after[0] == before[0] and after[2] != before[2] and after[2].endswith("a WAV file's")
    assert "couldn't read" in caplog.text and "again" in caplog.text


def test_a_file_gone_when_read_again_keeps_its_row_saying_so_and_no_row_is_made(lib):
    music, index = lib
    (music / "1.flac").write_bytes(b"fLaC")
    _scan(music, index)
    was = _rows(index)["1.flac"][2]
    os.remove(music / "1.flac")
    with ThreadPoolExecutor(1) as pool:
        r = scanner.read_again(str(music), index, pool, "1.flac")
        assert scanner.read_again(str(music), index, pool, "never.flac") is None
        wav(music / "new.wav", 1)
        assert scanner.read_again(str(music), index, pool, "new.wav") is None
    assert r is not None and r.cause == "other"
    assert _rows(index)["1.flac"][2] == r.error != was  # the system's words for a file gone
    assert set(_rows(index)) == {"1.flac"}


# ---------- an empty root: no file the scan wouldn't skip (R20.11, A8.8)

from hypothesis import example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from musikata_core.scanner import Listed, holds_nothing, listing  # noqa: E402


@pytest.mark.parametrize(
    "listed, skip, empty",
    [
        ([], (), True),
        ([Listed("")], (), True),
        ([Listed("", files=((".DS_Store", True),))], (), True),
        ([Listed("", files=(("desktop.ini", True),))], (), True),
        ([Listed("", files=(("notes.txt", False),))], (), False),
        ([Listed("", files=(("song.mp3", False),))], (), False),
        ([Listed(""), Listed(".musikata", True, (("root.json", False),))], (), True),
        ([Listed(""), Listed(".musikata", False, (("root.json", False),))], (), True),
        ([Listed(""), Listed("a", True), Listed("a/b", False, (("x.mp3", False),))], (), True),
        ([Listed(""), Listed("a", files=((".musikataignore", False), ("x.mp3", False)))], (), True),
        ([Listed(""), Listed("a"), Listed("a/b", files=(("x.mp3", False),))], ("a",), True),
        ([Listed(""), Listed("a"), Listed("a/b", files=(("x.mp3", False),))], ("/a/",), True),
        ([Listed(""), Listed("a"), Listed("a/b", files=(("x.mp3", False),))], ("a/b",), True),
        ([Listed(""), Listed("a"), Listed("a/b", files=(("x.mp3", False),))], ("b",), False),
        ([Listed(""), Listed("a", unreadable=True)], (), False),
        ([Listed(""), Listed(".hidden", True, unreadable=True)], (), True),
        ([Listed("", files=((".musikataignore", False), ("x.mp3", False)))], (), True),
        ([Listed(""), Listed("lost+found", unreadable=True)], (), True),  # a new drive's
        ([Listed(""), Listed("lost+found", files=(("#1234", False),))], (), True),
        ([Listed(""), Listed("a"), Listed("a/lost+found", unreadable=True)], (), False),
        ([Listed(""), Listed("Lost+Found", unreadable=True)], (), False),
    ],
)
def test_a_root_is_empty_when_it_holds_no_file_the_scan_wouldnt_skip(listed, skip, empty):
    """Decision 6: hidden files and folders, a folder holding .musikataignore, the settings'
    skipped folders, .musikata and all inside them are skipped; any other file, of any kind,
    makes the root not empty, and so does a folder that couldn't be read."""
    assert holds_nothing(listed, skip) is empty


def test_the_listing_stops_at_the_first_file_that_counts():
    def endless():
        yield Listed("", files=(("x.flac", False),))
        raise AssertionError("listed past the first file that counts")

    assert holds_nothing(endless()) is False


def test_the_listing_of_a_real_folder_follows_links_once_and_passes_by_what_the_walk_does(
    tmp_path,
):
    (tmp_path / ".musikata").mkdir()
    (tmp_path / ".musikata" / "root.json").write_text("{}")
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / ".DS_Store").write_text("")
    (tmp_path / "a" / "back").symlink_to(tmp_path)  # a loop: listed once
    found = list(listing(str(tmp_path), ()))
    assert [f.folder for f in found] == ["", "a"]  # .musikata, hidden, not entered
    assert found[1].files == ((".DS_Store", True),)
    assert holds_nothing(found)
    (tmp_path / "a" / "cover.jpg").write_text("")
    assert not holds_nothing(listing(str(tmp_path), ()))


def test_a_new_drives_lost_and_found_at_the_root_is_passed_by(tmp_path):
    """The review of S3, finding 10: a new ext4 drive's lost+found, which only the system may
    read, made every new drive "not empty" (and "holds another library"); the root's own is
    passed by, and any other folder that can't be read still counts."""
    lost = tmp_path / "lost+found"
    lost.mkdir()
    lost.chmod(0)
    try:
        assert empty_root(tmp_path)
        (tmp_path / "Music").mkdir()
        (tmp_path / "Music" / "lost+found").mkdir()
        (tmp_path / "Music" / "lost+found").chmod(0)
        assert not empty_root(tmp_path) or os.access(tmp_path / "Music" / "lost+found", os.R_OK)
    finally:
        lost.chmod(0o700)
        if (tmp_path / "Music" / "lost+found").exists():
            (tmp_path / "Music" / "lost+found").chmod(0o700)


def empty_root(root, skip=()):
    return holds_nothing(listing(str(root), skip), skip)


def walked(root, skip=()):
    return [seen.path for seen in scanner.walk(str(root), skip)]


def test_a_folder_reached_by_a_visible_link_counts_wherever_else_its_real_path_is(tmp_path):
    """Decision 6 is the scan's own rule: a folder the walk enters by a visible link holds songs,
    though its real path is under a hidden folder, or reached first by a link in an ignored
    folder, or under a folder the settings skip (the review of S3, finding 1)."""
    a = tmp_path / "a"
    (a / ".stash" / "albums").mkdir(parents=True)
    (a / ".stash" / "albums" / "song.mp3").write_bytes(b"x")
    (a / "music").symlink_to(a / ".stash" / "albums")
    b, out = tmp_path / "b", tmp_path / "outside"
    (b / "Archive").mkdir(parents=True)
    (b / "Archive" / ".musikataignore").write_text("")
    out.mkdir()
    (out / "song.flac").write_bytes(b"x")
    (b / "Archive" / "old").symlink_to(out)
    (b / "Music").symlink_to(out)
    c = tmp_path / "c"
    (c / "Podcasts" / "show").mkdir(parents=True)
    (c / "Podcasts" / "show" / "ep.mp3").write_bytes(b"x")
    (c / "Show").symlink_to(c / "Podcasts" / "show")
    for root, skip in ((a, ()), (b, ()), (c, ("Podcasts",))):
        assert walked(root, skip) and not empty_root(root, skip), root.name


def test_an_entry_that_cant_be_looked_at_makes_its_folder_unreadable(tmp_path, monkeypatch):
    """A link to a share that can't be reached now, or a loop of links, may hold anything: not
    empty, where the listing once passed it by as gone."""
    (tmp_path / "loop1").symlink_to("loop2")
    (tmp_path / "loop2").symlink_to("loop1")
    assert not empty_root(tmp_path)

    class Entry:
        def __init__(self, e):
            self._e, self.name, self.path = e, e.name, e.path

        def is_dir(self, follow_symlinks=True):
            raise OSError(116, "Stale file handle")

        def stat(self, follow_symlinks=True):
            return self._e.stat(follow_symlinks=follow_symlinks)

    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "share").mkdir()
    scandir = os.scandir
    monkeypatch.setattr(
        os, "scandir", lambda p: [Entry(e) if e.name == "share" else e for e in scandir(p)]
    )
    found = list(listing(str(plain), ()))
    assert found == [Listed("", unreadable=True)] and not holds_nothing(found)


_TREE_NAMES = ("a", "b", ".h", "Skip", "c d", "lost+found", "x.musikata-sync")


@st.composite
def _trees(draw):
    """A tree's steps: folders, links to folders made so far, .musikataignore, and files."""
    steps = draw(st.lists(st.tuples(st.integers(0, 3), st.integers(0, 50),
                                    st.sampled_from(_TREE_NAMES),
                                    st.sampled_from((".mp3", ".flac", ".txt", ".musikata-sync",
                                                     ".musikata-tmp", ""))),
                          max_size=10))  # fmt: skip
    return steps, draw(st.booleans())


@settings(deadline=None)
@given(_trees())
@example(([(3, 0, "Skip", "")], True))  # a file the settings skip, by its path: found by Hypothesis
def test_a_root_the_listing_finds_empty_is_one_the_walk_finds_no_file_in(tree):
    """Property (the review of S3, finding 1; R20.15): over trees of folders, links (back up,
    across, into hidden, ignored or skipped folders), .musikataignore, hidden and skipped folders,
    sync's waiting files and safe writes' copies by name, and `lost+found` at the top and below
    it, a root the listing finds empty is one the scan's walk finds no file in, and one it finds
    a file in isn't empty: the two agree."""
    import tempfile

    steps, skipping = tree
    skip = ("Skip",) if skipping else ()
    with tempfile.TemporaryDirectory() as top:
        root = os.path.join(top, "root")
        os.makedirs(os.path.join(root, ".musikata"))
        folders = [""]
        for kind, at, name, ext in steps:
            parent = folders[at % len(folders)]
            rel = f"{parent}/{name}" if parent else name
            full = os.path.join(root, *rel.split("/"))
            if os.path.lexists(full) or os.path.lexists(full + ext):
                continue
            if kind == 0:
                os.makedirs(full)
                folders.append(rel)
            elif kind == 1:
                target = folders[(at * 7) % len(folders)]
                os.symlink(os.path.join(root, *target.split("/")) if target else root, full)
            elif kind == 2:
                ignore = os.path.join(os.path.dirname(full), scanner.IGNORE)
                if not os.path.lexists(ignore):
                    open(ignore, "w").close()
            else:
                with open(full + ext, "wb") as f:
                    f.write(b"x")
        assert empty_root(root, skip) is (walked(root, skip) == [])


def test_a_folder_that_cant_be_read_is_listed_as_such(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    real = os.scandir

    def scandir(path):
        if str(path).endswith("a"):
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    found = list(listing(str(tmp_path), ()))
    assert found[-1] == Listed("a", unreadable=True)
    assert not holds_nothing(found)
