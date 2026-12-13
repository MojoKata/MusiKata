"""Why a file couldn't be read, in words (src/musikata_core/unreadable.py; R2.8): a failed read's
cause, from its error and the file's first bytes, and the plain sentence Needs attention shows for
it above the exact error.

Why: "[Errno 13] Permission denied" or "can't sync to MPEG frame" tells most people nothing they
can act on; a sentence that says what is wrong and what to try does, and names no program, since
the fault is rarely the program's."""

import errno
import struct

import mutagen
import pytest
from fakes import wav

from musikata_core import misnamed, scanner, unreadable
from musikata_core.tags import TagReadError


def _wrapped(os_error):
    """A TagReadError as tags.read raises it for a file Mutagen couldn't open: Mutagen's own error
    holding the OSError, raised from it."""
    try:
        try:
            raise os_error
        except OSError as e:
            raise mutagen.MutagenError(e) from e
    except mutagen.MutagenError as m:
        try:
            raise TagReadError(str(m)) from m
        except TagReadError as t:
            return t


class WindowsError_(OSError):  # an OSError as Windows makes it, with its own code
    def __init__(self, code, winerror):
        super().__init__(code, "Windows says no")
        self.winerror = winerror


@pytest.mark.parametrize(
    ("head", "kind"),
    [
        (b"fLaC\0\0\0\x22", "flac"),
        (b"OggS" + b"\0" * 24 + b"\x01vorbis", "vorbis"),
        (b"OggS" + b"\0" * 24 + b"OpusHead", "opus"),
        (b"OggS" + b"\0" * 24 + b"\x7fFLAC", "ogg"),
        (b"\0\0\0\x1cftypM4A ", "m4a"),
        (b"RIFF\0\0\0\0WAVEfmt ", "wav"),
        (b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0\x02\0", "wav"),  # PCM
        (b"RIFF\0\0\0\0WAVEfmt \x1e\0\0\0\x55\0\x02\0", "mp3"),  # MP3 in a WAV wrapper (#157)
        (b"RIFF\0\0\0\0WAVEJUNK\x05\0\0\0junk!\0fmt \x1e\0\0\0\x55\0", "mp3"),  # past a pad byte
        (b"RIFF\0\0\0\0WAVEJUNK\xff\0\0\0" + b"\0" * 64, "wav"),  # its fmt past what's looked at
        (b"RIFF\0\0\0\0WAVEfmt \x1e\0\0\0\x55", "wav"),  # cut short in the format
        (b"FORM\0\0\0\0AIFFCOMM", "aiff"),
        (b"FORM\0\0\0\0AIFCFVER", "aiff"),
        (b"\xff\xfb\x90\x64", "mp3"),  # MPEG-1 layer III
        (b"\xff\xf1\x50\x80", None),  # ADTS AAC: the sync, but no layer
        (b"RIFF\0\0\0\0AVI ", None),
        (b"hello world", None),
        (b"\xff", None),
        (b"", None),
    ],
)
def test_the_first_bytes_say_which_kind_a_file_is(head, kind):
    assert unreadable.kind_of(head) == kind


def test_a_permission_denied_is_a_permission_whether_a_reader_wrapped_it_or_not():
    denied = PermissionError(errno.EACCES, "Permission denied")
    assert unreadable.cause_of(denied, "mp3", None) == unreadable.PERMISSION
    assert unreadable.cause_of(_wrapped(denied), "mp3", None) == unreadable.PERMISSION
    assert unreadable.cause_of(OSError(errno.EPERM, "no"), "mp3", None) == unreadable.PERMISSION


def test_a_file_another_program_holds_is_in_use_not_a_permission():
    """Windows' sharing violation: Python's open says permission denied, and only Windows' own
    answer (held_open) tells them apart; an error with Windows' code says it outright."""
    denied = PermissionError(errno.EACCES, "Permission denied")
    assert unreadable.cause_of(denied, "flac", None, in_use=True) == unreadable.IN_USE
    held = WindowsError_(errno.EACCES, 32)
    assert unreadable.cause_of(_wrapped(held), "flac", None) == unreadable.IN_USE
    assert unreadable.cause_of(WindowsError_(errno.EACCES, 33), "flac", None) == unreadable.IN_USE


@pytest.mark.parametrize(
    "error",
    [
        OSError(errno.EIO, "Input/output error"),
        WindowsError_(errno.EINVAL, 23),
        WindowsError_(errno.EINVAL, 1117),
        WindowsError_(errno.EINVAL, 21),
    ],  # fmt: skip
)
def test_a_disk_that_couldnt_read_is_the_disks(error):
    assert unreadable.cause_of(error, "mp3", None) == unreadable.DISK
    assert unreadable.cause_of(_wrapped(error), "mp3", None) == unreadable.DISK


def test_another_oserror_or_a_readers_own_failure_is_plainly_unreadable():
    gone = FileNotFoundError(errno.ENOENT, "No such file or directory")
    assert unreadable.cause_of(gone, "mp3", None) == unreadable.OTHER
    assert unreadable.cause_of(_wrapped(gone), "mp3", b"\xff\xfb") == unreadable.OTHER
    bug = TypeError("'bool' object is not subscriptable")
    assert unreadable.cause_of(bug, "m4a", b"\0\0\0\x1cftyp") == unreadable.OTHER
    refused = TagReadError("not a MP4 file")
    assert unreadable.cause_of(refused, "m4a", None) == unreadable.OTHER  # bytes not read


@pytest.mark.parametrize(
    ("named", "head", "tagged", "cause"),
    [
        ("flac", b"fLaC\0\0", False, unreadable.SHORT),  # its kind: it ends early
        ("m4a", b"\0\0\0\x1cftypM4A ", False, unreadable.SHORT),  # an MP4 cut before its moov
        ("vorbis", b"OggS" + b"\0" * 24 + b"\x7fFLAC", False, unreadable.SHORT),  # Ogg, its kind
        ("opus", b"OggS", False, unreadable.SHORT),
        ("mp3", b"", False, unreadable.SHORT),  # empty
        ("mp3", b"", True, unreadable.SHORT),  # an ID3v2 tag and no audio after it
        ("mp3", b"junk", True, unreadable.SHORT),
        ("flac", b"\xff\xfb\x90\x64", False, unreadable.FORMAT),  # an MP3 named .flac
        ("flac", b"\xff\xfb\x90\x64", True, unreadable.FORMAT),
        ("wav", b"FORM\0\0\0\0AIFF", False, unreadable.FORMAT),
        ("opus", b"OggS" + b"\0" * 24 + b"\x01vorbis", False, unreadable.FORMAT),
        ("m4a", b"hello world", False, unreadable.FORMAT),  # nothing it knows
        ("flac", b"", True, unreadable.FORMAT),  # a tag, nothing after: an MP3's shape
    ],
)
def test_a_file_the_reader_refused_ends_early_when_its_bytes_are_its_kind(
    named, head, tagged, cause
):
    refused = TagReadError("can't sync to MPEG frame")
    assert unreadable.cause_of(refused, named, head, tagged) == cause


@pytest.mark.parametrize(
    ("cause", "path", "said"),
    [
        (unreadable.PERMISSION, "a/1.mp3", "File cannot be read. Check its permissions."),
        (unreadable.IN_USE, "a/1.mp3", "File is open in another program."),
        (unreadable.DISK, "a/1.mp3", "Disk could not read the file."),
        (unreadable.SHORT, "a/1.flac", "File ends early. It may be incomplete or damaged."),
        (unreadable.FORMAT, "a/1.mp3", "Not an MP3 file, though named .mp3."),
        (unreadable.FORMAT, "a/1.FLAC", "Not a FLAC file, though named .flac."),
        (unreadable.FORMAT, "a/1.m4a", "Not an M4A file, though named .m4a."),
        (unreadable.FORMAT, "1.ogg", "Not an Ogg Vorbis file, though named .ogg."),
        (unreadable.FORMAT, "1.oga", "Not an Ogg Vorbis file, though named .oga."),
        (unreadable.FORMAT, "1.opus", "Not an Ogg Opus file, though named .opus."),
        (unreadable.FORMAT, "1.wav", "Not a WAV file, though named .wav."),
        (unreadable.FORMAT, "1.aif", "Not an AIFF file, though named .aif."),
        (unreadable.FORMAT, "1.xyz", "File cannot be read."),  # no kind to name
        (unreadable.OTHER, "1.mp3", "File cannot be read."),
        (None, "1.mp3", "File cannot be read."),  # an older version's row: not worked out
        ("newer", "1.mp3", "File cannot be read."),
    ],
)
def test_each_cause_is_one_plain_sentence_naming_no_program(cause, path, said):
    assert unreadable.sentence(cause, path) == said
    assert "MusiKata" not in said


def test_every_cause_has_its_sentence():
    assert set(unreadable.SENTENCES) | {unreadable.FORMAT} == set(unreadable.CAUSES)


# ---------- on real files ----------


def _id3(size, flags=0):
    return b"ID3\x04\0" + bytes([flags]) + bytes((size >> s) & 0x7F for s in (21, 14, 7, 0))


def test_the_first_bytes_are_read_past_an_id3v2_tag_and_its_footer(tmp_path):
    plain, tagged, footed, short = (tmp_path / n for n in ("a", "b", "c", "d"))
    plain.write_bytes(b"fLaC" + b"\0" * 100)
    tagged.write_bytes(_id3(200) + b"\0" * 200 + b"fLaC")
    footed.write_bytes(_id3(20, 0x10) + b"\0" * 30 + b"\xff\xfb")
    short.write_bytes(b"ID3")
    assert unreadable.head_of(str(plain)) == (b"fLaC" + b"\0" * 60, False)
    assert unreadable.head_of(str(tagged)) == (b"fLaC", True)
    assert unreadable.head_of(str(footed)) == (b"\xff\xfb", True)
    assert unreadable.head_of(str(short)) == (b"ID3", False)
    assert unreadable.head_of(str(tmp_path / "gone")) is None


def _read(root, name):
    st = (root / name).stat()
    return scanner.read_one(str(root), scanner.Seen(name, st.st_size, st.st_mtime_ns))


def test_a_read_that_fails_keeps_its_exact_error_and_its_cause(tmp_path):
    (tmp_path / "Cut.flac").write_bytes(b"fLaC" + b"\xff" * 30)
    (tmp_path / "Empty.ogg").write_bytes(b"")
    (tmp_path / "Junk.m4a").write_bytes(b"hello world\n" * 20)
    (tmp_path / "Tag only.mp3").write_bytes(_id3(10) + b"\0" * 10)
    wav(tmp_path / "Wave.flac", 1)
    (tmp_path / "Speex.flac").write_bytes(b"OggS" + b"\0" * 24 + b"Speex   " + b"\0" * 40)
    cut = _read(tmp_path, "Cut.flac")
    assert cut.cause == unreadable.SHORT and cut.error and cut.tags is None
    assert _read(tmp_path, "Empty.ogg").cause == unreadable.SHORT
    assert _read(tmp_path, "Tag only.mp3").cause == unreadable.SHORT
    junk = _read(tmp_path, "Junk.m4a")
    assert (junk.error, junk.cause) == ("not a MP4 file", unreadable.FORMAT)
    named = _read(tmp_path, "Speex.flac")  # an Ogg stream of no kind MusiKata plays
    assert named.cause == unreadable.FORMAT and named.error.endswith("is not a valid FLAC file")
    assert unreadable.sentence(named.cause, "Speex.flac") == "Not a FLAC file, though named .flac."
    # a WAV named .flac isn't read as a FLAC at all: its extension is wrong (R2.8)
    wave = _read(tmp_path, "Wave.flac")
    assert (wave.cause, wave.head_kind, wave.tags) == (misnamed.CAUSE, "wav", None)
    assert wave.error == "named .flac, but its first bytes are a WAV file's" and wave.audio_hash


def test_a_read_denied_or_gone_keeps_its_cause(tmp_path, monkeypatch):
    wav(tmp_path / "1.wav", 1)

    def denied(fh, path):
        raise _wrapped(PermissionError(errno.EACCES, "Permission denied", path))

    monkeypatch.setattr(scanner, "read_whole", denied)
    r = _read(tmp_path, "1.wav")
    assert r.error.startswith("[Errno 13] Permission denied") and r.cause == unreadable.PERMISSION
    monkeypatch.undo()
    gone = scanner.read_one(str(tmp_path), scanner.Seen("gone.flac", 1, 1))
    assert gone.cause == unreadable.OTHER


def test_a_reader_failing_in_a_way_no_one_expected_is_plainly_unreadable(tmp_path, monkeypatch):
    def broken(fh, path):
        raise struct.error("unpack requires a buffer of 4 bytes")

    monkeypatch.setattr(scanner, "read_whole", broken)
    wav(tmp_path / "1.wav", 1)
    assert _read(tmp_path, "1.wav").cause == unreadable.OTHER


def test_only_windows_asks_whether_another_program_holds_a_denied_file(monkeypatch):
    asked = []
    monkeypatch.setattr(unreadable, "held_open", lambda path: asked.append(path) or True)
    denied = PermissionError(errno.EACCES, "Permission denied")
    assert unreadable.why(denied, "/m/1.mp3", "linux") == unreadable.PERMISSION and not asked
    assert unreadable.why(denied, "/m/1.mp3", "win32") == unreadable.IN_USE
    gone = FileNotFoundError(errno.ENOENT, "gone")
    assert unreadable.why(gone, "/m/1.mp3", "win32") == unreadable.OTHER
    assert asked == ["/m/1.mp3"]


@pytest.mark.slow
def test_the_cause_and_the_error_reach_the_index_and_a_good_read_clears_them(tmp_path):
    from musikata_core import db

    (tmp_path / "1.wav").write_bytes(b"RIFF\x04\0\0\0WAVE")
    index = db.Index(str(tmp_path / "musikata.db"))

    def row():
        return index.read().execute("SELECT error, error_cause FROM song").fetchone()

    def write(r):
        index.write(lambda c: scanner.write_batch(c, [r], {})).result()

    write(_read(tmp_path, "1.wav"))
    assert row()[0] and row()[1] == unreadable.SHORT
    wav(tmp_path / "1.wav", 1)  # written whole
    write(_read(tmp_path, "1.wav"))
    assert row() == (None, None)
    index.close()
