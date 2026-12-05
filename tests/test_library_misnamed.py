"""Files whose bytes are another kind than their names say (src/musikata_core/misnamed.py; R2.3,
R2.8's Wrong extension, #155): every read looks at the first bytes before it trusts the extension,
the songs an index had before are looked at once in the background, and Needs attention lists each
such file under one heading with Rename.

Why: a file the wrong reader "reads" (an MPEG frame sync found inside an M4A) was a song of
garbage, and one it couldn't read only said "Not an MP3 file", with no way to fix it; the kind the
bytes say was thrown away."""

import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import mp3_in_wav, wav

from musikata_core import attention, db, headings, misnamed, organize, problems, scanner

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

# ---------- the plain functions ----------


def test_the_kind_a_name_says_and_the_kind_the_bytes_say_disagree_only_for_two_kinds_played():
    """A file is misnamed when its bytes say another of R2.2's kinds than its extension, in any
    case; a generic Ogg stream (no kind MusiKata plays), bytes of no kind, or bytes that couldn't
    be read, aren't (they stay a file that couldn't be read)."""
    assert misnamed.named("a/Signal Fires.MP3") == "mp3" and misnamed.named("a/b.txt") is None
    assert misnamed.found_of(b"fLaC\0") == "flac" and misnamed.found_of(b"junk") == misnamed.NONE
    assert misnamed.found_of(None) is None
    assert misnamed.wrong("a/Signal Fires.mp3", "m4a")
    assert misnamed.wrong("a/b.ogg", "opus") and misnamed.wrong("a/b.opus", "vorbis")
    assert not misnamed.wrong("a/b.oga", "vorbis") and not misnamed.wrong("a/b.aif", "aiff")
    assert not misnamed.wrong("a/b.M4A", "m4a")  # its own kind, in capitals
    assert not misnamed.wrong("a/b.mp3", "ogg")  # a generic Ogg: no kind to rename it to
    assert not misnamed.wrong("a/b.mp3", misnamed.NONE) and not misnamed.wrong("a/b.mp3", None)
    assert not misnamed.wrong("a/b.txt", "flac")  # not a file the library reads


def test_an_mp3_in_a_wav_wrapper_is_an_mp3_whatever_tag_is_before_it():
    """#157: a RIFF WAVE holding MP3 audio (format 0x0055) is right named .mp3, where its tags
    read and its length is the audio's, and misnamed as .wav, where the tags in front of it don't
    read and its length reads as nothing; a WAV of PCM is still a WAV."""
    head = b"RIFF\0\0\0\0WAVEfmt \x1e\0\0\0\x55\0\x02\0"
    assert misnamed.found_of(head) == "mp3"
    assert not misnamed.wrong("Ain't Giving Up.mp3", "mp3")
    assert misnamed.wrong("Ain't Giving Up.wav", "mp3")
    assert misnamed.line("Ain't Giving Up.wav", "mp3") == "An MP3 file named .wav"
    assert misnamed.found_of(b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0") == "wav"


def test_a_file_is_renamed_to_its_kinds_extension_and_said_as_what_it_is_and_is_named():
    assert misnamed.renamed("_Incoming/Singles/Signal Fires.mp3", "m4a") == (
        "_Incoming/Singles/Signal Fires.m4a"
    )
    assert misnamed.renamed("Spore Theory.v2.M4A", "flac") == "Spore Theory.v2.flac"
    assert [misnamed.renamed("x.mp3", k) for k in ("vorbis", "opus", "wav", "aiff", "mp3")] == [
        "x.ogg", "x.opus", "x.wav", "x.aiff", "x.mp3"
    ]  # fmt: skip
    assert misnamed.line("a/Signal Fires.mp3", "m4a") == "An M4A file named .mp3"
    assert misnamed.line("06 - Afterlight.M4A", "flac") == "A FLAC file named .M4A"
    assert misnamed.line("x.flac", "opus") == "An Ogg Opus file named .flac"
    assert misnamed.error_of("x.flac", "wav") == "named .flac, but its first bytes are a WAV file's"
    assert misnamed.taken_text("Signal Fires.m4a") == "Signal Fires.m4a already exists"


def test_a_name_taken_in_its_folder_or_by_a_file_renamed_before_leaves_that_file_alone():
    """Case and composition aside, as Windows' and macOS's file systems compare names; the file
    renamed doesn't take its own name; those with no rename are left out of the plan."""
    folder = ["A/Signal Fires.mp3", "A/Signal Fires.M4A", "A/Café.flac"]
    assert misnamed.taken_by("A/Signal Fires.m4a", folder, "A/Signal Fires.mp3") == (
        "A/Signal Fires.M4A"
    )
    assert misnamed.taken_by("A/Café.flac", folder) == "A/Café.flac"
    assert misnamed.taken_by("A/Signal Fires.mp3", folder, "A/Signal Fires.mp3") == ""
    there = {"A/Low Orbit.m4a": "Low Orbit.m4a"}
    files = [(1, "A/Signal Fires.mp3", "m4a"), (2, "A/Low Orbit.mp3", "m4a"),
             (3, "A/Signal Fires.flac", "m4a"), (4, "A/ok.mp3", "mp3"),
             (5, "A/s.mp3", "ogg")]  # fmt: skip
    plan = misnamed.plan(files, lambda p: there.get(p, ""))
    assert plan == [
        misnamed.Rename(1, "A/Signal Fires.mp3", "A/Signal Fires.m4a"),
        misnamed.Rename(2, "A/Low Orbit.mp3", "A/Low Orbit.m4a", "Low Orbit.m4a"),
        misnamed.Rename(3, "A/Signal Fires.flac", "A/Signal Fires.m4a", "Signal Fires.m4a"),
    ]
    assert misnamed.plan([]) == []


# ---------- every read looks at the first bytes (R2.3) ----------


def _read(root, name):
    st = (root / name).stat()
    return scanner.read_one(str(root), scanner.Seen(name, st.st_size, st.st_mtime_ns))


def test_a_read_looks_at_the_first_bytes_and_keeps_the_kind_they_say(tmp_path):
    wav(tmp_path / "Good.wav", 1)
    (tmp_path / "Junk.wav").write_bytes(b"hello world\n" * 20)
    good, junk = _read(tmp_path, "Good.wav"), _read(tmp_path, "Junk.wav")
    assert (good.error, good.head_kind) == (None, "wav")
    assert junk.error and junk.cause != misnamed.CAUSE and junk.head_kind == misnamed.NONE
    gone = scanner.read_one(str(tmp_path), scanner.Seen("gone.flac", 1, 1))
    assert gone.error and gone.head_kind is None  # its bytes couldn't be read: not looked at


def test_a_file_whose_bytes_are_another_kind_isnt_read_as_its_name_says(tmp_path, monkeypatch):
    """The reader its name says is never asked (it might "read" it wrongly): the file is kept as
    one to rename, its kind found and its audio hash as that kind has it (A2.3), so the same
    audio named rightly has the same hash."""
    wav(tmp_path / "Signal Fires.mp3", 3)
    shutil.copy(tmp_path / "Signal Fires.mp3", tmp_path / "Right.wav")
    asked = []
    real = scanner.read_tags
    monkeypatch.setattr(scanner, "read_tags", lambda p, *a: asked.append(p) or real(p, *a))
    r = _read(tmp_path, "Signal Fires.mp3")
    assert asked == [] and r.tags is None and r.info is None
    assert (r.cause, r.head_kind) == (misnamed.CAUSE, "wav")
    assert r.error == "named .mp3, but its first bytes are a WAV file's"
    assert r.audio_hash == _read(tmp_path, "Right.wav").audio_hash
    monkeypatch.setattr(scanner, "audio_hash", lambda *_a: (_ for _ in ()).throw(OSError("x")))
    assert _read(tmp_path, "Signal Fires.mp3").audio_hash is None  # unread: the row has none


@pytest.mark.slow
def test_an_mp3_in_a_wav_wrapper_reads_as_an_mp3_and_is_renamed_to_one(tmp_path):
    """#157's song: an ID3 tag in front of a WAV wrapper holding MP3 audio, named .mp3, reads
    whole (its tags, its length); the same wrapper named .wav is kept as a file to rename to .mp3,
    never read as a WAV of no length."""
    mp3_in_wav(tmp_path / "Ain't Giving Up.mp3", title="Ain't Giving Up", seconds=0.5)
    mp3_in_wav(tmp_path / "Bare.wav", seconds=0.5)
    right, bare = _read(tmp_path, "Ain't Giving Up.mp3"), _read(tmp_path, "Bare.wav")
    assert (right.error, right.head_kind, right.tags.title) == (None, "mp3", "Ain't Giving Up")
    assert right.info.length == pytest.approx(0.5, abs=0.1)
    assert (bare.cause, bare.head_kind, bare.tags) == (misnamed.CAUSE, "mp3", None)
    assert misnamed.renamed("Bare.wav", bare.head_kind) == "Bare.mp3"


@pytest.mark.slow
def test_an_m4a_named_mp3_is_caught_before_the_mp3_reader_sees_it(tmp_path):
    """The case #155 names: an M4A (AAC) and a FLAC named as other kinds; each is kept as a file
    to rename, never a song of what the wrong reader made of it."""
    demo.encode(str(tmp_path / "Signal Fires.mp3"), "aac", 0.5, 330)
    demo.encode(str(tmp_path / "06 - Afterlight.m4a"), "flac", 0.5, 440)
    m4a, flac = _read(tmp_path, "Signal Fires.mp3"), _read(tmp_path, "06 - Afterlight.m4a")
    assert (m4a.cause, m4a.head_kind, m4a.tags) == (misnamed.CAUSE, "m4a", None)
    assert (flac.cause, flac.head_kind, flac.tags) == (misnamed.CAUSE, "flac", None)


@pytest.fixture
def lib(tmp_path):
    music = tmp_path / "Music"
    music.mkdir()
    index = db.Index(str(tmp_path / "musikata.db"))
    yield music, index
    index.close()


def _scan(music, index):
    with ThreadPoolExecutor(1) as pool:
        return scanner.scan(str(music), index, pool)


def test_a_scan_keeps_a_misnamed_file_apart_from_the_files_that_couldnt_be_read(lib):
    """The scan's result counts it with neither the songs read nor those that couldn't be; its
    row keeps its kind found, and the take-over of a copy carries it (scanner.ROW)."""
    music, index = lib
    wav(music / "A" / "Signal Fires.mp3", 1)
    wav(music / "A" / "Good.wav", 2, "Good")
    (music / "A" / "Junk.flac").write_bytes(b"junk" * 40)
    res = _scan(music, index)
    assert res.unreadable == 1 and res.added == 3
    rows = dict(index.read().execute("SELECT path, head_kind || ' ' || coalesce(error_cause, '-')"
                                     " FROM song").fetchall())  # fmt: skip
    assert rows == {"A/Signal Fires.mp3": "wav misnamed", "A/Good.wav": "wav -",
                    "A/Junk.flac": " format"}  # fmt: skip
    assert "head_kind" in scanner.ROW


# ---------- Needs attention (R2.8) ----------


def test_each_misnamed_file_is_an_entry_with_its_kind_and_the_name_that_takes_its_place(lib):
    """Wrong extension's entries, by path, apart from Couldn't be read's; each the kind its bytes
    say, and the file that has the name it would get, if any."""
    music, index = lib
    wav(music / "A" / "Signal Fires.mp3", 1)
    wav(music / "A" / "Signal Fires.WAV", 2, "Other")  # the new name, taken (case aside)
    wav(music / "B" / "Low Orbit.flac", 3)
    (music / "B" / "Junk.mp3").write_bytes(b"junk" * 40)
    _scan(music, index)
    c = index.read()
    found = attention.found(c)
    wrong = [e for e in found if e.kind == attention.MISNAMED]
    assert [(e.about, e.title, e.key, e.taken, e.cause) for e in wrong] == [
        ("A/Signal Fires.mp3", "Signal Fires.mp3", "wav", "Signal Fires.WAV", misnamed.CAUSE),
        ("B/Low Orbit.flac", "Low Orbit.flac", "wav", "", misnamed.CAUSE),
    ]
    assert [e.about for e in found if e.kind == attention.UNREADABLE] == ["B/Junk.mp3"]
    assert all(e.song is not None and e.hash for e in wrong)
    # a problem, amber, of its song alone; its own chip; one heading of its kind
    s = problems.survey(c)
    song = wrong[0].song
    assert s.kinds(song) == (attention.MISNAMED,) and s.mark(song) == problems.WARN
    assert problems.level_of(attention.MISNAMED) == problems.PROBLEM
    page = headings.page(c, s)
    heads = [h for h in page.headings if h.entry.kind == attention.MISNAMED]
    assert len(heads) == 1 and len(heads[0].every) == 2 and heads[0].chip == "extensions"
    assert headings.counts(page.headings)["extensions"] == 1
    assert set(heads[0].songs) <= page.unreadable  # it can't play or be tagged


def test_a_dismissal_keeps_a_misnamed_file_by_its_path_and_hash(lib):
    music, index = lib
    wav(music / "Signal Fires.mp3", 1)
    _scan(music, index)
    e = next(e for e in attention.found(index.read()) if e.kind == attention.MISNAMED)
    d = attention.dismissal_of(e, "2026-12-04T18:00:00Z")
    assert (d.kind, d.about, d.hash) == (attention.MISNAMED, "Signal Fires.mp3", e.hash)
    assert attention.dismissed([e], [d]) == []


# ---------- the songs an index had before (db's version 20) ----------


def _forget_kinds(index):
    """The index as an older version left it: no song's first bytes looked at, the misnamed file
    read as the reader its name says left it (here: refused, a format error)."""
    index.write(lambda c: c.execute(
        "UPDATE song SET head_kind = NULL, error_cause = CASE WHEN error_cause = 'misnamed'"
        " THEN 'format' ELSE error_cause END")).result()  # fmt: skip


def test_the_songs_an_index_had_are_looked_at_once_by_their_first_bytes_alone(lib, monkeypatch):
    """A step looks at `limit` songs, keeps their kinds, and reads again whole only those whose
    bytes are another kind than their names say; once every song is looked at, a step does
    nothing and asks for no worker."""
    music, index = lib
    for n in range(5):
        wav(music / f"{n}.wav", n)
    wav(music / "Signal Fires.mp3", 9)
    _scan(music, index)
    _forget_kinds(index)
    looked: list[str] = []
    pools = []

    def head(path):
        looked.append(os.path.basename(path))
        with open(path, "rb") as f:
            return f.read(64)

    real = scanner.read_tags
    monkeypatch.setattr(scanner, "read_tags", lambda *a: pytest.fail("read whole"))
    with ThreadPoolExecutor(1) as pool:

        def workers():
            pools.append(pool)
            return pool

        assert scanner.check_heads(str(music), index, workers, limit=4, head=head) == (4, 0)
        assert pools == []  # nothing misnamed among them: no worker asked for
        monkeypatch.setattr(scanner, "read_tags", real)
        assert scanner.check_heads(str(music), index, workers, limit=4, head=head) == (2, 1)
        assert scanner.check_heads(str(music), index, workers, limit=4, head=head) == (0, 0)
    assert sorted(looked) == ["0.wav", "1.wav", "2.wav", "3.wav", "4.wav", "Signal Fires.mp3"]
    row = (
        index.read()
        .execute("SELECT head_kind, error_cause FROM song WHERE path = 'Signal Fires.mp3'")
        .fetchone()
    )
    assert row == ("wav", misnamed.CAUSE)  # read again whole: kept as a file to rename
    assert index.read().execute("SELECT COUNT(*) FROM song WHERE head_kind IS NULL").fetchone() == (
        0,
    )


def test_a_file_whose_first_bytes_cant_be_read_is_looked_at_once_and_says_no_kind(lib):
    music, index = lib
    wav(music / "1.wav", 1)
    _scan(music, index)
    _forget_kinds(index)
    with ThreadPoolExecutor(1) as pool:
        assert scanner.check_heads(str(music), index, lambda: pool, head=lambda _p: None) == (1, 0)
    assert index.read().execute("SELECT head_kind FROM song").fetchone() == (misnamed.NONE,)
    # the plain reading of the first bytes, past an ID3v2 tag
    assert misnamed.look(str(music), [(1, "1.wav")]) == {1: "wav"}
    assert misnamed.look(str(music), [(2, "gone.mp3")]) == {2: misnamed.NONE}
    # a kind a read has put since isn't overwritten
    index.write(lambda c: c.execute("UPDATE song SET head_kind = 'wav'")).result()
    assert index.write(lambda c: misnamed.keep_found(c, {1: "flac"})).result() == 0


# ---------- a rename followed (organize.Follower) ----------


def test_a_move_that_changes_the_kind_its_extension_says_is_read_again(lib):
    """Rename's move, and its Undo's, followed as Organize files' are: the row keeps its id, and,
    its extension now saying another kind, is read again (a song now, a file to rename again)."""
    music, index = lib
    wav(music / "A" / "Signal Fires.mp3", 1, "Signal Fires")
    _scan(music, index)
    song = index.read().execute("SELECT id FROM song").fetchone()[0]

    def write(fn):
        return index.write(fn).result()

    follow = organize.Follower(str(music), write)
    os.rename(music / "A" / "Signal Fires.mp3", music / "A" / "Signal Fires.wav")
    assert follow([("A/Signal Fires.mp3", "A/Signal Fires.wav")]).songs == 1
    row = index.read().execute("SELECT id, path, title, error, head_kind FROM song").fetchone()
    assert row == (song, "A/Signal Fires.wav", "Signal Fires", None, "wav")
    os.rename(music / "A" / "Signal Fires.wav", music / "A" / "Signal Fires.mp3")
    follow([("A/Signal Fires.wav", "A/Signal Fires.mp3")])
    row = index.read().execute("SELECT id, title, error_cause FROM song").fetchone()
    assert row == (song, None, misnamed.CAUSE)
    assert organize.kind_changed("a.mp3", "a.m4a") and not organize.kind_changed("a.MP3", "a.mp3")
    assert not organize.kind_changed("a.mp3", "a.lrc") and not organize.kind_changed(
        "a.ogg", "a.oga"
    )
    assert organize.reread(str(music), ["gone.wav"]) == []
