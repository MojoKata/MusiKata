"""Every file the scan doesn't skip, and its fingerprints (src/musikata_core/scanner.py; R20.15,
R2.2, R2.3.1, A2.2, A8.12): the walk yields songs and every other file, skipping MusiKata's and
sync's own by name; each file that isn't a song is kept in the index by its whole hash, hashed once
on the workers and again only when it changes; each song by its non-sound fingerprint, which
changes when anything outside its audio does and never when nothing does.

Why: sync carries every file under the folder (R20.15), a cover, a booklet or a cue sheet as much
as a song, so the scan has to see them; and the song record (A8.12) tells a change outside
MusiKata's fields from none by the fingerprint, so one that moved with the audio, or stood still
when a tag changed, would send a whole library again or lose an edit (testing.md, "Shapes":
`scanner`)."""

import hashlib
import io
import logging
import os
import shutil
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import mutagen
import mutagen.id3
import mutagen.mp4
import pytest
from fakes import wav
from hypothesis import given
from hypothesis import strategies as st

from musikata_core import db, scanner, tags, workers

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402


def _touch(path, data=b"x"):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _walked(root, **kw):
    return [(s.path, s.song) for s in scanner.walk(str(root), **kw)]


def sha(data):
    return hashlib.sha256(data).hexdigest()


# ---------- the walk: every file (R20.15, R2.2, R2.3.1)


SONGS = ("a.mp3", "b.FLAC", "c.m4a", "d.ogg", "e.oga", "f.opus", "g.wav", "h.aif", "i.AIFF")
OTHERS = ("cover.jpg", "Back.PNG", "folder.webp", "album.cue", "list.m3u8", "old.m3u",
          "lyrics.lrc", "booklet.pdf", "rip.log", "notes.txt", "README", "track.wma",
          "video.mkv")  # fmt: skip


def test_the_walk_yields_every_kind_r2_2_reads_as_a_song_and_every_other_file_as_not():
    """R2.2's kinds in any case of extension are songs; a cover, cue sheet, playlist, lyrics,
    booklet, a rip's log, a file with no extension and a kind MusiKata doesn't play are files
    sync carries all the same (R20.15); the side lists the scan keeps still get theirs."""
    import tempfile

    with tempfile.TemporaryDirectory() as root:
        for name in (*SONGS, *OTHERS):
            _touch(os.path.join(root, "Album", name), name.encode())
        images, cues, lists = {}, {}, {}
        found = scanner.walk(root, images=images, cues=cues, lists=lists)
        by_path = {s.path: s for s in found}
    assert {p for p, s in by_path.items() if s.song} == {f"Album/{n}" for n in SONGS}
    assert {p for p, s in by_path.items() if not s.song} == {f"Album/{n}" for n in OTHERS}
    assert by_path["Album/README"].size == len(b"README")
    assert sorted(i.name for i in images["Album"]) == ["Back.PNG", "cover.jpg", "folder.webp"]
    assert [c.name for c in cues["Album"]] == ["album.cue"]
    assert sorted(f.name for f in lists["Album"]) == ["list.m3u8", "old.m3u"]


def test_the_walk_yields_its_files_in_order_folder_by_folder_with_no_side_lists_kept(tmp_path):
    for p in ("b/2.flac", "a/z.txt", "a/1.mp3", "a/album.cue", "a/list.m3u8", "top.jpg"):
        _touch(tmp_path / p)
    assert _walked(tmp_path) == [("a/1.mp3", True), ("a/album.cue", False),
                                 ("a/list.m3u8", False), ("a/z.txt", False), ("b/2.flac", True),
                                 ("top.jpg", False)]  # fmt: skip


def test_a_folder_of_musikatas_or_syncs_own_is_outside_the_library(tmp_path):
    for p in ("lost+found/x", "A/lost+found/x", "A/b.musikata-sync/x", "A/c.musikata-tmp/x"):
        _touch(tmp_path / p)
    root = str(tmp_path)
    assert scanner.outside(root, "lost+found") and scanner.outside(root, "A/b.musikata-sync")
    assert scanner.outside(root, "A/c.musikata-tmp")
    assert not scanner.outside(root, "A/lost+found")


@pytest.mark.parametrize(
    "name, folder, own",
    [
        (".musikata", "", True),
        ("lost+found", "", True),
        (".song.flac.musikata-sync", "A", True),  # a transfer's waiting file (A8.14)
        ("song.flac.musikata-sync", "A", True),  # by its name, hidden or not
        (".song.flac.musikata-tmp", "A", True),  # a safe write's copy (A3.4)
        ("song.flac.musikata-tmp", "", True),
        (".musikata", "A", False),  # another root's, copied in: hidden, but not the root's own
        ("lost+found", "A", False),  # a folder of that name below the drive's top
        ("Lost+Found", "", False),
        ("song.musikata-sync.flac", "A", False),
        ("musikata-sync", "A", False),
        (".musikataignore", "", False),  # hidden, and its folder skipped: R2.3.1's, not sync's
        ("song.flac", "", False),
    ],
)
def test_musikatas_and_syncs_own_files_by_their_names(name, folder, own):
    assert scanner.own(name, folder) is own


def test_syncs_own_files_are_skipped_by_name_where_the_system_hides_nothing(tmp_path, monkeypatch):
    """Windows hides by an attribute, not a leading dot (R2.3.1): the waiting files, the safe
    writes' copies, the root's .musikata and its lost+found are passed by by their names alone,
    so a dot that hides nothing never lets them into the library or a sync."""
    for p in ("A/.1.flac.musikata-sync", "A/2.flac.musikata-sync", "A/.3.mp3.musikata-tmp",
              ".musikata/sync/log/x/1.json", ".musikata/root.json", "lost+found/#1234",
              "A/lost+found/kept.txt", "A/song.flac", ".DS_Store"):  # fmt: skip
        _touch(tmp_path / p)
    monkeypatch.setattr(scanner, "_hidden", lambda entry: False)
    assert _walked(tmp_path) == [(".DS_Store", False), ("A/lost+found/kept.txt", False),
                                 ("A/song.flac", True)]  # fmt: skip
    listed = list(scanner.listing(str(tmp_path), ()))
    assert not scanner.holds_nothing(listed)
    os.remove(tmp_path / ".DS_Store")
    shutil.rmtree(tmp_path / "A" / "lost+found")
    os.remove(tmp_path / "A" / "song.flac")
    assert _walked(tmp_path) == [] and scanner.holds_nothing(scanner.listing(str(tmp_path), ()))


def test_windows_hidden_files_and_folders_are_skipped_by_the_walk_and_the_empty_rule(
    tmp_path, monkeypatch
):
    """R2.3.1 on Windows, faked: `desktop.ini` and `Thumbs.db` as Windows hides them, and a
    folder hidden by its attribute with a song in it, are passed by, as `holds_nothing` passes
    them by; the same names unhidden are files like any."""
    for p in ("A/desktop.ini", "A/Thumbs.db", "A/cover.jpg", "Stash/song.flac"):
        _touch(tmp_path / p)
    hidden = {os.stat(tmp_path / p).st_ino for p in ("A/desktop.ini", "A/Thumbs.db", "Stash")}
    monkeypatch.setattr(scanner, "_hidden_attribute", lambda st: st.st_ino in hidden)
    assert _walked(tmp_path) == [("A/cover.jpg", False)]
    os.remove(tmp_path / "A" / "cover.jpg")
    assert _walked(tmp_path) == [] and scanner.holds_nothing(scanner.listing(str(tmp_path), ()))
    monkeypatch.setattr(scanner, "_hidden_attribute", lambda st: False)
    assert [p for p, _ in _walked(tmp_path)] == ["A/Thumbs.db", "A/desktop.ini", "Stash/song.flac"]


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform.startswith("win"), reason="links")
def test_a_link_to_a_file_is_the_file_and_one_leading_nowhere_is_a_folder_out_of_reach(
    tmp_path, caplog
):
    """R2.3.2, R2.10: a link to a file is walked as the file it leads to, with its size; one that
    leads nowhere, by any name but a song's, is a linked folder that can't be reached (its rows
    kept), and one by a song's name a file that can't be read; neither is yielded."""
    music, elsewhere = tmp_path / "Music", tmp_path / "Elsewhere"
    _touch(elsewhere / "scan.pdf", b"twelve bytes")
    _touch(music / "A" / "song.flac")
    os.symlink(elsewhere / "scan.pdf", music / "A" / "booklet.pdf")
    os.symlink(tmp_path / "gone", music / "A" / "Archive")
    os.symlink(tmp_path / "gone.flac", music / "A" / "lost.flac")
    tree = scanner.Tree()
    caplog.set_level(logging.WARNING)
    found = {s.path: s for s in scanner.walk(str(music), tree=tree)}
    assert sorted(found) == ["A/booklet.pdf", "A/song.flac"]
    assert found["A/booklet.pdf"].size == len(b"twelve bytes") and not found["A/booklet.pdf"].song
    assert tree.unreachable == {"A/Archive"}
    assert "couldn't read A/lost.flac" in caplog.text


def test_a_file_that_turns_into_a_folder_and_back(tmp_path):
    """A path that was a file and is now a folder: the walk yields what the folder holds, and
    the index loses the file's row (R20.15: the scan's difference sees a file gone and new ones)."""
    music = tmp_path / "Music"
    _touch(music / "Extras", b"a file")
    wav(music / "Album" / "1.wav", 1)
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)
    assert _files(index) == {"Extras": sha(b"a file")}
    os.remove(music / "Extras")
    _touch(music / "Extras" / "notes.txt", b"notes")
    os.remove(music / "Album" / "1.wav")
    wav(music / "Album" / "1.wav" / "2.wav", 2)  # a song's path a folder now
    res = _scan(music, index, hold=False)
    assert _files(index) == {"Extras/notes.txt": sha(b"notes")}
    assert _songs(index) == ["Album/1.wav/2.wav"] and (res.added, res.removed) == (1, 1)
    shutil.rmtree(music / "Extras")
    _touch(music / "Extras", b"a file again")
    _scan(music, index)
    assert _files(index) == {"Extras": sha(b"a file again")}
    index.close()


# ---------- the index: every other file by its whole hash, once


def _scan(music, index, scope=None, pool=None, **kw):
    if pool is not None:
        return scanner.scan(str(music), index, pool, scope=scope, **kw)
    with ThreadPoolExecutor(1) as one:
        return scanner.scan(str(music), index, one, scope=scope, **kw)


def _files(index):
    return dict(index.read().execute("SELECT path, sha256 FROM file").fetchall())


def _songs(index):
    return sorted(p for (p,) in index.read().execute("SELECT path FROM song"))


class Recording(ThreadPoolExecutor):
    """A pool that notes each job it is given, by name and count."""

    def __init__(self):
        super().__init__(2)
        self.jobs = []

    def map(self, fn, *iterables, **kw):
        lists = [list(i) for i in iterables]
        self.jobs.append((fn.__name__, len(lists[0])))
        return super().map(fn, *lists, **kw)


@pytest.fixture
def lib(tmp_path):
    music = tmp_path / "Music"
    music.mkdir()
    index = db.Index(str(tmp_path / "musikata.db"))
    yield music, index
    index.close()


def test_every_other_file_is_hashed_whole_on_the_workers_once_and_again_when_it_changes(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    _touch(music / "A" / "cover.jpg", b"cover")
    _touch(music / "A" / "booklet.pdf", b"booklet")
    _touch(music / "notes.txt", b"")
    with Recording() as pool:
        first = _scan(music, index, pool=pool)
        assert ("hash_one", 3) in pool.jobs
        pool.jobs.clear()
        second = _scan(music, index, pool=pool)
        assert not any(name == "hash_one" for name, _ in pool.jobs)  # unchanged: one stat each
        _touch(music / "A" / "cover.jpg", b"a new cover")
        os.remove(music / "A" / "booklet.pdf")
        third = _scan(music, index, pool=pool)
        assert ("hash_one", 1) in pool.jobs
    assert (first.hashed, second.hashed, third.hashed) == (3, 0, 1)
    assert _files(index) == {"A/cover.jpg": sha(b"a new cover"), "notes.txt": sha(b"")}
    assert _songs(index) == ["A/1.wav"]  # a song is never a file's row, nor a file a song's


def test_a_file_that_cant_be_hashed_has_no_hash_and_is_hashed_again_by_every_scan(lib, caplog):
    """As a song that couldn't be read (R2.3): what stopped it is often fixed outside the file."""
    music, index = lib
    _touch(music / "locked.pdf", b"locked")
    real = scanner.whole_hash
    with mock.patch.object(scanner, "whole_hash", side_effect=PermissionError(13, "denied")):
        caplog.set_level(logging.WARNING)
        first = _scan(music, index)
    assert _files(index) == {"locked.pdf": None} and "denied" in caplog.text
    with mock.patch.object(scanner, "whole_hash", wraps=real):
        second = _scan(music, index)
    assert (first.hashed, second.hashed) == (1, 1)
    assert _files(index) == {"locked.pdf": sha(b"locked")}


def test_a_hash_job_says_why_a_file_couldnt_be_read(tmp_path):
    gone = scanner.hash_one(str(tmp_path), scanner.Seen("gone.pdf", 1, 1, False))
    assert gone.sha256 is None and gone.error
    _touch(tmp_path / "x.pdf", b"x" * 3_000_000)
    whole = scanner.hash_one(str(tmp_path), scanner.Seen("x.pdf", 3_000_000, 1, False))
    assert whole == scanner.Hashed(whole.seen, sha(b"x" * 3_000_000))


def test_a_partial_scan_hashes_its_folders_files_and_leaves_the_rest(lib):
    music, index = lib
    for p in ("A/cover.jpg", "A/Sub/scan.pdf", "B/cover.jpg"):
        _touch(music / p, p.encode())
    known = _scan(music, index).folders
    _touch(music / "A" / "cover.jpg", b"new A")
    _touch(music / "A" / "Sub" / "scan.pdf", b"new Sub")  # a known folder, not named
    _touch(music / "B" / "cover.jpg", b"new B")
    _touch(music / "A" / "New" / "back.png", b"back")
    res = _scan(music, index, scanner.Scope(frozenset({"A"}), known))
    assert res.hashed == 2
    assert _files(index) == {
        "A/cover.jpg": sha(b"new A"), "A/New/back.png": sha(b"back"),
        "A/Sub/scan.pdf": sha(b"A/Sub/scan.pdf"), "B/cover.jpg": sha(b"B/cover.jpg"),
    }  # fmt: skip
    os.remove(music / "A" / "cover.jpg")
    os.remove(music / "B" / "cover.jpg")
    _scan(music, index, scanner.Scope(frozenset({"A"}), known))
    assert set(_files(index)) == {"A/New/back.png", "A/Sub/scan.pdf", "B/cover.jpg"}


def test_files_gone_stay_while_the_songs_gone_wait_on_the_users_answer(lib):
    """R2.10.1: a share half mounted looks the same as files deleted; while the songs' removal
    waits on the user, the other files gone keep their rows too, and go with the next scan once
    nothing waits."""
    music, index = lib
    for i in range(30):
        wav(music / "A" / f"{i}.wav", i)
    _touch(music / "A" / "cover.jpg")
    _touch(music / "B" / "cover.jpg")
    _scan(music, index)
    shutil.rmtree(music / "A")
    held = _scan(music, index)
    assert len(held.held) == 30 and set(_files(index)) == {"A/cover.jpg", "B/cover.jpg"}
    scanner.remove(str(music), index, held.held)  # the user said Remove
    _scan(music, index)
    assert set(_files(index)) == {"B/cover.jpg"}


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform.startswith("win"), reason="links")
def test_files_beneath_a_link_that_leads_nowhere_keep_their_rows(tmp_path):
    music, usb = tmp_path / "Music", tmp_path / "usb"
    _touch(usb / "Archive" / "booklet.pdf")
    _touch(music / "notes.txt")
    os.symlink(usb / "Archive", music / "Archive")
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)
    shutil.move(usb, tmp_path / "unplugged")
    res = _scan(music, index)
    assert res.unreachable == {"Archive"}
    assert set(_files(index)) == {"Archive/booklet.pdf", "notes.txt"}
    index.close()


def test_a_root_that_isnt_there_keeps_every_files_row(lib):
    music, index = lib
    _touch(music / "cover.jpg")
    _scan(music, index)
    shutil.rmtree(music)
    assert _scan(music, index).missing and set(_files(index)) == {"cover.jpg"}


def test_a_folder_ignored_takes_its_files_rows_with_its_songs(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    _touch(music / "A" / "cover.jpg")
    _touch(music / "AB" / "cover.jpg")
    _scan(music, index)
    scanner.ignore(str(music), "A")
    assert scanner.forget(index, "A") == 1
    assert set(_files(index)) == {"AB/cover.jpg"} and _songs(index) == []


def test_syncs_waiting_files_and_safe_writes_copies_never_get_a_row(lib):
    music, index = lib
    _touch(music / "A" / ".song.flac.musikata-sync", b"half a song")
    _touch(music / "A" / ".song.flac.musikata-tmp", b"a copy being written")
    _touch(music / "A" / "cover.jpg")
    _scan(music, index)
    assert set(_files(index)) == {"A/cover.jpg"}


# ---------- the non-sound fingerprint (A8.12)


def _mp3(head=b"", body=b"\xff\xfb" + b"\x11" * 1000, v1=True):
    v2 = b"ID3\x04\x00\x00" + bytes([0, 0, 0, len(head)]) + head
    return v2 + body + (b"TAG" + b"\0" * 125 if v1 else b""), len(v2), len(v2) + len(body)


def test_a_song_whose_tags_cant_be_read_is_fingerprinted_by_its_bytes_outside_the_audio(tmp_path):
    data, start, end = _mp3(b"TIT2 one")
    path = tmp_path / "a.mp3"
    path.write_bytes(data)
    expected = sha(start.to_bytes(8, "little") + data[:start] + data[end:])
    assert scanner.raw_nonsound(str(path), "mp3") == expected
    assert scanner.nonsound(str(path), "mp3") == expected  # Mutagen finds no MP3 in it
    assert scanner.hashes(str(path), "mp3") == (scanner.audio_hash(str(path), "mp3"), expected)


def test_the_raw_fingerprint_changes_with_a_tag_and_never_with_the_audio_alone(tmp_path):
    a, b, c, d = (tmp_path / f"{n}.mp3" for n in "abcd")
    a.write_bytes(_mp3(b"TIT2 one")[0])
    b.write_bytes(_mp3(b"TIT2 two")[0])  # a tag changed
    c.write_bytes(_mp3(b"TIT2 one", body=b"\xff\xfb" + b"\x22" * 1000)[0])  # other audio
    d.write_bytes(_mp3(b"TIT2 one")[0])  # a copy
    printed = {p.name: scanner.raw_nonsound(str(p), "mp3") for p in (a, b, c, d)}
    assert printed["a.mp3"] == printed["c.mp3"] == printed["d.mp3"] != printed["b.mp3"]
    heard = {p.name: scanner.audio_hash(str(p), "mp3") for p in (a, b, c)}
    assert heard["a.mp3"] == heard["b.mp3"] != heard["c.mp3"]


def test_a_block_moved_from_the_files_start_to_its_end_changes_the_raw_fingerprint(tmp_path):
    """The bytes before the audio and after it are one string but for their count: a tag moved
    from the front to the back is a change outside the audio, though its bytes are the same."""
    body = b"\xff\xfb" + b"\x11" * 1000
    front = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 0]) + body + b"TAG" + b"\0" * 125
    v2 = b"ID3\x04\x00\x00" + bytes([0, 0, 0, 3]) + b"TAG"
    back = v2 + body + b"\0" * 125
    (tmp_path / "front.mp3").write_bytes(front)
    (tmp_path / "back.mp3").write_bytes(back)
    assert scanner.raw_nonsound(str(tmp_path / "front.mp3"), "mp3") != scanner.raw_nonsound(
        str(tmp_path / "back.mp3"), "mp3"
    )


KINDS = ("mp3", "flac", "aac", "alac", "m4a", "wav", "aiff", "vorbis", "opus", "other")


@given(st.binary(max_size=300), st.sampled_from(KINDS), st.integers(0, 299), st.integers(0, 255))
def test_the_raw_fingerprint_reads_exactly_the_bytes_outside_the_audio_of_any_file(
    data, kind, at, value
):
    """Property: over any bytes read as any kind, a byte changed inside the audio's range leaves
    the fingerprint as it was, and one changed outside it changes it (when the change doesn't
    move the range itself), read a few bytes at a time as a large file is."""
    import tempfile

    if not data:
        data = b"\0"
    at %= len(data)
    changed = data[:at] + bytes([value]) + data[at + 1 :]
    with tempfile.TemporaryDirectory() as d, mock.patch.object(scanner, "CHUNK", 7):
        paths = []
        for name, content in (("a", data), ("b", changed)):
            paths.append(os.path.join(d, name))
            with open(paths[-1], "wb") as f:
                f.write(content)
        ranges = []
        for content in (data, changed):
            ranges.append(scanner.audio_range(io.BytesIO(content), len(content), kind))
        printed = [scanner.raw_nonsound(p, kind) for p in paths]
    if ranges[0] != ranges[1]:
        return
    start, end = ranges[0]
    outside = (at < start or at >= end) and data[at] != value
    assert (printed[0] != printed[1]) is outside


def test_a_file_shorter_than_it_was_when_looked_at_is_read_to_its_end():
    assert list(scanner._chunks(io.BytesIO(b"abc"), 1, 10)) == [b"bc"]


def test_the_whole_hash_is_the_files_sha256():
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "x")
        with open(path, "wb") as f:
            f.write(b"booklet" * 1000)
        assert scanner.whole_hash(path) == sha(b"booklet" * 1000)


def test_a_wav_keeps_its_fingerprint_until_another_programs_frame_changes(tmp_path):
    wav(tmp_path / "a.wav", 1, "Signal Fires")
    shutil.copy(tmp_path / "a.wav", tmp_path / "b.wav")
    before = scanner.nonsound(str(tmp_path / "a.wav"), "wav")
    assert scanner.nonsound(str(tmp_path / "b.wav"), "wav") == before
    assert scanner.nonsound(str(tmp_path / "a.wav"), "wav") == before  # read again: the same
    f = mutagen.File(str(tmp_path / "b.wav"))
    f.tags.add(mutagen.id3.TIT2(encoding=3, text="Glass Harbor"))  # MusiKata's field
    f.save()
    assert scanner.nonsound(str(tmp_path / "b.wav"), "wav") == before
    f.tags.add(mutagen.id3.TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text="-3.1 dB"))
    f.save()
    assert scanner.nonsound(str(tmp_path / "b.wav"), "wav") != before
    assert scanner.audio_hash(str(tmp_path / "b.wav"), "wav") == scanner.audio_hash(
        str(tmp_path / "a.wav"), "wav"
    )


@pytest.fixture(scope="module")
def audio(tmp_path_factory):
    d = tmp_path_factory.mktemp("audio")
    out = {}
    for kind, (ext, *_rest) in demo.KINDS.items():
        out[kind] = str(d / f"{kind}.{ext}")
        demo.encode(out[kind], kind, 1.0, 330)
    return out


def _other_frame(path, key="REPLAYGAIN_TRACK_GAIN", value="-3.10 dB"):
    """A frame that isn't MusiKata's, set as another program sets it (ReplayGain, by default)."""
    f = mutagen.File(path)
    if f.tags is None:
        f.add_tags()
    if isinstance(f.tags, mutagen.id3.ID3):
        f.tags.add(mutagen.id3.TXXX(encoding=3, desc=key, text=value))
    elif isinstance(f.tags, mutagen.mp4.MP4Tags):
        f.tags[f"----:com.apple.iTunes:{key.lower()}"] = [mutagen.mp4.MP4FreeForm(value.encode())]
    else:
        f.tags[key] = [value]
    f.save()


def _own_by_another(path):
    """A field of MusiKata's (the title) set by another program, in its own way (ID3 in UTF-16)."""
    f = mutagen.File(path)
    if f.tags is None:
        f.add_tags()
    if isinstance(f.tags, mutagen.id3.ID3):
        f.tags.add(mutagen.id3.TIT2(encoding=1, text="By Another"))
    elif isinstance(f.tags, mutagen.mp4.MP4Tags):
        f.tags["\xa9nam"] = ["By Another"]
    else:
        f.tags["TITLE"] = ["By Another"]
    f.save()


def _padded(path):
    """The tags rewritten as they were, with more padding (in Ogg within its pages, as
    `_saved`)."""
    f = mutagen.File(path)
    if f.tags is None:
        f.add_tags()
    f.save(padding=lambda info: 64 if path.endswith((".ogg", ".opus")) else 50_000)


def _saved(path, kind):
    """MusiKata's save of its fields: text, genres, a rating where the file holds one, lyrics,
    and a cover, growing the tag block (in Ogg within its pages: a page more moves the audio's
    bytes, which a safe write refuses, A3.4)."""
    small = kind in ("vorbis", "opus")
    cover = tags.Picture(
        3, "image/png", b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * (1 if small else 80)
    )
    changes = {"title": "Signal Fires", "genres": ["Ambient"], "lyrics": "la la",
               "comment": "x" * (200 if small else 3000), "cover": cover}  # fmt: skip
    if kind not in ("wav", "aiff"):
        changes["rating"] = 4
    tags.save(path, changes, audio_hash=scanner.audio_hash)


@pytest.mark.slow
@pytest.mark.parametrize("kind", list(demo.KINDS))
def test_each_kinds_fingerprint_leaves_musikatas_fields_out(audio, tmp_path, kind):
    """A8.12, per kind of R2.2 (decision 1 of Dec 12): the fingerprint covers what MusiKata
    doesn't manage. The file carries another program's frame from the start (an encoder's
    setting), so each row changes a file that has others."""
    ext = os.path.splitext(audio[kind])[1]
    path = lambda n: str(tmp_path / f"{n}{ext}")  # noqa: E731
    shutil.copyfile(audio[kind], path("base"))
    _other_frame(path("base"), "ENCODER_SETTINGS", "-q 5")
    before = scanner.hashes(path("base"), kind)
    rows = {
        "MusiKata's fields saved by MusiKata, the tag block grown": (_saved, "same", "same"),
        "a field of MusiKata's set by another program": (_own_by_another, "same", "same"),
        "only the padding changed": (_padded, "same", "same"),
        "another program's frame added (ReplayGain)": (_other_frame, "differs", "same"),
        "another program's frame changed": (
            lambda p: _other_frame(p, "ENCODER_SETTINGS", "-q 9"), "differs", "same"),
        "a frame MusiKata doesn't know": (
            lambda p: _other_frame(p, "X_UNKNOWN", "1"), "differs", "same"),
    }  # fmt: skip
    for i, (row, (change, printed, heard)) in enumerate(rows.items()):
        shutil.copyfile(path("base"), path(i))
        change(path(i)) if change is not _saved else _saved(path(i), kind)
        audio_hash, fingerprint = scanner.hashes(path(i), kind)
        assert (fingerprint == before[1]) is (printed == "same"), row
        assert (audio_hash == before[0]) is (heard == "same"), row
        assert scanner.nonsound(path(i), kind) == fingerprint  # read again: the same
    # the audio changed: its hash tells, whatever the fingerprint says (FLAC's STREAMINFO and
    # MP4's sample tables describe the audio from outside it, so theirs differs too)
    demo.encode(path("other"), kind, 1.0, 440)
    _other_frame(path("other"), "ENCODER_SETTINGS", "-q 5")
    heard_other, printed_other = scanner.hashes(path("other"), kind)
    assert heard_other != before[0]
    assert (printed_other != before[1]) is (kind in ("flac", "aac", "alac"))
    read = scanner.read_one(str(tmp_path), scanner.Seen(os.path.basename(path("base")), 1, 1))
    assert (read.audio_hash, read.nonsound) == before  # the scan's read: the same, one opening


def test_mp3s_own_tags_id3v1_apev2_and_versions_are_read_for_the_fingerprint(tmp_path):
    """An MP3: an ID3v1 tag (MusiKata keeps it in step) is left out, an APEv2 tag's items
    (mp3gain's ReplayGain) are another program's, and a save converting ID3v2.3 to ID3v2.4 keeps
    another program's frames as they read."""
    import mutagen.apev2

    body = bytes(_mpeg_frames())
    path = tmp_path / "a.mp3"
    path.write_bytes(body)
    t = mutagen.id3.ID3()
    t.add(mutagen.id3.TXXX(encoding=0, desc="Other Program", text=["a", "b"]))
    t.add(mutagen.id3.TIT2(encoding=0, text="One"))
    t.save(str(path), v2_version=3, v1=0)
    first = scanner.nonsound(str(path), "mp3")
    assert first != scanner.raw_nonsound(str(path), "mp3")  # read as a song
    tags.save(str(path), {"title": "Two"}, audio_hash=scanner.audio_hash)  # as ID3v2.4
    assert mutagen.id3.ID3(str(path)).version[1] == 4
    assert scanner.nonsound(str(path), "mp3") == first
    with open(path, "ab") as f:
        f.write(b"TAG" + b"Three".ljust(30, b"\0") + b"\0" * 95)  # an ID3v1 tag
    assert scanner.nonsound(str(path), "mp3") == first
    ape = mutagen.apev2.APEv2()
    ape["REPLAYGAIN_TRACK_GAIN"] = "-6.1 dB"
    ape.save(str(path))
    assert scanner.nonsound(str(path), "mp3") != first


def _mpeg_frames(n=20):
    """`n` silent MPEG-1 Layer III frames (128 kb/s, 44.1 kHz), which Mutagen reads as an MP3."""
    frame = b"\xff\xfb\x90\x64" + b"\0" * 413
    return frame * n


def test_a_wavs_info_items_but_musikatas_are_others(tmp_path):
    """A WAV's RIFF INFO: MusiKata's items (its title, INAM) left out, another's (ISFT) in."""
    wav(tmp_path / "a.wav", 1)
    data = (tmp_path / "a.wav").read_bytes()

    def with_info(items):
        body = b"INFO" + b"".join(k + len(v).to_bytes(4, "little") + v + b"\0" * (len(v) & 1)
                                  for k, v in items)  # fmt: skip
        chunk = b"LIST" + len(body).to_bytes(4, "little") + body
        out = data[:4] + (len(data) - 8 + len(chunk)).to_bytes(4, "little") + data[8:] + chunk
        path = tmp_path / f"{len(items)}-{items[0][1][:3].decode()}.wav"
        path.write_bytes(out)
        return scanner.nonsound(str(path), "wav")

    plain = with_info([(b"ISFT", b"Lavf\0")])
    assert with_info([(b"ISFT", b"Lavf\0"), (b"INAM", b"One\0")]) == plain
    assert with_info([(b"ISFT", b"Other\0")]) != plain


# ---------- the fingerprint in the index


def test_a_scan_keeps_each_songs_fingerprint_and_one_musikata_wrote_is_worked_out_again(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1, "Signal Fires")
    wav(music / "A" / "2.wav", 2, "Glass Harbor")
    with Recording() as pool:
        first = _scan(music, index, pool=pool)
        assert not any(name == "fingerprint_one" for name, _ in pool.jobs)  # read with its tags
    printed = dict(index.read().execute("SELECT path, nonsound FROM song").fetchall())
    assert printed["A/1.wav"] == scanner.nonsound(str(music / "A" / "1.wav"), "wav")
    # the two differ only in MusiKata's fields and their audio: one fingerprint (A8.12)
    assert first.fingerprinted == 0 and len(set(printed.values())) == 1
    path = str(music / "A" / "1.wav")
    written = tags.save(path, {"title": "Retitled"}, audio_hash=scanner.audio_hash)
    index.write(lambda c: scanner.wrote(c, str(music), [written])).result()
    row = index.read().execute("SELECT nonsound FROM song WHERE path = 'A/1.wav'").fetchone()
    assert row == (None,)  # the write may have changed it (a save's others), not read back
    with Recording() as pool:
        again = _scan(music, index, pool=pool)
        assert ("fingerprint_one", 1) in pool.jobs and again.changed == 0
    row = index.read().execute("SELECT nonsound FROM song WHERE path = 'A/1.wav'").fetchone()
    assert row == (scanner.nonsound(path, "wav"),) and row[0] == printed["A/1.wav"]


def test_a_partial_scan_works_out_only_its_own_songs_fingerprints(lib):
    music, index = lib
    wav(music / "A" / "1.wav", 1)
    wav(music / "B" / "2.wav", 2)
    known = _scan(music, index).folders
    index.write(lambda c: c.execute("UPDATE song SET nonsound = NULL")).result()
    res = _scan(music, index, scanner.Scope(frozenset({"A"}), known))
    assert res.fingerprinted == 1
    rows = dict(index.read().execute("SELECT path, nonsound FROM song").fetchall())
    assert rows["A/1.wav"] and rows["B/2.wav"] is None


def test_a_fingerprint_worked_out_is_kept_only_while_the_songs_row_is_as_it_was(lib, monkeypatch):
    """The file changed between its fingerprint and the write (a save meanwhile): its row isn't
    given a fingerprint of other bytes; the next scan reads it again."""
    music, index = lib
    wav(music / "1.wav", 1)
    _scan(music, index)
    index.write(lambda c: c.execute("UPDATE song SET nonsound = NULL, size = 1")).result()
    with ThreadPoolExecutor(1) as pool:
        seen = list(scanner.walk(str(music)))
        assert scanner.fingerprint(str(music), index, pool, seen) == 0
    assert index.read().execute("SELECT nonsound FROM song").fetchone() == (None,)


def test_a_song_that_couldnt_be_read_has_no_fingerprint_and_none_is_worked_out_for_it(lib):
    music, index = lib
    _touch(music / "Broken.flac", b"fLaC" + b"\xff" * 30)
    with Recording() as pool:
        res = _scan(music, index, pool=pool)
        assert not any(name == "fingerprint_one" for name, _ in pool.jobs)
    assert res.unreadable == 1 and res.fingerprinted == 0
    assert index.read().execute("SELECT nonsound FROM song").fetchone() == (None,)


def test_a_fingerprint_job_on_a_file_gone_gives_none_and_says_so(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    assert scanner.fingerprint_one(str(tmp_path), "gone.flac", "flac") is None
    assert "gone.flac" in caplog.text


def test_a_misnamed_file_keeps_the_fingerprint_its_real_kind_gives(tmp_path):
    """R2.8's Wrong extension: a WAV named .mp3 is kept to rename, with its audio hash and its
    fingerprint as a WAV's, so a rename outside MusiKata changes neither."""
    wav(tmp_path / "Signal Fires.mp3", 3, "Signal Fires")
    st_ = os.stat(tmp_path / "Signal Fires.mp3")
    r = scanner.read_one(str(tmp_path), scanner.Seen("Signal Fires.mp3", st_.st_size, 1))
    assert r.nonsound == scanner.nonsound(str(tmp_path / "Signal Fires.mp3"), "wav")
    with mock.patch.object(scanner, "hashes", side_effect=OSError("x")):
        r = scanner.read_one(str(tmp_path), scanner.Seen("Signal Fires.mp3", st_.st_size, 1))
    assert r.audio_hash is None and r.nonsound is None


def test_a_take_over_keeps_the_copys_fingerprint(lib):
    """A move by copying, then removing (A2.4): the song keeps its row, with the copy's
    fingerprint as with every other value of the copy's."""
    music, index = lib
    wav(music / "A" / "1.wav", 1, "Signal Fires")
    known = _scan(music, index).folders
    shutil.copy(music / "A" / "1.wav", music / "B.wav")
    res = _scan(music, index, scanner.Scope(frozenset({""}), known))
    os.remove(music / "A" / "1.wav")
    _scan(music, index, scanner.Scope(frozenset({"A"}), known), copied=res.copied)
    rows = index.read().execute("SELECT path, nonsound FROM song").fetchall()
    assert rows == [("B.wav", scanner.nonsound(str(music / "B.wav"), "wav"))]


@pytest.mark.slow
def test_the_files_are_hashed_on_the_worker_processes(lib):
    music, index = lib
    _touch(music / "cover.jpg", b"cover")
    wav(music / "1.wav", 1)
    with workers.pool(2) as pool:
        res = scanner.scan(str(music), index, pool)
    assert res.hashed == 1 and _files(index) == {"cover.jpg": sha(b"cover")}


def test_an_index_from_before_it_kept_fingerprints_has_each_worked_out_by_the_next_scan(tmp_path):
    """db's version 21 over an index of version 20: its songs aren't read again, but each gets
    its fingerprint, and every other file its row."""
    music = tmp_path / "Music"
    wav(music / "1.wav", 1)
    _touch(music / "cover.jpg", b"cover")
    index = db.Index(str(tmp_path / "musikata.db"))
    _scan(music, index)

    def as_before(c: sqlite3.Connection) -> None:
        c.execute("UPDATE song SET nonsound = NULL")
        c.execute("DELETE FROM file")

    index.write(as_before).result()
    res = _scan(music, index)
    assert (res.changed, res.fingerprinted, res.hashed) == (0, 1, 1)
    assert _files(index) == {"cover.jpg": sha(b"cover")}
    index.close()


# ---------- the parts outside the tags and the audio, of files cut short or oddly made


def atom(name, body=b"", long=False):
    """An MP4 atom; `long`, its size in 64 bits."""
    if long:
        return (1).to_bytes(4, "big") + name + (16 + len(body)).to_bytes(8, "big") + body
    return (8 + len(body)).to_bytes(4, "big") + name + body


def parts(data, kind):
    return scanner.outside_parts(io.BytesIO(data), len(data), kind)


FLAC_INFO = b"\x00\x00\x00\x02ab"


@pytest.mark.parametrize(
    ("kind", "data", "found"),
    [
        ("mp3", b"anything", []),  # its tags and its audio are all of it
        ("flac", b"not a FLAC", None),
        ("flac", b"fLaC" + FLAC_INFO, [b"\x00ab"]),  # no block says it is the last
        ("flac", b"fLaC" + FLAC_INFO + b"\x84\x00\x00\x01x" + b"audio", [b"\x00ab"]),
        ("flac", b"fLaC\x00\x00\x00\x09ab", None),  # cut short in a block
        ("opus", b"not an Ogg page at all", None),
        ("opus", b"", []),
        ("aac", atom(b"ftyp", b"M4A ", long=True), [b"ftypM4A "]),
        ("aac", atom(b"ftyp", b"M4A ") + b"\x00\x00\x00\x00mdat" + b"audio", [b"ftypM4A "]),
        ("aac", atom(b"ftyp", b"M4A ") + b"\x00\x00\x00\x00free" + b"x", [b"ftypM4A "]),
        ("aac", atom(b"moov", b"\x00\x00\x00\x00trak"), None),  # to the end, but not at the top
        ("aac", b"\x00\x00\x00\x63ftypM4A ", None),  # an atom past the file's end
        ("aac", b"\x00\x00\x00\x04ftyp", None),  # one shorter than its own head
        ("wav", b"RIFF", None),  # cut short in its head
    ],
)
def test_the_parts_outside_the_tags_and_the_audio_of_a_file_cut_short_or_odd(kind, data, found):
    """A8.12: what can be read is given, and a layout that can't be is None, never a guess: the
    fingerprint is then the raw bytes', and two copies of one file agree still."""
    assert parts(data, kind) == found


def test_a_file_whose_read_fails_has_no_parts():
    class Failing(io.BytesIO):
        def read(self, n=-1):
            raise OSError("the drive went")

    assert scanner.outside_parts(Failing(b"fLaC"), 4, "flac") is None
