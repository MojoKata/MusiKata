"""The online client (src/musikata_core/online/http.py; A7.1, A7.2, R16.2, R16.3, R16.7): the gate,
each host's pace by a clock the tests move, the retries after a 503 or 429 as Retry-After says or
doubling to a minute, Cancel ending every wait at once, the cache asked first, every failure a
Result in R16.7's words and none an exception, the urllib edge over an opener the tests give, and
reading a service's JSON in the shapes it comes in.

Why: a lookup that asks while lookups are off, asks faster than a service allows, waits on after
Cancel or lets an exception out of a worker breaks R16.2's promise, the services' rules (A7.2) or
the app; the network itself is never touched (A7.8): every answer is played back
(fakes.Recorded)."""

import email.message
import io
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

import pytest
from fakes import FakeClock, FakeSleep, Recorded, recorded
from waits import WAIT_S

from musikata_core import __version__
from musikata_core.online import http
from musikata_core.settings import Online

MB = http.Request("musicbrainz", "/ws/2/release/", (("query", 'release:"Tide Tables"'),))
LRC = http.Request("lrclib", "/api/get", (("track_name", "Signal Fires"),))
OK = http.Answer(200, b"{}")
OFFLINE_TEXT = "Couldn't reach musicbrainz.org. Check the connection and try again."


def client(transport, clock=None, store=None, allowed=lambda service: True, sleep=None):
    clock = clock or FakeClock()
    return http.Client(allowed, transport, store, clock, sleep or FakeSleep(clock))


# ---------- what is sent (A7.2, R16.3) ----------


def test_a_request_is_https_to_its_services_host_naming_musikata_and_nothing_else():
    net = Recorded(("musicbrainz.org", OK))
    assert client(net).get(MB).value == b"{}"
    ((url, headers),) = net.calls
    assert url == "https://musicbrainz.org/ws/2/release/?query=release%3A%22Tide+Tables%22"
    assert headers == {
        "User-Agent": f"MusiKata/{__version__} ( https://github.com/MojoKata/MusiKata )",
        "Accept": "application/json",
    }
    image = http.Request("coverartarchive", "/release/x/1-500.jpg", image=True)
    assert image.headers["Accept"] == "image/*" and image.url.startswith("https://coverart")
    assert {r.split(".")[0] for r in http.HOSTS.values()} == {"musicbrainz", "coverartarchive",
                                                              "api", "lrclib"}  # fmt: skip


# ---------- the gate (R16.2, R13.10) ----------


def test_nothing_is_requested_while_lookups_are_off_or_the_services_own_switch_is():
    gate = http.Gate()
    net = Recorded(("", OK))
    c = client(net, allowed=gate)
    got = c.get(MB)
    assert got.failure.kind == http.OFF and net.calls == []
    assert (
        got.failure.text == "Lookups from musicbrainz.org are off in Settings, so nothing was sent."
    )
    gate.set(allowed=True, services={**Online().services, "musicbrainz": False})
    assert c.get(MB).failure.kind == http.OFF and net.calls == []
    assert c.get(LRC).ok and len(net.calls) == 1  # LRCLIB's own switch is on
    gate.set(services=dict(Online().services))
    assert c.get(MB).ok and len(net.calls) == 2
    assert not gate("github") and not gate("Musicbrainz")  # only R16.1's lookups, by name
    gate.set(allowed=False)
    assert c.get(MB).failure.kind == http.OFF and len(net.calls) == 2


def test_lookups_turned_off_while_one_waits_to_ask_again_stop_it():
    gate = http.Gate(Online(allowed=True))
    clock = FakeClock()

    def sleep(seconds, cancel):
        gate.set(allowed=False)  # the user turns lookups off during the wait
        return False

    net = Recorded(("", http.Answer(503, b"busy")))
    got = client(net, clock, allowed=gate, sleep=sleep).get(MB)
    assert got.failure.kind == http.OFF and len(net.calls) == 1


# ---------- each host's pace (A7.2) ----------


def test_musicbrainz_is_asked_once_a_second_by_the_clock_given():
    clock = FakeClock()
    sleep = FakeSleep(clock)
    c = client(Recorded(("", OK)), clock, sleep=sleep)
    c.get(MB)
    assert sleep.waits == []
    clock.advance(seconds=0.25)
    c.get(http.Request("musicbrainz", "/ws/2/release/b"))
    assert sleep.waits == [pytest.approx(0.75)]
    clock.advance(seconds=5)
    c.get(http.Request("musicbrainz", "/ws/2/release/c"))
    assert sleep.waits == [pytest.approx(0.75)]


def test_acoustid_three_a_second_and_the_others_one_at_a_time_without_a_wait():
    clock = FakeClock()
    sleep = FakeSleep(clock)
    c = client(Recorded(("", OK)), clock, sleep=sleep)
    for n in range(3):
        c.get(http.Request("acoustid", f"/v2/lookup/{n}"))
        c.get(http.Request("lrclib", f"/api/get/{n}"))
        c.get(http.Request("coverartarchive", f"/release/{n}"))
        c.get(http.Request("github", f"/repos/MojoKata/MusiKata/releases/{n}"))
    assert sleep.waits == [pytest.approx(1 / 3)] * 2
    assert http.PACES == {"musicbrainz.org": 1.0, "api.acoustid.org": 1 / 3,
                          "coverartarchive.org": 0.0, "lrclib.net": 0.0,
                          "api.github.com": 0.0}  # fmt: skip


def test_a_slow_answer_counts_towards_the_pace():
    clock = FakeClock()
    sleep = FakeSleep(clock)

    def slow(url):
        clock.advance(seconds=3)  # the service took three seconds to answer
        return OK

    c = client(Recorded(("", slow)), clock, sleep=sleep)
    c.get(MB)
    c.get(http.Request("musicbrainz", "/ws/2/release/b"))
    assert sleep.waits == []


@pytest.mark.slow
def test_a_host_is_asked_one_request_at_a_time():
    started, release = threading.Event(), threading.Event()
    seen = []

    def held(url):
        seen.append(url)
        started.set()
        release.wait(WAIT_S)
        return OK

    c = client(Recorded(("first", held), ("", OK)))
    first = threading.Thread(target=c.get, args=(http.Request("lrclib", "/first"),))
    first.start()
    assert started.wait(WAIT_S)
    second = threading.Thread(target=c.get, args=(http.Request("lrclib", "/second"),))
    second.start()
    time.sleep(0.1)  # the one fixed wait: to show the second isn't asked meanwhile
    assert seen == ["https://lrclib.net/first"]
    release.set()
    first.join(WAIT_S)
    second.join(WAIT_S)
    assert not first.is_alive() and not second.is_alive()


# ---------- 503 and 429 (A7.2, R16.7) ----------


def test_a_503_waits_as_retry_after_says_then_asks_again():
    clock = FakeClock()
    sleep = FakeSleep(clock)
    net = Recorded(("", recorded("musicbrainz/503", 503, retry_after="2"), OK))
    got = client(net, clock, sleep=sleep).get(MB)
    assert got.ok and sleep.waits == [2.0] and len(net.calls) == 2


def test_a_retry_after_as_a_date_waits_until_then():
    clock = FakeClock(datetime(2026, 11, 25, 12, 0, 0, tzinfo=UTC))
    sleep = FakeSleep(clock)
    later = "Wed, 25 Nov 2026 12:00:05 GMT"
    net = Recorded(("", http.Answer(429, b"", {"retry-after": later}), OK))
    assert client(net, clock, sleep=sleep).get(LRC).ok
    assert sleep.waits == [5.0]


def test_without_retry_after_the_wait_doubles_to_a_minute_then_gives_up():
    clock = FakeClock()
    sleep = FakeSleep(clock)
    net = Recorded(("", http.Answer(429, b"slow down", {"retry-after": "soon"})))
    got = client(net, clock, sleep=sleep).get(LRC)
    assert sleep.waits == [1, 2, 4, 8, 16, 32] and len(net.calls) == 7
    assert got.failure.kind == http.NO_ANSWER
    assert got.failure.text == "lrclib.net didn't answer. Try again later."


def test_a_retry_after_past_a_minute_gives_up_at_once():
    clock = FakeClock()
    sleep = FakeSleep(clock)
    net = Recorded(("", http.Answer(503, b"", {"retry-after": "3600"})))
    got = client(net, clock, sleep=sleep).get(MB)
    assert got.failure.kind == http.NO_ANSWER and sleep.waits == [] and len(net.calls) == 1


def test_retry_after_reads_seconds_and_dates_and_nothing_else():
    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    assert http.retry_after(" 7 ", now) == 7.0
    assert http.retry_after("Wed, 25 Nov 2026 12:01:00 GMT", now) == 60.0
    assert http.retry_after("Wed, 25 Nov 2026 11:00:00 GMT", now) == 0.0  # past: at once
    assert http.retry_after("Wed, 25 Nov 2026 12:01:00", now) is None  # no zone
    for value in (None, "", "-1", "1.5", "tomorrow"):
        assert http.retry_after(value, now) is None


# ---------- Cancel (R16.7, A7.2) ----------


def test_cancel_ends_a_wait_for_an_answer_at_once():
    asked, never = threading.Event(), threading.Event()

    def hangs(url):
        asked.set()
        never.wait(WAIT_S)
        return OK

    cancel = http.Cancel()
    out = []
    c = client(Recorded(("", hangs)))
    t = threading.Thread(target=lambda: out.append(c.get(LRC, cancel)))
    t.start()
    assert asked.wait(WAIT_S)
    cancel.set()
    t.join(WAIT_S)
    never.set()
    assert not t.is_alive() and out[0].failure.kind == http.CANCELLED
    assert out[0].failure.text == "Cancelled."


def test_cancel_ends_a_retrys_wait_and_one_set_before_asks_nothing():
    clock = FakeClock()
    net = Recorded(("", http.Answer(503, b"")))
    got = client(net, clock, sleep=FakeSleep(clock, cancel_at=1)).get(MB)
    assert got.failure.kind == http.CANCELLED and len(net.calls) == 1
    cancel = http.Cancel()
    cancel.set()
    assert client(net).get(MB, cancel).failure.kind == http.CANCELLED and len(net.calls) == 1


def test_cancel_ends_a_wait_for_the_pace_and_for_the_host():
    clock = FakeClock()
    net = Recorded(("", OK))
    c = client(net, clock, sleep=FakeSleep(clock, cancel_at=1))
    assert c.get(MB).ok
    assert c.get(MB).failure.kind == http.CANCELLED and len(net.calls) == 1  # the second's pace
    limiter, cancel = http.Limiter(0.0, clock), http.Cancel()
    cancel.set()
    assert not limiter.take(cancel)  # free, but cancelled: not held
    assert limiter.take(http.Cancel())  # held by another lookup
    assert not limiter.take(cancel)  # cancelled while it waits for the host
    limiter.give()


def test_a_wait_ends_at_its_time_when_nothing_cancels_it():
    started = time.monotonic()
    assert not http.real_sleep(0.01, http.Cancel())
    assert time.monotonic() - started >= 0.01


# ---------- failures (R16.7) ----------


@pytest.mark.parametrize(
    ("answer", "kind", "said"),
    [
        (urllib.error.URLError(OSError("Name or service not known")), http.OFFLINE, OFFLINE_TEXT),
        (ConnectionRefusedError(111, "refused"), http.OFFLINE, OFFLINE_TEXT),
        (TimeoutError("timed out"), http.NO_ANSWER,
         "musicbrainz.org didn't answer. Try again later."),
        (urllib.error.URLError(TimeoutError("timed out")), http.NO_ANSWER, None),
        (recorded("musicbrainz/404", 404), http.NOT_FOUND, "musicbrainz.org found nothing."),
        (http.Answer(500, b"<html>oops</html>"), http.NO_ANSWER, None),
        (http.Answer(400, b'{"error": "Invalid mbid."}'), http.REFUSED,
         "musicbrainz.org refused the request."),
        (http.Answer(307, b""), http.REFUSED, None),
        (ValueError("an answer over 64000000 bytes"), http.BROKEN,
         "musicbrainz.org's answer couldn't be read. Try again later."),
        (KeyError("a bug in the edge"), http.BROKEN, None),
    ],
)  # fmt: skip
def test_each_failure_is_a_result_in_r16_7s_words_never_an_exception(answer, kind, said, caplog):
    got = client(Recorded(("", answer))).get(MB)
    assert got.value is None and got.failure.kind == kind and got.failure.host == "musicbrainz.org"
    if said:
        assert got.failure.text == said
    if kind not in (http.NOT_FOUND,):
        assert "musicbrainz.org" in caplog.text  # what failed, logged
    if kind == http.REFUSED:
        assert got.failure.body == answer.body  # the service's own words, for its module


def test_a_failure_the_caller_knows_better_says_its_words():
    f = http.Failure(http.NOT_FOUND, "musicbrainz.org", "No release matches Tide Tables")
    assert f.text == "No release matches Tide Tables"
    assert http.Failure("odd", "lrclib.net").text == "The lookup from lrclib.net failed."
    assert http.Failure(http.NO_KEY, "api.acoustid.org").text == (
        "This MusiKata has no key for api.acoustid.org, so it can't ask it.")  # fmt: skip


# ---------- the cache first (A7.7, R16.8) ----------


class Store:
    def __init__(self, broken_get=False, broken_put=False):
        self.kept, self.broken_get, self.broken_put = {}, broken_get, broken_put

    def get(self, key):
        if self.broken_get:
            raise OSError("disk gone")
        return self.kept.get(key)

    def put(self, key, body, image):
        if self.broken_put:
            raise OSError("disk full")
        self.kept[key] = body


def test_an_answer_kept_is_given_again_without_asking_and_a_failure_is_never_kept():
    store = Store()
    net = Recorded(("first", OK), ("", recorded("musicbrainz/404", 404)))
    c = client(net, store=store)
    first = http.Request("musicbrainz", "/first")
    assert c.get(first).ok and c.get(first).value == b"{}" and len(net.calls) == 1
    assert store.kept == {"https://musicbrainz.org/first": b"{}"}
    assert c.get(MB).failure.kind == http.NOT_FOUND and c.get(MB).failure.kind == http.NOT_FOUND
    assert len(net.calls) == 3 and MB.url not in store.kept


def test_a_cache_that_cant_be_read_or_written_only_costs_asking_again(caplog):
    net = Recorded(("", OK))
    assert client(net, store=Store(broken_get=True)).get(MB).ok and len(net.calls) == 1
    assert client(net, store=Store(broken_put=True)).get(MB).ok and len(net.calls) == 2
    assert "couldn't be read" in caplog.text and "couldn't keep" in caplog.text


def test_nothing_kept_is_ever_sent():
    store = Store()
    store.kept[MB.url] = b'{"kept": "private answer"}'
    net = Recorded(("", OK))
    c = client(net, store=store)
    c.get(MB)
    c.get(LRC)
    assert all(b"private" not in (u + str(h)).encode() for u, h in net.calls)
    assert net.urls == [LRC.url]


# ---------- the urllib edge (A7.1) ----------


class FakeResponse(io.BytesIO):
    def __init__(self, body, status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v


class FakeOpener:
    def __init__(self, give):
        self.give, self.asked = give, []

    def open(self, request, timeout):
        self.asked.append((request.full_url, dict(request.header_items()), timeout))
        if isinstance(self.give, BaseException):
            raise self.give
        return self.give


def test_the_urllib_transport_gives_every_status_as_an_answer():
    ok = FakeOpener(FakeResponse(b"{}", headers={"Retry-After": "3"}))
    got = http.urllib_transport("https://lrclib.net/api/get", {"User-Agent": "x"}, 5.0, lambda: ok)
    assert got == http.Answer(200, b"{}", {"retry-after": "3"})
    assert ok.asked == [("https://lrclib.net/api/get", {"User-agent": "x"}, 5.0)]
    headers = email.message.Message()
    headers["Retry-After"] = "2"
    busy = urllib.error.HTTPError("https://x", 503, "busy", headers, io.BytesIO(b"later"))
    got = http.urllib_transport("https://x", {}, 5.0, lambda: FakeOpener(busy))
    assert got == http.Answer(503, b"later", {"retry-after": "2"})
    with pytest.raises(urllib.error.URLError):
        http.urllib_transport("https://x", {}, 5.0, lambda: FakeOpener(urllib.error.URLError("x")))


def test_an_answer_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(http, "MOST_BYTES", 4)
    with pytest.raises(ValueError, match="over 4 bytes"):
        http.urllib_transport("https://x", {}, 5.0, lambda: FakeOpener(FakeResponse(b"12345")))


def test_redirects_are_followed_to_https_only_and_certificates_by_the_systems_store():
    handler = http._HttpsOnly()
    request = urllib.request.Request("https://coverartarchive.org/release/x")
    headers = email.message.Message()
    to = handler.redirect_request(request, io.BytesIO(), 307, "", headers,
                                  "https://archive.org/download/x/index.json")  # fmt: skip
    assert to.full_url == "https://archive.org/download/x/index.json"
    with pytest.raises(urllib.error.HTTPError, match="isn't HTTPS"):
        handler.redirect_request(request, io.BytesIO(), 302, "", headers, "http://archive.org/x")
    made = http.opener()
    assert any(isinstance(h, http._HttpsOnly) for h in made.handlers)
    https = next(h for h in made.handlers if isinstance(h, urllib.request.HTTPSHandler))
    assert type(https._context).__module__.startswith("truststore")


def test_an_https_only_redirect_refused_is_a_refusal_not_a_crash():
    refused = urllib.error.HTTPError("http://x", 302, "a redirect to http://x isn't HTTPS", None,
                                     io.BytesIO())  # fmt: skip
    net = lambda url, headers, timeout: http.urllib_transport(  # noqa: E731
        url, headers, timeout, lambda: FakeOpener(refused)
    )
    assert client(net).get(MB).failure.kind == http.REFUSED


# ---------- reading answers: their shapes (testing.md, "Shapes") ----------


def test_json_is_read_in_utf_8_with_or_without_a_bom_and_anything_else_is_unreadable():
    assert http.json_of('{"a": "ü"}'.encode()) == {"a": "ü"}
    assert http.json_of(b'\xef\xbb\xbf{"a": 1}') == {"a": 1}
    for body in (b"", b"<html>", b'{"a": ', '{"a": "ü"}'.encode("latin-1"), b"[" * 100_000):
        with pytest.raises(http.Unreadable):
            http.json_of(body)


def test_fields_missing_null_empty_or_of_another_type_read_as_nothing():
    v = {"t": " Tide ", "n": 4, "f": "4.5", "b": True, "z": None, "o": {"x": 1}, "l": [1, {"y": 2}]}
    assert http.text(v, "t") == "Tide" and http.text(v, "n") == "4" and http.text(v, "f") == "4.5"
    assert http.text(v, "b") == http.text(v, "z") == http.text(v, "o") == http.text(v, "gone") == ""
    assert http.text("not an object", "t") == ""
    assert http.number(v, "n") == 4.0 and http.number(v, "f") == 4.5
    for key in ("t", "b", "z", "o", "gone"):
        assert http.number(v, key) is None
    assert http.number({"x": "NaN"}, "x") is None and http.number({"x": 1e400}, "x") is None
    assert http.group(v, "o") == {"x": 1} and http.group(v, "l") == {} and http.group(v, "z") == {}
    assert (
        http.items(v, "l") == [{"y": 2}] and http.items(v, "o") == [] and http.items([], "l") == []
    )


def test_an_answer_that_cant_be_read_is_broken_and_a_failure_passes_through(caplog):
    def read(body):
        raise http.Unreadable("no releases")

    got = http.parsed(http.Result(b"{}"), read, "musicbrainz.org")
    assert got.failure.kind == http.BROKEN and "no releases" in caplog.text
    off = http.failed(http.OFF, "lrclib.net")
    assert http.parsed(off, read, "lrclib.net").failure == off.failure
    assert http.parsed(http.Result(b"[1]"), http.json_of, "x").value == [1]


# ---------- a download (R1.9: a release's build) ----------

GH = http.Request("github", "/repos/MojoKata/MusiKata/releases/assets/7", download=True)


def streaming(*answers):
    """A Stream giving each answer in turn: bytes are a 200's body, given four at a time."""
    calls = []

    def stream(url, headers, timeout, write):
        calls.append((url, dict(headers), timeout))
        answer = answers[min(len(calls), len(answers)) - 1]
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, http.Answer):
            return answer
        for at in range(0, len(answer), 4):
            write(answer[at : at + 4])
        return http.Answer(200)

    stream.calls = calls
    return stream


class Kept:
    def __init__(self):
        self.put_calls = []

    def get(self, key):
        return b"kept"

    def put(self, key, body, image):
        self.put_calls.append(key)


def test_a_download_gives_its_parts_as_they_come_and_is_never_kept():
    stream = streaming(http.Answer(503, b"", {"retry-after": "1"}), b"0123456789")
    clock = FakeClock()
    store = Kept()
    c = http.Client(lambda s: True, Recorded(), store, clock, FakeSleep(clock), stream=stream)
    parts = []
    got = c.download(GH, parts.append)
    assert got.ok and got.value == b"" and parts == [b"0123", b"4567", b"89"]
    assert len(stream.calls) == 2 and store.put_calls == []  # the 503 asked again; nothing kept
    url, headers, timeout = stream.calls[0]
    assert url == "https://api.github.com/repos/MojoKata/MusiKata/releases/assets/7"
    assert headers["Accept"] == "application/octet-stream" and timeout == http.TIMEOUT


def test_a_download_stops_at_its_cancel_and_at_its_writers_error():
    cancel = http.Cancel()

    def write(part):
        cancel.set()  # cancelled once the first part is written

    stream = streaming(b"0123456789")
    c = http.Client(lambda s: True, Recorded(), stream=stream)
    assert c.download(GH, write, cancel).failure.kind == http.CANCELLED

    def full(part):
        raise RuntimeError("no room")

    got = http.Client(lambda s: True, Recorded(), stream=streaming(b"0123")).download(GH, full)
    assert got.failure.kind == http.BROKEN and "no room" in got.failure.detail
    off = http.Client(lambda s: False, Recorded(), stream=streaming(b"0123"))
    assert off.download(GH, list().append).failure.kind == http.OFF
    gone = http.Client(lambda s: True, Recorded(), stream=streaming(OSError("down")))
    assert gone.download(GH, list().append).failure.kind == http.OFFLINE


def test_a_limit_used_up_for_this_network_gives_up_at_once():
    """GitHub's limit (X-RateLimit-Remaining: 0, on a 403 or a 429) lasts up to an hour: it is
    said at once, never waited out or asked again; a 403 without it is a refusal."""
    for status in (403, 429):
        limited = http.Answer(status, b"{}", {"x-ratelimit-remaining": "0",
                                              "x-ratelimit-reset": "1795935106"})  # fmt: skip
        net = Recorded(("", limited))
        got = client(net).get(GH)
        assert got.failure.kind == http.LIMITED and len(net.calls) == 1
        assert "1795935106" in got.failure.detail
        assert got.failure.text == ("api.github.com is limiting how often it is asked from this "
                                    "network. Try again later.")  # fmt: skip
    assert client(Recorded(("", http.Answer(403, b"")))).get(GH).failure.kind == http.REFUSED


def test_the_urllib_stream_reads_a_200_a_part_at_a_time_and_any_other_status_whole(monkeypatch):
    monkeypatch.setattr(http, "PART", 3)
    parts = []
    ok = FakeOpener(FakeResponse(b"12345678", headers={"Content-Length": "8"}))
    got = http.urllib_stream("https://api.github.com/x", {"User-Agent": "x"}, 5.0, parts.append,
                             lambda: ok)  # fmt: skip
    assert got == http.Answer(200, b"", {"content-length": "8"})
    assert parts == [b"123", b"456", b"78"]
    other = FakeOpener(FakeResponse(b"moved", status=304))
    assert http.urllib_stream("https://x", {}, 5.0, parts.append, lambda: other).body == b"moved"
    headers = email.message.Message()
    gone = urllib.error.HTTPError("https://x", 404, "gone", headers, io.BytesIO(b"{}"))
    assert http.urllib_stream("https://x", {}, 5.0, parts.append, lambda: FakeOpener(gone)) == (
        http.Answer(404, b"{}", {})
    )
    monkeypatch.setattr(http, "MOST_DOWNLOAD", 4)
    with pytest.raises(ValueError, match="over 4 bytes"):
        http.urllib_stream("https://x", {}, 5.0, parts.append,
                           lambda: FakeOpener(FakeResponse(b"123456")))  # fmt: skip
