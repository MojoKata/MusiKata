"""Why a file couldn't be read, in words (R2.8). A read that fails keeps its exact error (the
song's `error`) and its cause (`error_cause`), worked out on the worker as it fails (`why`): from
the error (a permission, a disk, Windows' file held open by another program) or, when the reader
refused the file, from its first bytes: a file whose bytes are the kind its name says ends early,
or is damaged; one whose bytes are another kind, or none, isn't what its name says. Needs
attention shows a plain sentence for the cause (`sentence`), naming no program, above the exact
error.

`cause_of`, `kind_of` and `sentence` are plain functions; `why` is the edge that reads the first
bytes and, on Windows, asks whether another program holds the file."""

from __future__ import annotations

import errno
import os
import sys

from .tags import EXTENSIONS, TagReadError

PERMISSION = "permission"
IN_USE = "in-use"
DISK = "disk"
SHORT = "short"
FORMAT = "format"
OTHER = "other"
CAUSES = (PERMISSION, IN_USE, DISK, SHORT, FORMAT, OTHER)

# what a kind is called in a sentence (R2.2's kinds, by tags.EXTENSIONS' names)
NAMES = {"mp3": "an MP3", "flac": "a FLAC", "m4a": "an M4A", "vorbis": "an Ogg Vorbis",
         "opus": "an Ogg Opus", "wav": "a WAV", "aiff": "an AIFF"}  # fmt: skip

SENTENCES = {
    PERMISSION: "File cannot be read. Check its permissions.",
    IN_USE: "File is open in another program.",
    DISK: "Disk could not read the file.",
    SHORT: "File ends early. It may be incomplete or damaged.",
    OTHER: "File cannot be read.",
}

HEAD = 64  # the bytes `kind_of` looks at, after an ID3v2 tag
MPEG_LAYER_3 = 0x0055  # a WAV `fmt ` chunk's format code for MP3 audio (WAVE_FORMAT_MPEGLAYER3)
DENIED = (errno.EACCES, errno.EPERM)
# Windows' errors for a disk that couldn't read: not ready, a CRC error, a read fault, a general
# failure, an I/O device error; and for a file another program holds: sharing and lock violations
WINDOWS_DISK = (21, 23, 30, 31, 1117)
WINDOWS_IN_USE = (32, 33)


def _oserror(e: BaseException) -> OSError | None:
    """The OSError behind `e`: itself, or one a reader wrapped (Mutagen's MutagenError holds it
    as its argument, and as the error it was raised from)."""
    seen: set[int] = set()
    todo: list[BaseException | None] = [e]
    while todo:
        x = todo.pop(0)
        if x is None or id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, OSError):
            return x
        todo += [x.__cause__, x.__context__, *(a for a in x.args if isinstance(a, BaseException))]
    return None


def _wave_format(head: bytes) -> int | None:
    """The format code of a RIFF WAVE's `fmt ` chunk, from the chunks in `head` (which starts at
    `RIFF`); None when it isn't among them."""
    at = 12
    while at + 10 <= len(head):
        size = int.from_bytes(head[at + 4 : at + 8], "little")
        if head[at : at + 4] == b"fmt ":
            return int.from_bytes(head[at + 8 : at + 10], "little")
        at += 8 + size + (size & 1)  # a chunk of an odd size is padded to an even one
    return None


def kind_of(head: bytes) -> str | None:
    """The kind (tags.EXTENSIONS' names) a file's first bytes say it is, past an ID3v2 tag before
    them (`head` starts after it); None when they say none of R2.2's. An Ogg stream that is
    neither Vorbis nor Opus is "ogg". A WAV wrapper holding MP3 audio is "mp3" (#157): the MP3
    reader reads its tags and its length, and the WAV reader reads neither."""
    if head.startswith(b"fLaC"):
        return "flac"
    if head.startswith(b"OggS"):
        if b"OpusHead" in head[:HEAD]:
            return "opus"
        return "vorbis" if b"\x01vorbis" in head[:HEAD] else "ogg"
    if head[4:8] == b"ftyp":
        return "m4a"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "mp3" if _wave_format(head) == MPEG_LAYER_3 else "wav"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    # an MPEG audio frame's sync: 11 bits set, and a layer (MP3's 01, not ADTS AAC's 00)
    if len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0 and head[1] & 0x06:
        return "mp3"
    return None


def cause_of(
    error: BaseException,
    named: str | None,
    head: bytes | None,
    tagged: bool = False,
    in_use: bool = False,
) -> str:
    """What made a read fail (CAUSES), from its `error`, the kind the file's name says (`named`,
    tags.EXTENSIONS' names), its first bytes past any ID3v2 tag (`head`: None when they couldn't
    be read) and whether it had an ID3v2 tag (`tagged`). `in_use`: Windows said another program
    holds it, which Python reports as a permission denied."""
    os_error = _oserror(error)
    if os_error is not None:
        code = getattr(os_error, "winerror", None)
        if in_use or code in WINDOWS_IN_USE:
            return IN_USE
        if os_error.errno in DENIED:
            return PERMISSION
        if os_error.errno == errno.EIO or code in WINDOWS_DISK:
            return DISK
        return OTHER  # gone, a folder, a name too long: the exact error says it
    if not isinstance(error, TagReadError) or head is None:
        return OTHER  # a reader's own failure, or bytes that couldn't be read after it
    kind = kind_of(head)
    if not head and not tagged:
        return SHORT  # empty: nothing of it was written
    if kind is not None and (kind == named or (kind == "ogg" and named in ("vorbis", "opus"))):
        return SHORT
    if kind is None and tagged and named == "mp3":
        return SHORT  # an ID3v2 tag and nothing after it: the audio is missing
    return FORMAT


def sentence(cause: str | None, path: str) -> str:
    """The plain sentence Needs attention shows for a file at `path` that couldn't be read for
    `cause` (CAUSES; None or unknown: not worked out, from an older version): what is wrong, then
    what to try. Not an MP3 file, though named .mp3."""
    if cause == FORMAT:
        ext = os.path.splitext(path)[1].lower()
        name = NAMES.get(EXTENSIONS.get(ext, ""))
        if name is not None:
            return f"Not {name} file, though named {ext}."
    return SENTENCES.get(cause or OTHER, SENTENCES[OTHER])


def _synchsafe(b: bytes) -> int:
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def head_of(path: str) -> tuple[bytes, bool] | None:
    """A file's first bytes past an ID3v2 tag, and whether it had one; None when they can't be
    read."""
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            tagged = len(head) == 10 and head.startswith(b"ID3")
            if tagged:
                footer = 10 if head[5] & 0x10 else 0
                f.seek(10 + _synchsafe(head[6:10]) + footer)
                return f.read(HEAD), True
            return head + f.read(HEAD - len(head)), False
    except OSError:
        return None


def why(error: BaseException, path: str, platform: str = sys.platform) -> str:
    """The cause (CAUSES) of a failed read of the file at `path` (`cause_of`), on the worker that
    read it: its first bytes read when the reader refused it, and on Windows whether another
    program holds it (`held_open`) when the read was denied."""
    named = EXTENSIONS.get(os.path.splitext(path)[1].lower())
    os_error = _oserror(error)
    denied = os_error is not None and os_error.errno in DENIED
    in_use = denied and platform == "win32" and held_open(path)
    found = head_of(path) if isinstance(error, TagReadError) and os_error is None else None
    head, tagged = found if found is not None else (None, False)
    return cause_of(error, named, head, tagged, in_use)


def held_open(path: str) -> bool:  # pragma: no cover - measured in the Windows run
    """Whether Windows refuses the file at `path` because another program holds it open (a
    sharing or lock violation), which Python's open reports as a permission denied."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    create = kernel32.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]  # fmt: skip
    create.restype = wintypes.HANDLE
    generic_read, share_all, open_existing = 0x80000000, 0x7, 3
    handle = create(path, generic_read, share_all, None, open_existing, 0, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        return int(ctypes.get_last_error()) in WINDOWS_IN_USE  # type: ignore[attr-defined]
    kernel32.CloseHandle(handle)
    return False
