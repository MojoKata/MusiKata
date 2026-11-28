"""AcoustID (R16.1, R16.6, A7.3): which recordings a fingerprint is. All it is sent is what R16.1
says: the file's audio fingerprint and its length, with MusiKata's application key, which names
the application, not the user (A7.3).

The fingerprint is made by Chromaprint's `fpcalc`, and the key filled in, with Identify by sound
(R16.6): until then APPLICATION_KEY is empty, and a lookup fails at once with a message, sending
nothing. Answers are read in the shapes AcoustID gives: results with no recordings (a fingerprint
it knows but can't name), recordings with no title or artists, a length missing, and its own
errors (`"status": "error"`) beside an HTTP 400."""

from __future__ import annotations

from dataclasses import dataclass

from musikata_core.online import http

SERVICE = "acoustid"
HOST = http.HOSTS[SERVICE]
# MusiKata's application key (A7.3), kept in the source as AcoustID intends; Identify by sound
# (R16.6) fills it in
APPLICATION_KEY = ""
META = "recordings releasegroups compress"  # what each result names: recordings and their albums


def lookup_request(fingerprint: str, length: float, key: str = APPLICATION_KEY) -> http.Request:
    """The lookup of `fingerprint` of a file `length` seconds long (whole seconds, as fpcalc
    gives it)."""
    return http.Request(SERVICE, "/v2/lookup", (
        ("client", key), ("meta", META), ("duration", str(round(length))),
        ("fingerprint", fingerprint), ("format", "json"),
    ))  # fmt: skip


@dataclass(frozen=True)
class Album:
    """A release group a recording is on: its id, title and type ("Album", "Single", …)."""

    id: str
    title: str
    type: str


@dataclass(frozen=True)
class Recording:
    """A recording a fingerprint is: its MusicBrainz id, title, length in seconds (None when
    unknown), its artists' names and the albums it is on."""

    id: str
    title: str
    length: float | None
    artists: tuple[str, ...]
    albums: tuple[Album, ...]


@dataclass(frozen=True)
class Match:
    """One of AcoustID's results: its id, how sure it is (0 to 1) and the recordings it names."""

    id: str
    score: float
    recordings: tuple[Recording, ...]


class Refused(http.Unreadable):
    """AcoustID's own error (`"status": "error"`): its code and message."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"AcoustID's error {code}: {message}")
        self.code, self.message = code, message


def _recording(value: dict[str, object]) -> Recording:
    return Recording(
        http.text(value, "id"),
        http.text(value, "title"),
        http.number(value, "duration"),
        tuple(n for n in (http.text(a, "name") for a in http.items(value, "artists")) if n),
        tuple(
            Album(http.text(g, "id"), http.text(g, "title"), http.text(g, "type"))
            for g in http.items(value, "releasegroups")
            if http.text(g, "id")
        ),
    )


def parse_lookup(body: bytes) -> list[Match]:
    """The results of a lookup, surest first; Refused for AcoustID's own error, Unreadable when
    the answer is neither."""
    answer = http.json_of(body)
    status = http.text(answer, "status")
    if status == "error":
        error = http.group(answer, "error")
        raise Refused(int(http.number(error, "code") or 0), http.text(error, "message"))
    if status != "ok":
        raise http.Unreadable(f"the lookup's status is {status!r}")
    found = [
        Match(
            http.text(r, "id"),
            http.number(r, "score") or 0.0,
            tuple(_recording(x) for x in http.items(r, "recordings") if http.text(x, "id")),
        )
        for r in http.items(answer, "results")
    ]
    return sorted(found, key=lambda m: -m.score)


def lookup(
    client: http.Client,
    fingerprint: str,
    length: float,
    cancel: http.Cancel | None = None,
    key: str = APPLICATION_KEY,
) -> http.Result[list[Match]]:
    """The recordings `fingerprint` may be, surest first, or why there are none (R16.7; R16.6's
    "Not recognised" is a result naming no recording). Without an application key, nothing is
    sent."""
    if not key:
        return http.failed(http.NO_KEY, HOST)
    got = client.get(lookup_request(fingerprint, length, key), cancel)
    if got.failure is not None:
        if got.failure.kind == http.REFUSED and got.failure.body:
            return http.failed(http.REFUSED, HOST, detail=_said(got.failure.body))
        return http.Result(failure=got.failure)
    assert got.value is not None
    try:
        matches = parse_lookup(got.value)
    except Refused as e:
        return http.failed(http.REFUSED, HOST, detail=str(e))
    except http.Unreadable as e:
        return http.failed(http.BROKEN, HOST, detail=str(e))
    if not any(m.recordings for m in matches):
        return http.failed(http.NOT_FOUND, HOST)
    return http.Result(matches)


def _said(body: bytes) -> str:
    """What AcoustID said of a request it refused, in its own words when it gave them."""
    try:
        parse_lookup(body)
    except Refused as e:
        return str(e)
    except http.Unreadable:
        pass
    return "refused, without its own error"
