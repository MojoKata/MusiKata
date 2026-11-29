"""What MusiKata reads from a song's file: R4.1's fields under one name for every kind, and what
the audio is (A3.2)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MusicBrainzIds:
    """The MusicBrainz ids a song's tags hold (R16.9, A7.4), as MusicBrainz Picard writes them: the
    release's (`album`), its release group's, its credited artists' (`albumartist`), the track's
    credited artists' (`artist`), the recording's and the release's track's; "" or () for one the
    file hasn't. Read and written whole: a save that names them writes each and removes those
    left empty (R4.1.1 keeps them otherwise)."""

    album: str = ""
    releasegroup: str = ""
    albumartist: tuple[str, ...] = ()
    artist: tuple[str, ...] = ()
    recording: str = ""
    releasetrack: str = ""

    def __bool__(self) -> bool:
        return any(getattr(self, k) for k in MBID_KEYS)

    def as_dict(self) -> dict[str, object]:
        """The ids it holds, by MBID_KEYS' names, a list for those of several artists: what the
        change history keeps (A3.5)."""
        out: dict[str, object] = {}
        for k in MBID_KEYS:
            value = getattr(self, k)
            if value:
                out[k] = list(value) if k in MBID_LISTS else value
        return out


MBID_KEYS = ("album", "releasegroup", "albumartist", "artist", "recording", "releasetrack")
MBID_LISTS = ("albumartist", "artist")  # ids of several artists each


@dataclass(frozen=True)
class Tags:
    """R4.1's fields as read. A field the file doesn't hold is None (or empty, for genres).
    `lyrics`: the lyrics its tags hold (R17.1), as lyrics.tag_text gives them: ID3's USLT, or its
    SYLT as LRC text; Vorbis' LYRICS; MP4's ©lyr (lyrics.chosen_tag). `mbids`: the MusicBrainz
    ids Picard's frames hold (MusicBrainzIds, R16.9). `latin1`: the text fields an
    ID3 tag holds as Latin-1 (its encoding 0) beyond ASCII, whose text is then its bytes exactly, a
    character a byte (A3.6); it isn't a field, and two Tags of the same values are equal whatever
    their text's encoding."""

    title: str | None = None
    artist: str | None = None
    album: str | None = None
    albumartist: str | None = None
    track: int | None = None
    tracktotal: int | None = None
    disc: int | None = None
    disctotal: int | None = None
    year: int | None = None
    date: str | None = None  # the full date, when the file has more than a year ("2003-05-01")
    genres: tuple[str, ...] = ()
    composer: str | None = None
    comment: str | None = None
    compilation: bool = False
    rating: int | None = None  # 0 to 5 stars (R10); None: none in the file
    artistsort: str | None = None
    albumartistsort: str | None = None
    albumsort: str | None = None
    rg_track_gain: float | None = None  # ReplayGain, dB and peak (R7.5)
    rg_track_peak: float | None = None
    rg_album_gain: float | None = None
    rg_album_peak: float | None = None
    has_cover: bool = False
    lyrics: str | None = None
    mbids: MusicBrainzIds = MusicBrainzIds()  # R16.9: shown nowhere, written by Look up tags
    latin1: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class AudioInfo:
    """What the audio is: its kind (R2.2), length, bit rate, sample rate and channels, and its
    bit depth where the format has one (FLAC, WAV, AIFF, ALAC, WavPack; 0 for a lossy one: Now
    Playing's chips, R11.4.1)."""

    kind: str
    length: float
    bitrate: int
    sample_rate: int
    channels: int
    bits: int = 0


@dataclass(frozen=True)
class Picture:
    """A picture embedded in a song (R5.1): its type as ID3 and FLAC number them (3 is the front
    cover; None when the format has no types, as MP4's covr), its MIME type as the file gives it
    (it may be wrong or empty), and its bytes; and its description, where the format has one (ID3
    and FLAC: what tells two of a song's pictures apart, kept when it is written back), which two
    pictures' being the same doesn't depend on."""

    type: int | None
    mime: str
    data: bytes
    desc: str = field(default="", compare=False)
