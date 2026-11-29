"""LRCLIB (R16.1, R17.4, A7.6): `get`, the lyrics of the one song that has the artist, title, album
and length given, and `search`, its near matches by artist, title and album. All it is sent is what
R16.1 says: the artist, title, album and length of one song.

Each record is read in the shapes LRCLIB gives: timed lyrics (LRC text, which `lyrics` parses) or
plain ones or neither, an instrumental with no lyrics at all, a length as a whole number or a
fraction, fields missing or `null`, text in any script. Choosing among them, and saving, are R17.4's
and come with Find online."""

from __future__ import annotations

from dataclasses import dataclass

from musikata_core.online import http

SERVICE = "lrclib"
HOST = http.HOSTS[SERVICE]


def _fields(artist: str, title: str, album: str) -> list[tuple[str, str]]:
    fields = [("artist_name", artist.strip()), ("track_name", title.strip())]
    if album.strip():
        fields.append(("album_name", album.strip()))
    return fields


def get_request(artist: str, title: str, album: str, length: float) -> http.Request:
    """`get`: the song with this artist, title, album (left out when there is none) and length,
    in whole seconds as LRCLIB matches it (A7.6)."""
    fields = _fields(artist, title, album) + [("duration", str(round(length)))]
    return http.Request(SERVICE, "/api/get", tuple(fields))


def search_request(artist: str, title: str, album: str) -> http.Request:
    """`search`: the songs near this artist, title and album (A7.6)."""
    return http.Request(SERVICE, "/api/search", tuple(_fields(artist, title, album)))


@dataclass(frozen=True)
class Lyrics:
    """One song's lyrics as LRCLIB has them: its id, title, artist, album, length in seconds (None
    when it gives none), whether it is an instrumental, and its plain and timed (LRC) lyrics, ""
    for each it hasn't."""

    id: str
    title: str
    artist: str
    album: str
    length: float | None
    instrumental: bool
    plain: str
    timed: str


def _lyrics(value: object) -> Lyrics:
    return Lyrics(
        http.text(value, "id"),
        http.text(value, "trackName"),
        http.text(value, "artistName"),
        http.text(value, "albumName"),
        http.number(value, "duration"),
        isinstance(value, dict) and value.get("instrumental") is True,
        _lines(value, "plainLyrics"),
        _lines(value, "syncedLyrics"),
    )


def _lines(value: object, key: str) -> str:
    """Lyrics' text as given, its line ends made "\\n" and its blank ends trimmed."""
    found = value.get(key) if isinstance(value, dict) else None
    if not isinstance(found, str):
        return ""
    return found.replace("\r\n", "\n").replace("\r", "\n").strip("\n ")


def parse_get(body: bytes) -> Lyrics:
    """The song `get` found; Unreadable when the answer isn't a song's."""
    answer = http.json_of(body)
    if not isinstance(answer, dict) or not http.text(answer, "id"):
        raise http.Unreadable("no song in the answer")
    return _lyrics(answer)


def parse_search(body: bytes) -> list[Lyrics]:
    """The songs `search` found, as LRCLIB ordered them; Unreadable when the answer isn't a
    list."""
    answer = http.json_of(body)
    if not isinstance(answer, list):
        raise http.Unreadable("the search's answer isn't a list")
    return [_lyrics(x) for x in answer if isinstance(x, dict) and http.text(x, "id")]


def get(
    client: http.Client,
    artist: str,
    title: str,
    album: str,
    length: float,
    cancel: http.Cancel | None = None,
) -> http.Result[Lyrics]:
    """The lyrics of exactly this song, or why there are none (R16.7: LRCLIB not having it is
    nothing found)."""
    return http.parsed(
        client.get(get_request(artist, title, album, length), cancel), parse_get, HOST
    )


def search(
    client: http.Client, artist: str, title: str, album: str, cancel: http.Cancel | None = None
) -> http.Result[list[Lyrics]]:
    """The songs near this one, or why there are none (R16.7)."""
    got = http.parsed(client.get(search_request(artist, title, album), cancel), parse_search, HOST)
    if got.failure is None and not got.value:
        return http.failed(http.NOT_FOUND, HOST)
    return got
