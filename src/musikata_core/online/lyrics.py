"""Lyrics found online (R17.4, A7.6): the steps Find online… and an album's Find lyrics take
through the client, as plain functions over plain data.

1. `find`: LRCLIB's `get` with the song's artist, title, album and length, which finds the exact
   song; when it has nothing (or the length isn't known), its `search` for the near matches
   (A7.6). A failure is the client's (R16.7, in its words); nothing found says so by the song.
2. `ordered`: what was found as the versions the dialog lists (`Version`): timed ones first, then
   plain ones, then those LRCLIB marks instrumental, each kind's nearest the song's length first
   and otherwise in LRCLIB's order; a record holding nothing (no lyrics and not instrumental) is
   passed by, and one holding the same text as one before it is listed once.
3. `Version.text`: what saving it writes: the timed lyrics as LRC, else the plain ones, and for an
   instrumental `MARK`, which R17.2 reads as "Instrumental": never empty lyrics, which would read
   as none.

What is sent is R16.1's and nothing else (the artist, title, album and length of one song), and
the dialogs say so in their footers (`SENDS`, `SENT`, R16.3); R16.2's question is covers.question
in these words."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from musikata_core import lyrics
from musikata_core.online import covers, http, lrclib
from musikata_core.settings import Online

SERVICES = (lrclib.SERVICE,)  # what finding lyrics asks (R16.1)
SENDS = "Finding lyrics sends the artist, title, album and length to lrclib.net; nothing else"
SENT = "Sent: the artist, title, album and length to lrclib.net"
SENT_MANY = "Sent: each song's artist, title, album and length to lrclib.net"
# a version's kind, its pill's word (Chip.qml), and the pill's tooltip
TIMED, PLAIN, INSTRUMENTAL = "Timed", "Plain", "Instrumental"
TIPS = {
    TIMED: "Timed lyrics: each line followed as the song plays",
    PLAIN: "Plain lyrics: no times, scrolled by hand",
    INSTRUMENTAL: "LRCLIB marks this song instrumental: it has no words",
}
_RANK = {TIMED: 0, PLAIN: 1, INSTRUMENTAL: 2}
MARK = "[Instrumental]"  # an instrumental saved: R17.2 shows "Instrumental" (lyrics.is_mark)
NEAR = 3.0  # seconds: a version this near the song's length is listed first among its kind (A7.4)
FIRST = 2  # the first lines a version shows


@dataclass(frozen=True)
class Asked:
    """A song as it is looked up: its artist, title, album and length in seconds (None: not
    known)."""

    artist: str
    title: str
    album: str = ""
    length: float | None = None


@dataclass(frozen=True)
class Version:
    """Lyrics found for a song: LRCLIB's record, its kind (TIMED, PLAIN, INSTRUMENTAL), the text
    saving it writes, and its first lines with words."""

    found: lrclib.Lyrics
    kind: str
    text: str
    first: tuple[str, ...] = ()

    @property
    def tip(self) -> str:
        """What its pill's tooltip says of its kind."""
        return TIPS[self.kind]


def question(online: Online) -> covers.Question | None:
    """R16.2's question before lyrics are looked up while lookups, or LRCLIB's own switch, are
    off; None when it may ask."""
    return covers.question(online, SERVICES, SENDS)


def first_lines(text: str, n: int = FIRST) -> tuple[str, ...]:
    """The first `n` lines with words of lyrics, timed or plain, as they are shown."""
    return tuple(line.text for line in lyrics.parse(text).lines if line.text)[:n]


def version_of(found: lrclib.Lyrics) -> Version | None:
    """A record as the version the dialog lists: instrumental when LRCLIB marks it so or its
    lyrics only say so; timed when it has timed lyrics with words, else plain; None when it holds
    nothing."""
    timed = lyrics.tag_text(found.timed)
    plain = lyrics.tag_text(found.plain)
    if found.instrumental:
        return Version(found, INSTRUMENTAL, MARK)
    if timed is not None:
        read = lyrics.parse(timed)
        if read.timed and not read.empty:
            if read.instrumental:
                return Version(found, INSTRUMENTAL, MARK)
            return Version(found, TIMED, timed, first_lines(timed))
    read = lyrics.parse(plain or "")
    if plain is None or read.empty:
        return None
    if read.instrumental:
        return Version(found, INSTRUMENTAL, MARK)
    # plain lyrics in LRC form count as timed (R17.1)
    return Version(found, TIMED if read.timed else PLAIN, plain, first_lines(plain))


def _near(version: Version, length: float | None) -> bool:
    got = version.found.length
    return length is not None and got is not None and abs(got - length) <= NEAR


def ordered(found: Sequence[lrclib.Lyrics], length: float | None = None) -> list[Version]:
    """The records found as the versions listed (R17.4): timed first, then plain, then
    instrumental; within a kind, those within NEAR seconds of the song's `length` first, the rest
    in LRCLIB's order. A record holding nothing is passed by; the same text twice is listed
    once."""
    seen: set[str] = set()
    out: list[Version] = []
    for record in found:
        version = version_of(record)
        if version is None or version.text in seen:
            continue
        seen.add(version.text)
        out.append(version)
    return sorted(out, key=lambda v: (_RANK[v.kind], not _near(v, length)))


def no_lyrics(asked: Asked) -> str:
    """R16.7's words when LRCLIB has nothing for the song."""
    by = f" by {asked.artist}" if asked.artist else ""
    return f"No lyrics found for {asked.title or 'this song'}{by}"


def find(
    client: http.Client, asked: Asked, cancel: http.Cancel | None = None
) -> http.Result[list[Version]]:
    """The versions LRCLIB has for the song, `ordered`: `get`'s exact song when it has one,
    else `search`'s near matches (A7.6); or why there are none (R16.7)."""
    cancel = cancel or http.Cancel()
    if not asked.title.strip():
        return http.failed(http.NOT_FOUND, lrclib.HOST, "This song has no title to look up")
    if asked.length is not None and asked.length > 0:
        got = lrclib.get(client, asked.artist, asked.title, asked.album, asked.length, cancel)
        # a song `get` hasn't, an answer it can't read or a request it refuses: searched for
        if got.failure is not None and covers.gives_up(got.failure):
            return http.Result(failure=got.failure)
        if got.value is not None:
            exact = ordered([got.value], asked.length)
            if exact:
                return http.Result(exact)
    near = lrclib.search(client, asked.artist, asked.title, asked.album, cancel)
    if near.failure is not None:
        if near.failure.kind == http.NOT_FOUND:
            return http.failed(http.NOT_FOUND, lrclib.HOST, no_lyrics(asked))
        return http.Result(failure=near.failure)
    assert near.value is not None
    versions = ordered(near.value, asked.length)
    if not versions:
        return http.failed(http.NOT_FOUND, lrclib.HOST, no_lyrics(asked))
    return http.Result(versions)
