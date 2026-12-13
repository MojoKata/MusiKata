"""Writing tags as plain data: R4.1's fields, as a save changes them, into each kind's frames,
comments and atoms (A3.2), through the tables parse.py reads with, so what is written reads back as
written. No file is opened here (docs/process/coding.md, "Built to be tested in isolation"):
write.py hands these what Mutagen holds and applies what they give.

A change names only the fields it sets; a field set empty (None, "", no genres, 0) is removed, and
whatever a change doesn't name is left as the file holds it, in the file's own form (R4.1.1): a
track written as `04` stays `04` while only the title changes."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import cast

from .. import lyrics as lrc
from . import parse
from .fields import MBID_KEYS, MBID_LISTS, MusicBrainzIds, Picture, Tags

# R4.1's fields a save can set, by the names Tags gives them (ReplayGain is read only)
TEXT = ("title", "artist", "album", "albumartist", "composer", "comment", "artistsort",
        "albumartistsort", "albumsort")  # fmt: skip
NUMBERS = ("track", "tracktotal", "disc", "disctotal")
FIELDS = (*TEXT, *NUMBERS, "year", "genres", "compilation", "rating", "lyrics", "mbids", "cover",
          "others")  # fmt: skip
PICTURES = ("cover", "others")  # the fields that are pictures, which Tags doesn't hold
LATIN1 = "latin1"  # not a field: the text fields a change writes as Latin-1 (A3.6; Undo's)
ID3_KINDS = ("mp3", "wav", "aiff")  # the kinds whose tags are ID3, where text has an encoding

# R10.4: the POPM value (user Windows Media Player 9 Series) for 0 to 5 stars
POPM_VALUES = (0, 1, 64, 128, 196, 255)
MP4_RATING = "----:com.apple.iTunes:RATING"
MP4_FMPS = "----:com.apple.iTunes:FMPS_Rating"  # what Clementine and Strawberry write in MP4
FRONT = 3  # the front cover's picture type, as ID3 and FLAC number them
UNRATED = ("wav", "aiff")  # R10.4: kinds whose ratings the root's ratings.json keeps, not the file

# a change, normalized: each field it names with its value as `normalize` gives it
Change = Mapping[str, object]

# MusiKata's own frames, comments and atoms in each kind's tags (A8.12): those a save of R4.1's
# fields (`FIELDS`) writes or clears, and those it reads them from. Whatever else a tag holds is
# another program's (ReplayGain, an encoder's, a frame MusiKata doesn't know), and what the
# non-sound fingerprint covers (read.others). ID3: by frame id, but COMM (the comment's only,
# parse.is_comment), TXXX (the MusicBrainz ids', by description in any case) and UFID (the
# recording's id, parse.MBID_UFID's); POPM is the rating's whatever its user.
OWN_ID3 = frozenset({
    *parse.ID3.values(), "TRCK", "TPOS", "TDRC", "TYER", "TDAT", "TIME", "TCON", "TCMP", "POPM",
    "USLT", "SYLT", "APIC",
})  # fmt: skip
OWN_TXXX = frozenset(d.casefold() for d in parse.MBID_TXXX.values())
OWN_VORBIS = frozenset({
    *parse.VORBIS.values(), "ALBUM ARTIST", "DESCRIPTION", "TRACKNUMBER", "TRACKTOTAL",
    "TOTALTRACKS", "DISCNUMBER", "DISCTOTAL", "TOTALDISCS", "DATE", "YEAR", "GENRE",
    "COMPILATION", "RATING", "FMPS_RATING", "LYRICS", "SYNCEDLYRICS", "UNSYNCEDLYRICS",
    "METADATA_BLOCK_PICTURE", "COVERART", *parse.MBID_VORBIS.values(),
})  # fmt: skip
OWN_MP4 = frozenset({
    *parse.MP4.values(), "trkn", "disk", "\xa9day", "\xa9gen", "gnre", "cpil", "covr", "\xa9lyr",
    *(f"----:com.apple.itunes:{n}".casefold() for n in ("RATING", "FMPS_Rating",
                                                         *parse.MBID_MP4.values())),
})  # fmt: skip


def own_id3(fid: str, desc: str = "", owner: str = "") -> bool:
    """Whether an ID3 frame (its id, and a COMM's or TXXX's description, a UFID's owner) is one
    of MusiKata's own (`OWN_ID3`)."""
    if fid == "COMM":
        return parse.is_comment(desc)
    if fid == "TXXX":
        return desc.casefold() in OWN_TXXX
    if fid == "UFID":
        return owner == parse.MBID_UFID
    return fid in OWN_ID3


def own_mp4(key: str) -> bool:
    """Whether an MP4 atom (Mutagen's key, a freeform one `----:mean:name` in any case) is one of
    MusiKata's own (`OWN_MP4`)."""
    return (key.casefold() if key.startswith("----:") else key) in OWN_MP4


def normalize(changes: Mapping[str, object]) -> dict[str, object]:
    """A save's changes, by R4.1 field (`FIELDS`), as the writers take them: text stripped, and
    None when empty; numbers above 0, else None; the year, an int or a date ("2003-05-01"), as
    a pair (year, full date or None); genres each once, as parse.genres reads them; the rating
    0 to 5, 0 cleared; the cover a Picture, or None to remove it; `others`, the pictures a song
    has but its front cover (R5.3: none, to remove them; an undo's, to put them back), a tuple of
    Pictures; the lyrics (R17.5) text as lyrics.tag_text makes it, None to remove them; `latin1`
    (LATIN1), not a field, the text fields an ID3 tag is to hold as Latin-1, as it did before a
    save Undo puts back (A3.6), in TEXT's order; `mbids`, the MusicBrainz ids (R16.9), a
    MusicBrainzIds, or the change history's dict of them (`mbids_of`). Raises ValueError for a
    field that isn't one, or a value of the wrong kind: a caller's mistake, not the file's."""
    out: dict[str, object] = {}
    for name, value in changes.items():
        if name == LATIN1:
            if isinstance(value, str) or not isinstance(value, Sequence):
                raise ValueError(f"latin1 is a list of text fields, not {value!r}")
            if not all(v in TEXT for v in value):
                raise ValueError(f"latin1 names text fields, not {value!r}")
            out[name] = tuple(f for f in TEXT if f in value)
        elif name in TEXT:
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} is text, not {value!r}")
            out[name] = parse.text([value or ""])
        elif name in NUMBERS:
            out[name] = _number(name, value)
        elif name == "year":
            out[name] = _year(value)
        elif name == "genres":
            if isinstance(value, str) or not isinstance(value, Sequence):
                raise ValueError(f"genres are a list of names, not {value!r}")
            if not all(isinstance(g, str) for g in value):
                raise ValueError(f"genres are names, not {value!r}")
            out[name] = parse.genres(value)
        elif name == "compilation":
            if not isinstance(value, bool):
                raise ValueError(f"compilation is yes or no, not {value!r}")
            out[name] = value
        elif name == "rating":
            stars = _number(name, value) or 0
            if stars > 5:
                raise ValueError(f"a rating is 0 to 5 stars, not {value!r}")
            out[name] = stars
        elif name == "lyrics":
            if value is not None and not isinstance(value, str):
                raise ValueError(f"lyrics are text, not {value!r}")
            out[name] = lrc.tag_text(value)
        elif name == "mbids":
            out[name] = mbids_of(value)
        elif name == "cover":
            if value is not None and not isinstance(value, Picture):
                raise ValueError(f"a cover is a Picture, not {value!r}")
            out[name] = value if value is None or value.data else None
        elif name == "others":
            if isinstance(value, str | bytes) or not isinstance(value, Sequence):
                raise ValueError(f"others are a list of pictures, not {value!r}")
            if not all(isinstance(p, Picture) and p.data for p in value):
                raise ValueError(f"others are pictures with their bytes, not {value!r}")
            out[name] = tuple(value)
        else:
            raise ValueError(f"{name!r} isn't a field MusiKata writes")
    return out


def mbids_of(value: object) -> MusicBrainzIds:
    """MusicBrainz ids as a change sets them (R16.9): a MusicBrainzIds, or a dict of them by
    MBID_KEYS' names (the change history's, MusicBrainzIds.as_dict), each stripped, an artist's
    list of ids each once; None for none. Raises ValueError for another value, a key it doesn't
    know, or an id that isn't text."""
    if value is None:
        return MusicBrainzIds()
    if isinstance(value, MusicBrainzIds):
        value = value.as_dict()
    if not isinstance(value, Mapping):
        raise ValueError(f"MusicBrainz ids are a group of ids, not {value!r}")
    fields: dict[str, object] = {}
    for key, v in value.items():
        if key not in MBID_KEYS:
            raise ValueError(f"{key!r} isn't a MusicBrainz id MusiKata writes")
        if key in MBID_LISTS:
            if isinstance(v, str) or not isinstance(v, Sequence):
                raise ValueError(f"{key} is a list of ids, not {v!r}")
            if not all(isinstance(i, str) for i in v):
                raise ValueError(f"{key} holds ids, not {v!r}")
            fields[key] = parse.ids(v)
        elif v is None or isinstance(v, str):
            fields[key] = (v or "").strip()
        else:
            raise ValueError(f"{key} is an id, not {v!r}")
    return MusicBrainzIds(**fields)  # type: ignore[arg-type]


def _mbid_values(ids: MusicBrainzIds, key: str) -> list[str]:
    value = getattr(ids, key)
    return list(value) if key in MBID_LISTS else ([value] if value else [])


def _number(name: str, value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} is a whole number, not {value!r}")
    return value or None


def _year(value: object) -> tuple[int | None, str | None]:
    if value is None or value == "":
        return None, None
    if isinstance(value, int) and not isinstance(value, bool):
        year, date = parse.year_and_date(f"{value:04d}") if value >= 0 else (None, None)
    elif isinstance(value, str):
        year, date = parse.year_and_date(value)
    else:
        year, date = None, None
    if year is None:
        raise ValueError(f"a year is four digits or a date, not {value!r}")
    return year, date


def latin1_text(value: object) -> bool:
    """Whether a text field's value is held as Latin-1 when asked to be (A3.6): text beyond ASCII
    that Latin-1 can hold. Other text is written as Unicode whatever is asked."""
    if not isinstance(value, str) or value.isascii():
        return False
    try:
        value.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


def latin1_of(change: Change) -> tuple[str, ...]:
    """The text fields of a normalized change written as Latin-1 (`latin1_text`), in TEXT's
    order."""
    asked = cast(Sequence[str], change.get(LATIN1) or ())
    return tuple(f for f in TEXT if f in asked and f in change and latin1_text(change[f]))


def effective(change: Change, before: Tags) -> dict[str, object]:
    """What of a normalized change differs from the file as read (`before`): only that is
    written, so a field already as asked keeps its form. A year the file's full date already has
    keeps the date (R4.1). The pictures are always written: Tags doesn't hold their bytes. Text
    the file holds as it is asked but in another encoding (as Latin-1, asked as Unicode, or the
    other way, `latin1_of`) is written: its bytes change (R4.10)."""
    out: dict[str, object] = {}
    latin1 = latin1_of(change)
    for name, value in change.items():
        if name == LATIN1:
            continue
        if name in TEXT:
            if value == getattr(before, name) and (name in latin1) == (name in before.latin1):
                continue
        elif name == "year":
            year, date = _year_of(value)
            if (year, date) == (before.year, before.date) or (date is None and year == before.year):
                continue
        elif name == "rating":
            if value == (before.rating or 0):
                continue
        elif name not in PICTURES and value == getattr(before, name):
            continue
        out[name] = value
    if latin1 and any(f in out for f in latin1):
        out[LATIN1] = tuple(f for f in latin1 if f in out)
    return out


def expected(before: Tags, change: Change) -> Tags:
    """The tags the file should read back as once `change` (`effective`) is written. Whether it
    has a cover is left as it was: safe.py checks the pictures themselves. The text it writes is
    held as Latin-1 where the change asks it to be (`latin1_of`), as Unicode elsewhere."""
    fields: dict[str, object] = {}
    latin1 = latin1_of(change)
    fields["latin1"] = tuple(
        f for f in TEXT if (f in latin1) or (f in before.latin1 and f not in change)
    )
    for name, value in change.items():
        if name == LATIN1:
            continue
        if name == "year":
            fields["year"], fields["date"] = _year_of(value)
        elif name == "rating":
            fields["rating"] = value or None
        elif name not in PICTURES:
            fields[name] = value
    return replace(before, **fields)  # type: ignore[arg-type]


def differences(want: Tags, got: Tags, cover: bool = False) -> list[str]:
    """The fields that read back otherwise than written, by name; a rating cleared reads back as
    0 or none. `cover`: the cover changed, so whether there is one isn't compared here."""
    out = []
    for name in Tags.__dataclass_fields__:
        a, b = getattr(want, name), getattr(got, name)
        if name == "rating":
            a, b = a or None, b or None
        elif name == "has_cover" and cover:
            continue
        if a != b:
            out.append(name)
    return out


def _year_of(value: object) -> tuple[int | None, str | None]:
    """A normalized change's year: (year, full date or None)."""
    return cast(tuple[int | None, str | None], value)


def _date_text(value: object) -> str | None:
    year, date = _year_of(value)
    return date or (f"{year:04d}" if year else None)


def _pair(change: Change, before: Tags, number: str, total: str) -> tuple[int | None, int | None]:
    n = change[number] if number in change else getattr(before, number)
    t = change[total] if total in change else getattr(before, total)
    return n, t  # type: ignore[return-value]


def _values(value: object) -> list[str]:
    return [value] if isinstance(value, str) else []


# ---------- Vorbis comments (FLAC, Ogg, Opus) ----------


def vorbis(change: Change, before: Tags) -> dict[str, list[str]]:
    """The Vorbis comments a change rewrites: each key (upper-cased) with its new values, none to
    remove it, in whatever case the file has it. Track and disc are written as TRACKNUMBER and
    TRACKTOTAL (DISCNUMBER, DISCTOTAL), the older TOTALTRACKS and TOTALDISCS removed; a field's
    older keys (ALBUM ARTIST, YEAR, and DESCRIPTION when the comment goes) go with it, so they
    can't read back in its place. The rating is RATING and FMPS_RATING (R10.4); the MusicBrainz
    ids Picard's keys (R16.9, parse.MBID_VORBIS)."""
    out: dict[str, list[str]] = {}
    for name, key in parse.VORBIS.items():
        if name in change:
            out[key] = _values(change[name])
    if "albumartist" in change:
        out["ALBUM ARTIST"] = []
    if "comment" in change and change["comment"] is None:
        out["DESCRIPTION"] = []
    for number, total, keys in (
        ("track", "tracktotal", ("TRACKNUMBER", "TRACKTOTAL", "TOTALTRACKS")),
        ("disc", "disctotal", ("DISCNUMBER", "DISCTOTAL", "TOTALDISCS")),
    ):
        if number in change or total in change:
            n, t = _pair(change, before, number, total)
            out[keys[0]] = [str(n)] if n else []
            out[keys[1]] = [str(t)] if t else []
            out[keys[2]] = []
    if "year" in change:
        out["DATE"] = _values(_date_text(change["year"]))
        out["YEAR"] = []
    if "genres" in change:
        out["GENRE"] = list(change["genres"])  # type: ignore[call-overload]
    if "compilation" in change:
        out["COMPILATION"] = ["1"] if change["compilation"] else []
    if "rating" in change:
        stars = int(change["rating"])  # type: ignore[call-overload]
        out["RATING"] = [str(stars * 20)] if stars else []
        out["FMPS_RATING"] = [f"{stars / 5:.1f}"] if stars else []
    if "lyrics" in change:  # LYRICS, timed lyrics as LRC text (A7.6); the other spellings go
        out["LYRICS"] = _values(change["lyrics"])
        out.update(SYNCEDLYRICS=[], UNSYNCEDLYRICS=[])
    if "mbids" in change:  # R16.9: Picard's keys, a value per artist's id
        ids = cast(MusicBrainzIds, change["mbids"])
        for key, comment in parse.MBID_VORBIS.items():
            out[comment] = _mbid_values(ids, key)
    return out


# ---------- ID3v2 (MP3, WAV, AIFF) ----------


def id3(change: Change, before: Tags) -> dict[str, list[str]]:
    """The ID3v2 text frames a change rewrites: each frame id with its new texts, none to remove
    it. Track and disc are TRCK and TPOS as "4/10" ("4" without a total, "0/10" without a number);
    the year is TDRC, a full date when there is one, and Mutagen writes it as TYER and TDAT in
    ID3v2.3; the older TYER, TDAT and TIME go when it changes. The comment (COMM), the rating
    (POPM), the lyrics (USLT, SYLT: `id3_lyrics`), the MusicBrainz ids (TXXX, UFID: `id3_mbids`)
    and the cover (APIC) are write.py's, as frames of their own kind."""
    out: dict[str, list[str]] = {}
    for name, frame in parse.ID3.items():
        if name in change:
            out[frame] = _values(change[name])
    for number, total, frame in (("track", "tracktotal", "TRCK"), ("disc", "disctotal", "TPOS")):
        if number in change or total in change:
            n, t = _pair(change, before, number, total)
            out[frame] = [f"{n or 0}/{t}" if t else f"{n}"] if n or t else []
    if "year" in change:
        out["TDRC"] = _values(_date_text(change["year"]))
        out.update(TYER=[], TDAT=[], TIME=[])
    if "genres" in change:
        out["TCON"] = list(change["genres"])  # type: ignore[call-overload]
    if "compilation" in change:
        out["TCMP"] = ["1"] if change["compilation"] else []
    return out


def id3_mbids(change: Change) -> tuple[dict[str, list[str]], str | None]:
    """The MusicBrainz ids a change writes into an ID3 tag (R16.9), as Picard writes them: each
    TXXX frame's description with its ids (none to remove it; several artists' as several
    values), and the recording's id for the UFID frame of parse.MBID_UFID (None to remove it).
    Nothing when the change doesn't name them."""
    if "mbids" not in change:
        return {}, None
    ids = cast(MusicBrainzIds, change["mbids"])
    texts = {desc: _mbid_values(ids, key) for key, desc in parse.MBID_TXXX.items()}
    return texts, ids.recording or None


def id3_lyrics(change: Change) -> tuple[str | None, list[tuple[str, int]] | None]:
    """The lyrics a change writes into an ID3 tag (A7.6): USLT's text (the lyrics as written, LRC
    text when timed, which reads back timed, R17.1) and, for timed lyrics, SYLT's lines (text,
    milliseconds) for players that read only SYLT; (None, None) removes both."""
    text = change.get("lyrics")
    words = text if isinstance(text, str) else None
    return words, lrc.sylt_of(words)


def popm(stars: int) -> int:
    """R10.4's POPM value for 0 to 5 stars."""
    return POPM_VALUES[stars]


MUSIKATA_SCALE = "musikata"  # R10.4.1's setting: MusiKata's own POPM scale


def musikata_popm(stars: int) -> int:
    """MusiKata's own POPM value for 0 to 5 stars (R10.4.1): stars times 51, as
    parse.musikata_popm_stars reads it."""
    return stars * 51


def id3v23_genres(genres: Sequence[str]) -> list[str]:
    """TCON's text in ID3v2.3, which holds one value: the genres joined with "; " (R9.2)."""
    return ["; ".join(genres)] if genres else []


V24_ONLY_CONVERTED = ("TDRC", "TDOR", "TIPL", "TMCL")  # Mutagen turns these into ID3v2.3's own


def id3_frame_to(frame: bytes, source: int, target: int) -> bytes | None:
    """An ID3v2 frame Mutagen doesn't know, as its raw bytes in ID3v2.`source`, made a frame of
    ID3v2.`target` (3 or 4), so a file written in the other version keeps it (R4.1.1): its size
    as that version writes sizes, its status flags moved to where that version keeps them. None
    when it can't be: a v2.2 frame (three-letter ids no later version has), or one compressed,
    encrypted or grouped, whose layout the two versions don't share."""
    if source == target:
        return frame
    if source not in (3, 4) or target not in (3, 4) or len(frame) < 10:
        return None
    fid, size, status, fmt = frame[:4], frame[4:8], frame[8], frame[9]
    if fmt or not re.fullmatch(rb"[A-Z0-9]{4}", fid):
        return None
    n = _synchsafe(size) if source == 4 else int.from_bytes(size, "big")
    if n != len(frame) - 10:
        return None
    if target == 4:
        size_out = bytes((n >> s) & 0x7F for s in (21, 14, 7, 0))
        status_out = (status >> 1) & 0x70  # 2.3's 0x80, 0x40, 0x20 are 2.4's 0x40, 0x20, 0x10
    else:
        size_out = n.to_bytes(4, "big")
        status_out = (status << 1) & 0xE0
    return fid + size_out + bytes([status_out, 0]) + frame[10:]


def _synchsafe(b: bytes) -> int:
    return (b[0] & 127) << 21 | (b[1] & 127) << 14 | (b[2] & 127) << 7 | (b[3] & 127)


# ---------- MP4 ----------


def mp4(change: Change, before: Tags) -> dict[str, object]:
    """The MP4 atoms a change rewrites, each with its new value as Mutagen takes it, None to
    remove it: text atoms a list of strings, trkn and disk a list of one (number, total) pair, 0
    for either missing, cpil True, ©gen one value per genre, the rating the freeform atom
    `MP4_RATING` as a list of bytes (20 to 100, R10.4), the lyrics ©lyr (A7.6), the MusicBrainz
    ids Picard's freeform atoms (R16.9), each a list of bytes. A freeform atom (`----:`) replaces
    one of its name in any case."""
    out: dict[str, object] = {}
    for name, atom in parse.MP4.items():
        if name in change:
            out[atom] = _values(change[name]) or None
    for number, total, atom in (("track", "tracktotal", "trkn"), ("disc", "disctotal", "disk")):
        if number in change or total in change:
            n, t = _pair(change, before, number, total)
            out[atom] = [(n or 0, t or 0)] if n or t else None
    if "year" in change:
        out["\xa9day"] = _values(_date_text(change["year"])) or None
    if "genres" in change:
        out["\xa9gen"] = list(change["genres"]) or None  # type: ignore[call-overload]
    if "compilation" in change:
        out["cpil"] = True if change["compilation"] else None
    if "rating" in change:
        stars = int(change["rating"])  # type: ignore[call-overload]
        out[MP4_RATING] = [str(stars * 20).encode()] if stars else None
    if "lyrics" in change:
        out["\xa9lyr"] = _values(change["lyrics"]) or None
    if "mbids" in change:  # R16.9: Picard's freeform atoms, a value per artist's id
        ids = cast(MusicBrainzIds, change["mbids"])
        for key, name in parse.MBID_MP4.items():
            values = [v.encode() for v in _mbid_values(ids, key)]
            out[f"----:com.apple.iTunes:{name}"] = values or None
    return out


# ---------- pictures ----------


def pictures_after(before: Sequence[Picture], change: Change, typed: bool) -> list[Picture]:
    """A song's pictures once `change` is written: its front cover set (`cover`, a Picture) or
    removed (None), first, and its other pictures (`others`) as given; what the change doesn't
    name as it was, the front cover still first. `typed`: the kind numbers its pictures (ID3,
    FLAC, Vorbis comments), so each front cover gives way to a new one; MP4's covr doesn't, so its
    first, the one shown as the cover (R5.1), does."""
    fronts = [p for p in before if p.type == FRONT] if typed else list(before[:1])
    rest = others_of(before, typed)
    if "cover" in change:
        cover = cast(Picture | None, change["cover"])
        fronts = [cover] if cover is not None else []
    if "others" in change:
        rest = list(cast(Sequence[Picture], change["others"]))
    return fronts + rest


def others_of(pictures: Sequence[Picture], typed: bool) -> list[Picture]:
    """A song's pictures but its front cover (R5.3's "other embedded images"): where the kind
    numbers its pictures (`typed`), those that aren't front covers; in MP4's covr, all but the
    first."""
    return [p for p in pictures if p.type != FRONT] if typed else list(pictures[1:])


def cover_of(pictures: Sequence[Picture], typed: bool) -> Picture | None:
    """The picture a cover set or removed replaces (`pictures_after`): where the kind numbers its
    pictures (`typed`), its first front cover; in MP4's covr, its first picture. None: none."""
    if typed:
        return next((p for p in pictures if p.type == FRONT), None)
    return pictures[0] if pictures else None


def image_mime(data: bytes) -> str:
    """A cover's MIME type from its bytes, for a cover kept without one (the change history keeps
    only the bytes, A3.5): PNG, GIF and WebP by their marks, else JPEG."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def image_size(data: bytes) -> tuple[int, int, int]:
    """A PNG's or a JPEG's width, height and bits per pixel, as FLAC's picture block records
    them; zeros for another kind of image, or one that can't be read."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 26:
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(data[25], 0)
        w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        return w, h, data[24] * channels
    if data[:2] == b"\xff\xd8":
        pos = 2
        while pos + 4 <= len(data) and data[pos] == 0xFF:
            marker, n = data[pos + 1], int.from_bytes(data[pos + 2 : pos + 4], "big")
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                if pos + 10 > len(data):
                    break
                h = int.from_bytes(data[pos + 5 : pos + 7], "big")
                w = int.from_bytes(data[pos + 7 : pos + 9], "big")
                return w, h, data[pos + 4] * data[pos + 9]
            pos += 2 + n
    return 0, 0, 0


# ---------- a WAV's RIFF INFO ----------

# R4.1's fields as RIFF INFO ids (parse._INFO, the other way)
INFO = {"title": ("INAM",), "artist": ("IART",), "album": ("IPRD",), "genres": ("IGNR",),
        "year": ("ICRD",), "track": ("ITRK", "IPRT"), "comment": ("ICMT",),
        "composer": ("ICMP",)}  # fmt: skip
OWN_INFO = frozenset(i for ids in INFO.values() for i in ids)  # MusiKata's own (`OWN_ID3`'s)


def info(change: Change) -> dict[str, str | None]:
    """The RIFF INFO values a change rewrites in a WAV that has an INFO chunk, by id: None
    removes one. As for an ID3v1 tag (R4.7.2), an INFO chunk already there is kept in step with
    the ID3 tag, so neither reads back in the other's place; none is added."""
    out: dict[str, str | None] = {}
    for name, ids in INFO.items():
        if name not in change:
            continue
        value = change[name]
        if name == "genres":
            text = "; ".join(cast(Sequence[str], value)) or None
        elif name == "year":
            text = _date_text(value)
        elif name == "track":
            text = str(value) if value else None
        else:
            text = value if isinstance(value, str) else None
        out.update(dict.fromkeys(ids, text))
    return out


def riff_info_edit(body: bytes, values: Mapping[str, str | None]) -> bytes:
    """A LIST chunk's body ("INFO" and its sub-chunks) with each sub-chunk `values` names given
    its new text (UTF-8, NUL-ended, padded to even) or, for None, taken out; the others, and
    whatever follows a sub-chunk cut short, kept as they were. None is added."""
    out = bytearray(body[:4])
    pos = 4
    while pos + 8 <= len(body):
        sid = body[pos : pos + 4].decode("latin-1")
        n = int.from_bytes(body[pos + 4 : pos + 8], "little")
        end = pos + 8 + n + (n & 1)
        if end > len(body):
            break
        if sid in values:
            text = values[sid]
            if text is not None:
                data = text.encode("utf-8") + b"\x00"
                out += body[pos : pos + 4] + len(data).to_bytes(4, "little") + data
                out += b"\x00" * (len(data) & 1)
        else:
            out += body[pos:end]
        pos = end
    out += body[pos:]
    return bytes(out)
