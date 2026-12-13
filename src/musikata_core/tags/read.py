"""Reading a song's file: Mutagen opens it, and parse.py makes R4.1's fields of what it found
(A3.1, A3.2). This is the edge: everything here hands plain strings and numbers on."""

from __future__ import annotations

import base64
import binascii
import dataclasses
import enum
import json
import logging
import os
import struct
from collections import defaultdict
from typing import Any, BinaryIO

import mutagen
import mutagen.aiff
import mutagen.apev2
import mutagen.flac
import mutagen.id3
import mutagen.mp3
import mutagen.mp4
import mutagen.oggopus
import mutagen.oggvorbis
import mutagen.wave

from . import compose, parse
from .fields import AudioInfo, Picture, Tags

log = logging.getLogger(__name__)

# the file kinds of R2.2, by extension
EXTENSIONS = {
    ".mp3": "mp3", ".flac": "flac", ".m4a": "m4a", ".ogg": "vorbis", ".oga": "vorbis",
    ".opus": "opus", ".wav": "wav", ".aif": "aiff", ".aiff": "aiff",
}  # fmt: skip


class TagReadError(Exception):
    """A file MusiKata couldn't read: Needs attention lists it with this reason (R2.8)."""


DEPTH_KINDS = ("flac", "alac", "wav", "aiff")  # R2.2's lossless kinds, which have a bit depth


def open_song(
    path: str, name: str | None = None, fileobj: BinaryIO | None = None
) -> tuple[str, mutagen.FileType]:
    """The file's kind (R2.2) and Mutagen's view of it; TagReadError when it can't be opened.
    `name`, when given, is the name whose extension says the kind: a song's, for the copy a safe
    write makes of it (A3.4); `fileobj`, the file already open, read through it (`read_whole`)."""
    ext = os.path.splitext(name or path)[1].lower()
    if ext not in EXTENSIONS:
        raise TagReadError(f"not a kind MusiKata plays ({ext or 'no extension'})")
    opener = {
        "mp3": mutagen.mp3.MP3, "flac": mutagen.flac.FLAC, "m4a": mutagen.mp4.MP4,
        "vorbis": mutagen.oggvorbis.OggVorbis, "opus": mutagen.oggopus.OggOpus,
        "wav": mutagen.wave.WAVE, "aiff": mutagen.aiff.AIFF,
    }[EXTENSIONS[ext]]  # fmt: skip
    try:
        f = opener(fileobj if fileobj is not None else path)
    except (mutagen.MutagenError, OSError, struct.error, ValueError, EOFError) as e:
        raise TagReadError(str(e) or type(e).__name__) from e
    kind = EXTENSIONS[ext]
    if kind == "m4a":
        codec = str(getattr(f.info, "codec", ""))
        kind = "alac" if codec.startswith("alac") else "aac"
    return kind, f


def read(path: str, name: str | None = None) -> tuple[Tags, AudioInfo]:
    """A song's tags and what its audio is (`name`: as for `open_song`). Raises TagReadError for
    a file that isn't one of R2.2's kinds or can't be read, saying why."""
    kind, f = open_song(path, name)
    return _read(kind, f, path, None)


def _read(
    kind: str, f: mutagen.FileType, path: str, fileobj: BinaryIO | None
) -> tuple[Tags, AudioInfo]:
    if kind in ("mp3", "wav", "aiff"):
        tags = _id3(f.tags)
        if kind == "mp3" and (tags.rg_track_gain is None or tags.rg_album_gain is None):
            tags = parse.with_replaygain(tags, _ape_replaygain(fileobj or path))
        if kind == "wav":
            tags = parse.merge_info(tags, parse.riff_info(_riff_info_bytes(fileobj or path)))
    elif kind == "aac" or kind == "alac":
        tags = _mp4(f.tags)
    else:
        tags = _vorbis(f)
    info = f.info
    return tags, AudioInfo(
        kind=kind,
        length=float(getattr(info, "length", 0.0) or 0.0),
        bitrate=int(getattr(info, "bitrate", 0) or 0),
        sample_rate=int(getattr(info, "sample_rate", 0) or 0),
        channels=int(getattr(info, "channels", 0) or 0),
        # a lossy kind's sample depth is the decoder's, not the song's (an AAC's says 16)
        bits=int(getattr(info, "bits_per_sample", 0) or 0) if kind in DEPTH_KINDS else 0,
    )


def pictures(path: str, name: str | None = None) -> list[Picture]:
    """The pictures embedded in a song, in the order its file holds them (R5.1): ID3's APIC, FLAC's
    picture blocks, Vorbis comments' METADATA_BLOCK_PICTURE and the older COVERART, MP4's covr.
    A picture that can't be decoded is skipped and logged. Raises TagReadError for a file it
    can't open. `name`: as for `open_song`."""
    kind, f = open_song(path, name)
    return _pictures(kind, f, path)


def _pictures(kind: str, f: mutagen.FileType, path: str) -> list[Picture]:
    tags = f.tags
    if kind in ("mp3", "wav", "aiff"):
        apic: list[Any] = tags.getall("APIC") if tags is not None else []
        return [Picture(int(p.type), str(p.mime), bytes(p.data), str(p.desc)) for p in apic]
    if kind in ("aac", "alac"):
        formats: dict[object, str] = {
            mutagen.mp4.MP4Cover.FORMAT_JPEG: "image/jpeg",
            mutagen.mp4.MP4Cover.FORMAT_PNG: "image/png",
        }
        covr: list[Any] = (tags.get("covr") if tags is not None else None) or []
        return [
            Picture(None, formats.get(getattr(c, "imageformat", None), ""), bytes(c)) for c in covr
        ]
    out = [
        Picture(int(p.type), str(p.mime), bytes(p.data), str(p.desc))
        for p in getattr(f, "pictures", [])
    ]
    key: str
    value: str
    for key, value in tags or ():
        upper: str = key.upper()
        if upper not in ("METADATA_BLOCK_PICTURE", "COVERART"):
            continue
        try:
            data = base64.b64decode(value, validate=False)
            if upper == "COVERART":
                out.append(Picture(None, "", data))
            else:
                p = mutagen.flac.Picture(data)
                out.append(Picture(int(p.type), str(p.mime), bytes(p.data), str(p.desc)))
        except (binascii.Error, ValueError, struct.error, mutagen.MutagenError) as e:
            log.warning("skipped a picture in %s that couldn't be read: %s", path, e)
    return out


@dataclasses.dataclass(frozen=True)
class Whole:
    """A song as one opening of its file reads it (`read_whole`): its tags, what its audio is, its
    pictures, and what its tags hold that isn't MusiKata's (`others`)."""

    tags: Tags
    info: AudioInfo
    pictures: list[Picture]
    others: tuple[tuple[str, str], ...]


def read_whole(fileobj: BinaryIO, name: str) -> Whole:
    """`read`, `pictures` and `others` of the song open as `fileobj` (its name `name`, whose
    extension says its kind), read through that one opening: the scan's read (A8.12). Raises
    TagReadError as `read` does."""
    kind, f = open_song(name, None, fileobj)
    tags, info = _read(kind, f, name, fileobj)
    return Whole(tags, info, _pictures(kind, f, name), others_of(kind, f, fileobj))


def others(path: str, name: str | None = None) -> tuple[tuple[str, str], ...]:
    """`others_of` the song at `path` (`name`: as for `open_song`)."""
    with open(path, "rb") as fileobj:
        kind, f = open_song(path, name, fileobj)
        return others_of(kind, f, fileobj)


def others_of(
    kind: str, f: mutagen.FileType, fileobj: BinaryIO | str
) -> tuple[tuple[str, str], ...]:
    """What a song's tags hold that isn't MusiKata's own (compose.OWN_ID3 and the rest: another
    program's frames, comments and atoms, ReplayGain, a frame MusiKata doesn't know), each as its
    key and its value's canonical JSON, sorted: what the non-sound fingerprint covers of the tags
    (A8.12). Each is as Mutagen reads it, never its bytes, so a save that rewrites the tag leaves
    it the same: an ID3 frame in any version (Mutagen reads ID3v2.3's as ID3v2.4's), in any
    encoding, its texts joined as ID3v2.3 joins them; a frame Mutagen doesn't know by its body.
    An MP3's APEv2 items are others' (`fileobj`: the file, to read it from)."""
    out: list[tuple[str, str]] = []
    tags: Any = f.tags
    frame: Any
    values: Any
    if kind in ("mp3", "wav", "aiff"):
        for frame in tags.values() if tags is not None else ():
            fid = str(frame.FrameID)
            desc, owner = str(getattr(frame, "desc", "")), str(getattr(frame, "owner", ""))
            if compose.own_id3(fid, desc, owner):
                continue
            out.append((str(frame.HashKey), _canonical(_frame_values(frame))))
        for raw in getattr(tags, "unknown_frames", None) or ():
            data = bytes(raw)
            out.append((f"?{data[:4].decode('latin-1')}", _canonical(data[10:])))
        if kind == "mp3":
            ape = _ape(fileobj)
            for key, value in ape.items() if ape is not None else ():
                out.append((f"APE:{key.casefold()}", _canonical(_plain(value))))
    elif kind in ("aac", "alac"):
        for key, values in tags.items() if tags is not None else ():
            if not compose.own_mp4(str(key)):
                out.append((str(key), _canonical(_plain(values))))
        for key, failed in (getattr(tags, "_failed_atoms", None) or {}).items():
            if not compose.own_mp4(str(key)):
                out.append((f"!{key}", _canonical([bytes(d) for d in failed])))
    else:
        pairs: list[tuple[object, object]] = list(tags or ())
        for key, value in pairs:
            if str(key).upper() not in compose.OWN_VORBIS:
                out.append((str(key).upper(), _canonical(str(value))))
    return tuple(sorted(out))


def _frame_values(frame: Any) -> dict[str, object]:
    """An ID3 frame's values but its text encoding, a text frame's texts joined with "/" (how
    ID3v2.3 holds several, so either version's reads the same)."""
    out: dict[str, object] = {}
    for spec in (*frame._framespec, *frame._optionalspec):
        name = spec.name
        if name == "encoding" or not hasattr(frame, name):
            continue
        value = getattr(frame, name)
        if name == "text" and isinstance(value, list) and all(isinstance(t, str) for t in value):
            value = "/".join(str(t) for t in value)
        out[name] = _plain(value)
    return out


def _plain(value: object) -> object:
    """A value Mutagen read as plain data: text as itself, bytes as hex, numbers as numbers, and
    lists of them; anything else as its text."""
    if isinstance(value, bool | int | float) and not isinstance(value, enum.Enum):
        return value
    if isinstance(value, enum.Enum):
        return _plain(value.value)
    if isinstance(value, bytes | bytearray):
        return {"bytes": bytes(value).hex()}
    if isinstance(value, str):
        return str(value)
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return str(value)


def _canonical(value: object) -> str:
    return json.dumps(_plain(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


# ID3's and FLAC's picture types, as R4.8's list names them; 3, the front cover, is R4.1's Cover
PICTURE_TYPES = {0: "other", 1: "file icon", 2: "other file icon", 4: "back cover", 5: "leaflet",
                 6: "disc", 7: "lead artist", 8: "artist", 9: "conductor", 10: "band",
                 11: "composer", 12: "lyricist", 13: "recording location", 18: "illustration",
                 19: "band logo", 20: "publisher logo"}  # fmt: skip


def kept(path: str, name: str | None = None) -> list[tuple[str, str]]:
    """The tags of the song at `path` that MusiKata keeps without showing (R4.1.1): lyrics,
    MusicBrainz ids, encoder settings, private frames, pictures but the front cover, …, each as a
    name and its value in words, in the file's order (parse.kept), for R4.8's read-only list.
    Raises TagReadError for a file it can't open. `name`: as for `open_song`."""
    kind, f = open_song(path, name)
    tags = f.tags
    if kind in ("mp3", "wav", "aiff"):
        return parse.kept("id3", _id3_items(tags) if tags is not None else [])
    if kind in ("aac", "alac"):
        return parse.kept("mp4", _mp4_items(tags) if tags is not None else [])
    pairs: list[tuple[object, object]] = list(tags or ())
    items = [(str(k).upper(), str(v)) for k, v in pairs]
    for p in getattr(f, "pictures", []):
        if int(p.type) != 3:
            items.append((f"APIC:{int(p.type)}", _picture_text(int(p.type), len(p.data))))
    return parse.kept("vorbis", items)


def _picture_text(kind: int, size: int) -> str:
    return f"{PICTURE_TYPES.get(kind, 'picture')}, {size:,} bytes"


def _id3_items(tags: mutagen.id3.ID3) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for frame in tags.values():
        fid = str(frame.FrameID)
        desc = str(getattr(frame, "desc", "") or getattr(frame, "owner", "") or "")
        if fid == "APIC":
            out.append((f"APIC:{int(frame.type)}", _picture_text(int(frame.type), len(frame.data))))
            continue
        text = getattr(frame, "text", None)
        if isinstance(text, str):
            value = text
        elif isinstance(text, list):
            value = "; ".join(str(t) for t in text)
        elif isinstance(getattr(frame, "data", None), bytes):
            value = f"{len(frame.data):,} bytes"
        elif hasattr(frame, "count"):
            value = str(frame.count)
        else:
            value = str(frame)
        out.append((f"{fid}:{desc}" if desc else fid, value))
    return out


def _mp4_items(tags: mutagen.mp4.MP4Tags) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for key, values in tags.items():
        shown = []
        for v in values if isinstance(values, list) else [values]:
            if isinstance(v, bytes):
                shown.append(v.decode("utf-8", "replace"))
            elif isinstance(v, tuple):
                shown.append(" / ".join(str(x) for x in v))
            else:
                shown.append(str(v))
        out.append((str(key), "; ".join(shown)))
    return out


def _id3(tags: mutagen.id3.ID3 | None) -> Tags:
    if tags is None:
        return Tags()
    raw: dict[str, list[str]] = defaultdict(list)
    for frame in tags.values():
        fid = frame.FrameID
        if fid == "TCON":
            raw[fid] += [str(g) for g in frame.genres]
        elif fid == "TXXX":
            raw[f"TXXX:{frame.desc}"] += [str(t) for t in frame.text]
        elif fid == "UFID":  # the recording's MusicBrainz id, Picard's (R16.9)
            raw[f"UFID:{frame.owner}"].append(bytes(frame.data).decode("ascii", "replace"))
        elif fid.startswith("T") and hasattr(frame, "text"):
            raw[fid] += [str(t) for t in frame.text]
    popms = [(f.email, int(f.rating)) for f in tags.getall("POPM")]
    comments = [(f.desc, str(f.text[0]) if f.text else "") for f in tags.getall("COMM")]
    rva2 = [
        (str(f.desc), float(f.gain), float(f.peak))
        for f in tags.getall("RVA2")
        if f.channel == 1  # the master volume: the only one ReplayGain writes
    ]
    uslt = [str(f.text) for f in tags.getall("USLT")]
    sylt = [(int(f.format), [(str(t), int(ms)) for t, ms in f.text]) for f in tags.getall("SYLT")]
    found = parse.from_id3(raw, popms, comments, has_cover=bool(tags.getall("APIC")), rva2=rva2,
                           lyrics=parse.id3_lyrics(uslt, sylt))  # fmt: skip
    return dataclasses.replace(found, latin1=latin1_of(tags, found))


def latin1_of(tags: mutagen.id3.ID3, found: Tags) -> tuple[str, ...]:
    """The text fields of `found` (read from `tags`) whose frame is marked Latin-1 (encoding 0),
    beyond ASCII, in compose.TEXT's order (A3.6): Mutagen decodes such a frame a character a
    byte, so its text is its bytes. The comment's frame is the one parse.from_id3 read it from."""
    frames: dict[str, Any] = {name: tags.get(fid) for name, fid in parse.ID3.items()}
    for f in tags.getall("COMM"):
        if parse.is_comment(f.desc) and f.text and str(f.text[0]).strip():
            frames["comment"] = f
            break
    out = []
    for name in compose.TEXT:
        frame, value = frames.get(name), getattr(found, name)
        if frame is not None and int(frame.encoding) == 0 and value and not value.isascii():
            out.append(name)
    return tuple(out)


def _ape(filething: str | BinaryIO) -> mutagen.apev2.APEv2 | None:
    """An MP3's APEv2 tag (a path, or the file open), None when it has none or it can't be read
    (logged)."""
    try:
        return mutagen.apev2.APEv2(filething)
    except mutagen.apev2.APENoHeaderError:
        return None
    except (mutagen.MutagenError, OSError, struct.error, ValueError) as e:
        log.warning(
            "couldn't read the APEv2 tag of %s: %s", getattr(filething, "name", filething), e
        )
        return None


def _ape_replaygain(filething: str | BinaryIO) -> dict[str, float | None]:
    """ReplayGain from an MP3's APEv2 tag, where mp3gain and foobar2000 write it; nothing when it
    has none, or it can't be read (logged)."""
    ape = _ape(filething)
    if ape is None:
        return {}
    return parse.replaygain_of({k: [str(v)] for k, v in ape.items()})


def _vorbis(f: mutagen.FileType) -> Tags:
    raw: dict[str, list[str]] = defaultdict(list)
    key: str
    value: str
    for key, value in f.tags or ():
        raw[key.upper()].append(value)
    pictures = getattr(f, "pictures", None)
    cover = bool(pictures) or bool(raw.get("METADATA_BLOCK_PICTURE")) or bool(raw.get("COVERART"))
    return parse.from_vorbis(raw, has_cover=cover)


def _mp4(tags: mutagen.mp4.MP4Tags | None) -> Tags:
    if tags is None:
        return Tags()
    raw: dict[str, list[str]] = {}
    for key, values in tags.items():
        if key.startswith("----:"):
            raw[key] = [bytes(v).decode("utf-8", "replace") for v in values]
        elif isinstance(values, list) and values and isinstance(values[0], str):
            raw[key] = list(values)
    trkn, disk = tags.get("trkn"), tags.get("disk")
    track = (int(trkn[0][0]), int(trkn[0][1])) if trkn else None
    disc = (int(disk[0][0]), int(disk[0][1])) if disk else None
    return parse.from_mp4(
        raw,
        track=track,
        disc=disc,
        compilation=bool(tags.get("cpil")),
        has_cover=bool(tags.get("covr")),
    )


def _riff_info_bytes(filething: str | BinaryIO) -> bytes:
    """A WAV file's RIFF header and its LIST chunks only, without reading the audio between (a
    path, or the file open)."""
    if not isinstance(filething, str):
        filething.seek(0)
        return _riff_info_of(filething)
    with open(filething, "rb") as f:
        return _riff_info_of(f)


def _riff_info_of(f: BinaryIO) -> bytes:
    out = bytearray()
    head = f.read(12)
    if len(head) < 12:
        return b""
    out += head
    while True:
        hdr = f.read(8)
        if len(hdr) < 8:
            break
        size = int.from_bytes(hdr[4:], "little")
        if hdr[:4] == b"LIST":
            out += hdr + f.read(size + (size & 1))
        else:
            f.seek(size + (size & 1), os.SEEK_CUR)
    return bytes(out)
