"""The one client every lookup goes through (A7.1, A7.2), run on the thread pool (A1.3).

A service module turns what it looks up into a `Request` (its service, path and query: what R16.1
says it sends and nothing else, R16.3), and `Client.get` gives back a `Result`: the answer's bytes,
or a `Failure` in R16.7's words; `Client.download` gives a large answer to a writer a part at a
time, as it comes (a release's build, R1.9). In order, `get`:

1. asks the gate it is given: the lookups' (`Gate`, R16.2, R13.10), so nothing is requested while
   Allow online lookups is off or the service's own switch is, and this is the one place that asks;
   GitHub, which only the update check asks (musikata_core.update, R1.9), is never a lookup's, and
   the check's own client lets only it through;
2. reads the cache (`cache.Cache`, A7.7): an answer fetched in the last 30 days is given again;
3. waits its turn at the host (`Limiter`): one request at a time, at the service's pace;
4. asks over HTTPS, with certificates checked against the system's trust store (`truststore`), the
   request naming MusiKata and its version, never the user (`USER_AGENT`);
5. on a `503` or `429`, waits as `Retry-After` says, or 1, 2, 4 … seconds, and asks again; a wait
   past a minute gives up (R16.7); a host that says its limit for this network is used up
   (`X-RateLimit-Remaining: 0`, GitHub's) gives up at once (`LIMITED`).

Every wait ends at once when the lookup is cancelled (`Cancel`), the request itself included: it
runs on a thread of its own, and a cancelled lookup doesn't wait for its answer. Nothing escapes
`get` as an exception: whatever goes wrong is a Failure, and a line in the log.

The network is a thin edge passed in (`Transport`): tests give recorded answers, and the clock and
the waits are given too, so a test moves the clock instead of sleeping (A7.8). The functions below
(`json_of`, `group`, `items`, `text`, `number`) read a service's JSON in the shapes it comes in:
a field missing, `null` or of another type reads as nothing, never as an error."""

from __future__ import annotations

import email.message
import email.utils
import json
import logging
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from http.client import HTTPMessage
from typing import IO, Any, Protocol

from musikata_core import __version__
from musikata_core.clock import Clock, SystemClock
from musikata_core.settings import SERVICES as SERVICE_NAMES
from musikata_core.settings import Online

log = logging.getLogger(__name__)

# A7.2: the application and where to reach its maintainers, nothing about the user (R16.3)
USER_AGENT = f"MusiKata/{__version__} ( https://github.com/MojoKata/MusiKata )"
# R16.1's services: the lookups, by the names Settings keeps their switches under
# (settings.SERVICES), and GitHub, asked only for MusiKata's latest release (R1.9)
HOSTS = {
    "musicbrainz": "musicbrainz.org",
    "coverartarchive": "coverartarchive.org",
    "acoustid": "api.acoustid.org",
    "lrclib": "lrclib.net",
    "github": "api.github.com",
}
assert set(HOSTS) == {*SERVICE_NAMES, "github"}
# A7.2: the least time between the starts of two requests to a host, in seconds; every host is
# asked one request at a time. MusicBrainz one a second, AcoustID three a second, as their rules
# say; the Cover Art Archive, LRCLIB and GitHub one at a time.
PACES = {
    "musicbrainz.org": 1.0,
    "api.acoustid.org": 1 / 3,
    "coverartarchive.org": 0.0,
    "lrclib.net": 0.0,
    "api.github.com": 0.0,
}
TIMEOUT = 30.0  # seconds a service has to answer before it "doesn't answer" (R16.7)
FIRST_WAIT = 1.0  # after a 503 or 429 without Retry-After; doubled each time (A7.2)
LONGEST_WAIT = 60.0  # a wait longer than this gives up instead (A7.2)
MOST_TRIES = 7  # a first request and six more: 1 + 2 + 4 + 8 + 16 + 32 seconds' waits
MOST_BYTES = 64_000_000  # an answer larger than this is broken (a cover's original is far less)
MOST_DOWNLOAD = 2_000_000_000  # a download larger than this is broken (a build is a few hundred MB)
PART = 1 << 16  # the bytes a download is read and written in at a time

# R16.7's failures, as Failure.kind
OFF = "off"  # Allow online lookups, or the service's own switch, is off (R16.2)
NO_KEY = "no key"  # AcoustID without MusiKata's application key (A7.3)
OFFLINE = "offline"  # no network: the host couldn't be reached
NO_ANSWER = "no answer"  # the service didn't answer in time, failed, or stayed busy
REFUSED = "refused"  # the service answered that it won't (a 4xx but 404 and 429)
NOT_FOUND = "not found"  # the service has nothing for it
LIMITED = "limited"  # the host's limit for this network is used up for now (GitHub's, R1.9)
BROKEN = "broken"  # the answer couldn't be read
CANCELLED = "cancelled"


@dataclass(frozen=True)
class Failure:
    """Why a lookup gave nothing (R16.7): its `kind` (OFF … CANCELLED), the host, `message` (what
    the dialog says, when the caller knows better than the kind: "No release matches …"), `detail`
    for the log, and the service's own answer, if it gave one (`body`)."""

    kind: str
    host: str
    message: str = ""
    detail: str = ""
    body: bytes = field(default=b"", repr=False)

    @property
    def text(self) -> str:
        """What the dialog says, in R16.7's words."""
        if self.message:
            return self.message
        h = self.host
        return {
            OFF: f"Lookups from {h} are off in Settings, so nothing was sent.",
            NO_KEY: f"This MusiKata has no key for {h}, so it can't ask it.",
            OFFLINE: f"Couldn't reach {h}. Check the connection and try again.",
            NO_ANSWER: f"{h} didn't answer. Try again later.",
            REFUSED: f"{h} refused the request.",
            NOT_FOUND: f"{h} found nothing.",
            LIMITED: f"{h} is limiting how often it is asked from this network. Try again later.",
            BROKEN: f"{h}'s answer couldn't be read. Try again later.",
            CANCELLED: "Cancelled.",
        }.get(self.kind, f"The lookup from {h} failed.")


@dataclass(frozen=True)
class Result[T]:
    """A lookup's outcome: its `value`, or its `failure` (exactly one of the two)."""

    value: T | None = None
    failure: Failure | None = None

    @property
    def ok(self) -> bool:
        return self.failure is None


def failed(kind: str, host: str, message: str = "", detail: str = "") -> Result[Any]:
    """A Result of a Failure."""
    return Result(failure=Failure(kind, host, message, detail))


@dataclass(frozen=True)
class Request:
    """What is asked of a service: the service (a key of HOSTS), the path with its parts already
    quoted, and the query's fields in order; `image` for a picture (kept as a file, A7.7);
    `download` for a file's own bytes (a release's build, R1.9). The URL is always HTTPS to the
    service's own host."""

    service: str
    path: str
    query: tuple[tuple[str, str], ...] = ()
    image: bool = False
    download: bool = False

    @property
    def host(self) -> str:
        return HOSTS[self.service]

    @property
    def url(self) -> str:
        query = urllib.parse.urlencode(self.query) if self.query else ""
        return f"https://{self.host}{self.path}" + (f"?{query}" if query else "")

    @property
    def headers(self) -> dict[str, str]:
        """Everything sent beside the URL: MusiKata's name (A7.2) and what it accepts."""
        accept = ("image/*" if self.image else "application/octet-stream" if self.download
                  else "application/json")  # fmt: skip
        return {"User-Agent": USER_AGENT, "Accept": accept}


# ---------- the gate (R16.2, R13.10) ----------


class Gate:
    """Whether a service may be asked: Allow online lookups on, and the service's own switch on
    (R16.2, R13.10). Settings changes it on the GUI thread (`set`); the client reads it on the
    pool's threads, each read seeing one whole Online."""

    def __init__(self, online: Online | None = None) -> None:
        self.online = online or Online()

    def set(self, **fields: object) -> None:
        """Settings' change to the online group: `allowed`, `services` and the rest, by name."""
        self.online = replace(self.online, **fields)  # type: ignore[arg-type]  # Online's own

    def __call__(self, service: str) -> bool:
        online = self.online
        return (online.allowed and service in SERVICE_NAMES
                and online.services.get(service, True) is True)  # fmt: skip


# ---------- cancelling and waiting ----------


class Cancel:
    """A lookup's Cancel (R16.7): set once, from any thread; every wait the lookup makes ends at
    it at once."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._set = False

    def set(self) -> None:
        with self._condition:
            self._set = True
            self._condition.notify_all()

    def is_set(self) -> bool:
        return self._set

    def wake(self) -> None:
        """Ends a `wait` whose `until` may have come true."""
        with self._condition:
            self._condition.notify_all()

    def wait(self, seconds: float | None, until: Callable[[], bool] = lambda: False) -> bool:
        """Waits `seconds` (None: for ever), or until cancelled or `until()` (with `wake`);
        whether it was cancelled."""
        with self._condition:
            self._condition.wait_for(lambda: self._set or until(), seconds)
            return self._set


def real_sleep(seconds: float, cancel: Cancel) -> bool:
    """Waits `seconds` unless cancelled first; whether it was."""
    return cancel.wait(seconds)


class Limiter:
    """One host's turn (A7.2): one request at a time, the starts of two at least `pace` seconds
    apart by the clock given, the wait made by `sleep` (a test's moves its clock)."""

    def __init__(
        self, pace: float, clock: Clock, sleep: Callable[[float, Cancel], bool] = real_sleep
    ) -> None:
        self.pace, self._clock, self._sleep = pace, clock, sleep
        self._lock = threading.Lock()
        self._last: float | None = None  # when the last request started, on the clock

    def take(self, cancel: Cancel) -> bool:
        """Waits for the host to be free, then holds it; False, holding nothing, if cancelled."""
        while not self._lock.acquire(timeout=0.05):
            if cancel.is_set():
                return False
        if cancel.is_set():
            self._lock.release()
            return False
        return True

    def give(self) -> None:
        self._lock.release()

    def space(self, cancel: Cancel) -> bool:
        """With the host held: waits out the pace since the last start, then marks this one's;
        False if cancelled."""
        if self._last is not None:
            gap = self.pace - (self._clock.monotonic() - self._last)
            if gap > 0 and self._sleep(gap, cancel):
                return False
        self._last = self._clock.monotonic()
        return not cancel.is_set()


# ---------- the network's edge ----------


@dataclass(frozen=True)
class Answer:
    """What a host answered: its status, headers (names in lower case) and body."""

    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)


class Transport(Protocol):
    """Asks `url` with `headers`, waiting `timeout` seconds at most: the Answer, whatever its
    status; an OSError when there is none (no network, a timeout: TimeoutError)."""

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> Answer: ...


class Stream(Protocol):
    """Asks `url` as a Transport does, but gives a 200's body to `write` a part at a time as it
    comes, the Answer's body left empty; another status's body is in the Answer. `write` may
    raise to stop it."""

    def __call__(
        self, url: str, headers: Mapping[str, str], timeout: float, write: Callable[[bytes], None]
    ) -> Answer: ...


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to HTTPS (A7.1): the Cover Art Archive's go to archive.org."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise urllib.error.HTTPError(newurl, code, f"a redirect to {newurl} isn't HTTPS",
                                         headers, fp)  # fmt: skip
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def opener() -> urllib.request.OpenerDirector:
    """urllib's opener for the services: certificates checked against the operating system's
    trust store (A7.1), redirects to HTTPS only."""
    import truststore  # the system's trust store, made when a lookup is first made (A7.1)

    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), _HttpsOnly())


def urllib_transport(
    url: str,
    headers: Mapping[str, str],
    timeout: float,
    open_with: Callable[[], urllib.request.OpenerDirector] = opener,
) -> Answer:
    """The Transport over `urllib.request` (A7.1)."""
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with open_with().open(request, timeout=timeout) as response:
            return Answer(response.status, _body(response), _lower(response.headers))
    except urllib.error.HTTPError as e:
        with e:
            return Answer(e.code, _body(e), _lower(e.headers))


def urllib_stream(
    url: str,
    headers: Mapping[str, str],
    timeout: float,
    write: Callable[[bytes], None],
    open_with: Callable[[], urllib.request.OpenerDirector] = opener,
) -> Answer:
    """The Stream over `urllib.request` (A7.1): a 200's body read PART bytes at a time, each part
    given to `write`; more than MOST_DOWNLOAD is broken (a ValueError)."""
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with open_with().open(request, timeout=timeout) as response:
            if response.status != 200:
                return Answer(response.status, _body(response), _lower(response.headers))
            got = 0
            while part := response.read(PART):
                got += len(part)
                if got > MOST_DOWNLOAD:
                    raise ValueError(f"a download over {MOST_DOWNLOAD} bytes")
                write(part)
            return Answer(200, b"", _lower(response.headers))
    except urllib.error.HTTPError as e:
        with e:
            return Answer(e.code, _body(e), _lower(e.headers))


def _body(response: IO[bytes]) -> bytes:
    body = response.read(MOST_BYTES + 1)
    if len(body) > MOST_BYTES:
        raise ValueError(f"an answer over {MOST_BYTES} bytes")
    return body


def _lower(headers: email.message.Message | None) -> dict[str, str]:
    return {k.lower(): str(v) for k, v in (headers or {}).items()}


def retry_after(value: str | None, now: datetime) -> float | None:
    """Retry-After's seconds (RFC 9110: a number of seconds or an HTTP date, from `now`); None
    when there is none or it can't be read."""
    if value is None:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    if when.tzinfo is None:
        return None
    return max(0.0, (when - now).total_seconds())


# ---------- the client ----------


class Store(Protocol):
    """Where answers are kept (cache.Cache, A7.7)."""

    def get(self, key: str) -> bytes | None: ...

    def put(self, key: str, body: bytes, image: bool) -> None: ...


class Client:
    """Asks the services (A7.1, A7.2). `allowed` is the gate (`Gate`); `transport` the network
    (urllib_transport), and `stream` it for a download (urllib_stream); `store` the cache, or
    None; `clock` and `sleep` what the pace and the retries wait by; `paces` each host's
    (PACES)."""

    def __init__(
        self,
        allowed: Callable[[str], bool],
        transport: Transport = urllib_transport,
        store: Store | None = None,
        clock: Clock | None = None,
        sleep: Callable[[float, Cancel], bool] = real_sleep,
        paces: Mapping[str, float] = PACES,
        stream: Stream = urllib_stream,
    ) -> None:
        self._allowed, self._transport, self._store = allowed, transport, store
        self._stream = stream
        self._clock = clock or SystemClock()
        self._sleep = sleep
        self._limiters = {h: Limiter(p, self._clock, sleep) for h, p in paces.items()}

    def get(self, request: Request, cancel: Cancel | None = None) -> Result[bytes]:
        """The answer to `request`, from the cache or the service, or why there is none (R16.7).
        Never raises."""
        return self._logged(request, lambda: self._get(request, cancel or Cancel(), None))

    def download(
        self, request: Request, write: Callable[[bytes], None], cancel: Cancel | None = None
    ) -> Result[bytes]:
        """`request`'s answer given to `write` a part at a time as it comes, never kept in the
        cache: an empty value once it has all come, or why it didn't (R16.7). `write` may raise to
        stop it (a disk full): that is a broken download, its error in the failure's detail.
        Never raises."""
        return self._logged(request, lambda: self._get(request, cancel or Cancel(), write))

    def _logged(self, request: Request, ask: Callable[[], Result[bytes]]) -> Result[bytes]:
        try:
            got = ask()
        except Exception as e:  # nothing escapes a worker (R16.7): it is said, and logged
            log.exception("the lookup %s failed", request.url)
            got = failed(BROKEN, request.host, detail=repr(e))
        if got.failure is not None and got.failure.kind not in (OFF, CANCELLED, NOT_FOUND):
            log.warning("%s: %s (%s); nothing was changed", request.url, got.failure.text,
                        got.failure.detail)  # fmt: skip
        return got

    def _get(
        self, request: Request, cancel: Cancel, write: Callable[[bytes], None] | None
    ) -> Result[bytes]:
        host = request.host
        if not self._allowed(request.service):  # R16.2: the one check, before anything
            return failed(OFF, host)
        if cancel.is_set():
            return failed(CANCELLED, host)
        kept = self._kept(request) if write is None else None
        if kept is not None:
            return Result(kept)
        limiter = self._limiters[host]
        if not limiter.take(cancel):
            return failed(CANCELLED, host)
        try:
            return self._ask(request, limiter, cancel, write)
        finally:
            limiter.give()

    def _ask(
        self,
        request: Request,
        limiter: Limiter,
        cancel: Cancel,
        write: Callable[[bytes], None] | None,
    ) -> Result[bytes]:
        host, wait = request.host, FIRST_WAIT
        for tries in range(1, MOST_TRIES + 1):
            if not self._allowed(request.service):  # turned off while it waited
                return failed(OFF, host)
            if not limiter.space(cancel):
                return failed(CANCELLED, host)
            answer = self._call(request, cancel, write)
            if answer is None:
                return failed(CANCELLED, host)
            if _timed_out(answer):
                return failed(NO_ANSWER, host, detail=f"no answer in {TIMEOUT:g} s")
            if isinstance(answer, BaseException):
                return failed(OFFLINE, host, detail=repr(answer))
            if answer.status == 200:
                if write is None:
                    self._keep(request, answer.body)
                return Result(answer.body)
            if answer.status in (403, 429) and answer.headers.get("x-ratelimit-remaining") == "0":
                return failed(LIMITED, host, detail=(  # GitHub's: until X-RateLimit-Reset
                    f"HTTP {answer.status}; the limit resets at "
                    f"{answer.headers.get('x-ratelimit-reset', '?')}"))  # fmt: skip
            if answer.status in (429, 503):
                given = retry_after(answer.headers.get("retry-after"), self._clock.now())
                pause = wait if given is None else given
                wait *= 2
                if pause > LONGEST_WAIT or tries == MOST_TRIES:
                    return failed(NO_ANSWER, host, detail=(
                        f"{answer.status} {tries} times; the next wait {pause:g} s"))  # fmt: skip
                log.info("%s answered %d: asking again in %g s", host, answer.status, pause)
                if self._sleep(pause, cancel):
                    return failed(CANCELLED, host)
                continue
            if answer.status == 404:
                return failed(NOT_FOUND, host)
            kind = NO_ANSWER if answer.status >= 500 else REFUSED
            return Result(failure=Failure(kind, host, detail=f"HTTP {answer.status}",
                                          body=answer.body))  # fmt: skip
        raise AssertionError("unreachable")  # pragma: no cover

    def _call(
        self, request: Request, cancel: Cancel, write: Callable[[bytes], None] | None
    ) -> Answer | BaseException | None:
        """The request on a thread of its own, so a Cancel ends the wait for it at once: its
        Answer, the OSError (or other error) it raised, or None if cancelled. A download's parts
        go to `write` from that thread; a Cancel stops them before the next part."""
        out: list[Answer | BaseException] = []

        def given(part: bytes) -> None:
            if cancel.is_set():
                raise _Stopped("cancelled")
            assert write is not None
            write(part)

        def run() -> None:
            try:
                if write is None:
                    out.append(self._transport(request.url, request.headers, TIMEOUT))
                else:
                    out.append(self._stream(request.url, request.headers, TIMEOUT, given))
            except _Stopped as e:
                out.append(e)
            except (OSError, ValueError) as e:  # no network, a timeout, an answer too large
                out.append(e)
            except Exception as e:  # a bug of the edge's, or the writer's: said as broken
                out.append(RuntimeError(repr(e)))
            finally:
                cancel.wake()

        threading.Thread(target=run, name=f"lookup {request.host}", daemon=True).start()
        if cancel.wait(None, until=lambda: bool(out)):
            return None
        got = out[0]
        if isinstance(got, _Stopped):
            return None
        if isinstance(got, ValueError | RuntimeError):
            raise got
        return got

    def _kept(self, request: Request) -> bytes | None:
        if self._store is None:
            return None
        try:
            return self._store.get(request.url)
        except Exception:  # the cache only saves asking again: asked instead, and logged
            log.exception("the lookup cache couldn't be read for %s; asking", request.url)
            return None

    def _keep(self, request: Request, body: bytes) -> None:
        if self._store is None:
            return
        try:
            self._store.put(request.url, body, request.image)
        except Exception:  # the answer is still given; only asking again isn't saved
            log.exception("the lookup cache couldn't keep %s; it will be asked again", request.url)


class _Stopped(Exception):
    """A download stopped by its Cancel, between two parts."""


def _timed_out(answer: object) -> bool:
    """Whether the request ended for want of an answer in time: a timeout as it waited, or as it
    connected (urllib's URLError around it)."""
    reason = answer.reason if isinstance(answer, urllib.error.URLError) else answer
    return isinstance(reason, TimeoutError)


# ---------- reading an answer ----------


class Unreadable(ValueError):
    """An answer that isn't in the shape its service documents."""


def json_of(body: bytes) -> object:
    """The JSON of an answer; Unreadable when it isn't JSON in UTF-8."""
    try:
        return json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError) as e:
        raise Unreadable(f"not JSON: {e}") from None


def group(value: object, key: str) -> dict[str, object]:
    """`value[key]` when both are JSON objects; {} otherwise (missing, null, another type)."""
    found = value.get(key) if isinstance(value, dict) else None
    return found if isinstance(found, dict) else {}


def items(value: object, key: str) -> list[dict[str, object]]:
    """The objects of the list `value[key]`; what isn't an object is passed by; [] when there is
    no list."""
    found = value.get(key) if isinstance(value, dict) else None
    return [x for x in found if isinstance(x, dict)] if isinstance(found, list) else []


def text(value: object, key: str) -> str:
    """`value[key]` as text, its spaces trimmed: a number given as text's other way round, ""
    when missing, null or of another type."""
    found = value.get(key) if isinstance(value, dict) else None
    if isinstance(found, bool):
        return ""
    if isinstance(found, int | float):
        return str(found)
    return found.strip() if isinstance(found, str) else ""


def number(value: object, key: str) -> float | None:
    """`value[key]` as a number (a number as text too), None when it isn't one or isn't finite."""
    found = value.get(key) if isinstance(value, dict) else None
    if isinstance(found, bool) or not isinstance(found, int | float | str):
        return None
    try:
        n = float(found)
    except ValueError:
        return None
    return n if n == n and abs(n) != float("inf") else None


def parsed[T](got: Result[bytes], read: Callable[[bytes], T], host: str) -> Result[T]:
    """`got`'s answer read by `read`; a failure as it was, and an answer `read` can't read
    (Unreadable) a broken one (R16.7)."""
    if got.failure is not None:
        return Result(failure=got.failure)
    assert got.value is not None
    try:
        return Result(read(got.value))
    except Unreadable as e:
        log.warning("%s's answer couldn't be read (%s); nothing was changed", host, e)
        return failed(BROKEN, host, detail=str(e))
