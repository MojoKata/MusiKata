"""Messages on a sync connection (A8.6): their frames, kinds and sizes, read from bytes that come in
any chunking and written as bytes to send. No socket: the edge (`sync.net`) feeds what it reads to a
Reader and writes what encode gives.

A frame is a 4-byte length (big-endian, the body's bytes alone), a kind byte and the body:

    JSON  (1)  a UTF-8 JSON object of at most 1 MiB with a non-blank `type`
    DATA  (2)  1 byte to 256 KiB of a file's data

A file's data follows a JSON message naming it: its `data` field says how many bytes of data
frames follow, and other JSON messages may come between them. Data with no message owed it, more
than was named, or a message naming a file before the last one's data is in, breaks the stream.

    reader = Reader()
    for item in reader.feed(chunk):      # a dict (a message), a Data, or last of all a Broken
        ...
    encode({"type": "ping"})             # one frame's bytes
    encode_file({"type": "file", ...}, content)   # the message, then its data frames

What breaks a stream closes the connection (A8.6): a frame cut short at the end, a length past its
kind's limit or of 0, a kind byte it doesn't know, a body that isn't UTF-8 (a lone surrogate
escaped included), isn't JSON (a BOM, NaN, a number out of range), nests objects and lists more
than 32 deep (its own object counted; checked before parsing, so the same on every thread), names a
field twice, isn't an object, or has no `type`, one not text or blank; and the data rules above.
Text fields refuse control characters and the marks that reorder text (bidi); what this MusiKata
writes from what it was told is cleaned of them first (`clean`).

The kinds of message the session speaks are dataclasses below, each read from a message by `parse`
(MessageError when its fields aren't what the kind needs; fields it doesn't know are ignored, so a
newer MusiKata can add them) and written by `to_wire`. A `type` no kind has is Unrecognized: the
session answers it "unknown" and passes it by (A8.6). Among them are the log's (A8.10): `have`, what
a copy holds of each log (at most 4,096 logs a message, `more` while another carries the rest, its
waiting files and what it got: entry bytes and `have`s, counted), and `entry`, one entry whole in
the message or named with its bytes in data frames after it (at most 64 MiB); what an entry holds is
`log`'s to check."""

from __future__ import annotations

import json
import math
import re
import string
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, TypeIs

HEADER_BYTES = 5  # the length (4 bytes) and the kind (1)
JSON = 1
DATA = 2
MAX_JSON = 1 << 20  # 1 MiB: a JSON message's body at most
MAX_DATA = 1 << 18  # 256 KiB: a data frame's body at most
ROOM = MAX_JSON - 4096  # what one item a message carries (a cluster's record) may take
_MAX_LENGTH = {JSON: MAX_JSON, DATA: MAX_DATA}
MAX_FILE = 1 << 53  # the most data one message may name: JSON's exact integers
MAX_DEPTH = 32  # objects and lists inside each other, the message's own object counted

Message = dict[str, Any]  # a JSON object with a `type`, as read and as sent
_HEX = frozenset(string.hexdigits)
_STRING = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"')
_NOT_BRACKET = re.compile(r"[^\[\]{}]+")
# what no text field may hold: control characters, and the marks that reorder text shown (bidi)
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


@dataclass(frozen=True)
class Data:
    """One data frame's bytes, the next part of the file the last message with `data` named."""

    chunk: bytes


@dataclass(frozen=True)
class Broken:
    """What broke the stream, and closes the connection: always the last item a Reader gives."""

    reason: str


class Reader:
    """Frames from bytes fed in any chunking: each feed gives the whole messages and data frames
    completed, in order. Once broken it stays broken, and gives only its Broken again."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._broken: Broken | None = None
        self.owed = 0  # data bytes still to come for the file last named

    def feed(self, data: bytes) -> list[Message | Data | Broken]:
        if self._broken is not None:
            return [self._broken]
        self._buffer += data
        out: list[Message | Data | Broken] = []
        at = 0
        while True:
            item, used = self._frame(at)
            if item is None:
                break
            out.append(item)
            at += used
            if isinstance(item, Broken):
                self._broken = item
                self._buffer.clear()
                return out
        del self._buffer[:at]
        return out

    @property
    def pending(self) -> int:
        """Bytes kept of a frame not yet whole (none once broken: nothing more is kept)."""
        return len(self._buffer)

    def end(self) -> Broken | None:
        """The connection ended: Broken when a frame was cut short (a file's data still owed
        isn't the stream's to judge: the transfer resumes it, A8.14)."""
        if self._broken is None and self._buffer:
            self._broken = Broken("cut short")
        return self._broken

    def _frame(self, at: int) -> tuple[Message | Data | Broken | None, int]:
        """The frame at `at` in the buffer and its length, or None when it isn't all in yet."""
        buf = self._buffer
        if len(buf) - at < HEADER_BYTES:
            return None, 0
        length, kind = int.from_bytes(buf[at : at + 4], "big"), buf[at + 4]
        if kind not in _MAX_LENGTH:
            return Broken(f"unknown kind {kind}"), 0
        if length == 0:
            return Broken("empty"), 0
        if length > _MAX_LENGTH[kind]:
            return Broken("too long"), 0
        if len(buf) - at < HEADER_BYTES + length:
            return None, 0
        body = bytes(buf[at + HEADER_BYTES : at + HEADER_BYTES + length])
        item = self._data(body) if kind == DATA else self._message(body)
        return item, HEADER_BYTES + length

    def _data(self, body: bytes) -> Data | Broken:
        if not self.owed:
            return Broken("file data without its message")
        if len(body) > self.owed:
            return Broken("more file data than its message named")
        self.owed -= len(body)
        return Data(body)

    def _message(self, body: bytes) -> Message | Broken:
        message = load(body)
        if isinstance(message, Broken) or "data" not in message:
            return message
        size = message["data"]
        if type(size) is not int or not 0 <= size <= MAX_FILE:
            return Broken("data not a size")
        if self.owed:
            return Broken("a file named before the last one's data was in")
        self.owed = size
        return message


class _Twice(ValueError):
    pass


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise _Twice
    return out


def _constant(name: str) -> float:
    raise ValueError(f"{name} isn't JSON")


def _float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is out of range")
    return value


def depth(text: str) -> int:
    """How deep a JSON text's objects and lists go, outside its strings, counted up to one past
    MAX_DEPTH: the reader checks it before parsing, so no parse goes deeper, on any thread."""
    level = deepest = 0
    for c in _NOT_BRACKET.sub("", _STRING.sub("", text)):
        if c in "[{":
            level += 1
            if level > deepest:
                deepest = level
                if deepest > MAX_DEPTH:
                    break
        else:
            level -= 1
    return deepest


def load(body: bytes) -> Message | Broken:
    """One JSON frame's body as a message, or what is wrong with it."""
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return Broken("not UTF-8")
    if depth(text) > MAX_DEPTH:
        return Broken("nested too deep")
    try:
        value = json.loads(
            text, object_pairs_hook=_object, parse_constant=_constant, parse_float=_float
        )
        if "\\u" in text:  # a lone surrogate escaped is no text UTF-8 can carry
            json.dumps(value, ensure_ascii=False).encode()
    except _Twice:
        return Broken("a field twice")
    except UnicodeEncodeError:
        return Broken("not UTF-8")
    except ValueError:
        return Broken("not JSON")
    if not isinstance(value, dict):
        return Broken("not an object")
    if "type" not in value:
        return Broken("no type")
    if not isinstance(value["type"], str):
        return Broken("type not text")
    if not value["type"].strip():
        return Broken("blank type")
    return value


# ---------- writing


def encode(message: Mapping[str, Any]) -> bytes:
    """A JSON message's frame. ValueError when it couldn't be read back as one (no `type`, a value
    JSON hasn't, a lone surrogate, nested past MAX_DEPTH, a `data` that isn't a size, past 1 MiB):
    MusiKata's own mistake."""
    kind = message.get("type")
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError(f"a message needs a type: {message!r:.80}")
    if "data" in message:
        size = message["data"]
        if type(size) is not int or not 0 <= size <= MAX_FILE:
            raise ValueError(f"a {kind} message's data is a size from 0 to {MAX_FILE}")
    text = json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if depth(text) > MAX_DEPTH:
        raise ValueError(f"a {kind} message nested past {MAX_DEPTH}")
    body = text.encode()
    if len(body) > MAX_JSON:
        raise ValueError(f"a {kind} message of {len(body)} bytes, past {MAX_JSON}")
    return _frame(JSON, body)


def encode_data(chunk: bytes) -> bytes:
    """One data frame. ValueError unless the chunk is 1 byte to 256 KiB."""
    if not 0 < len(chunk) <= MAX_DATA:
        raise ValueError(f"a data frame holds 1 to {MAX_DATA} bytes, not {len(chunk)}")
    return _frame(DATA, bytes(chunk))


def encode_file(message: Mapping[str, Any], content: bytes) -> list[bytes]:
    """The message naming a file's data, its `data` the data's size, then the data's frames."""
    frames = [encode({**message, "data": len(content)})]
    frames += [encode_data(content[i : i + MAX_DATA]) for i in range(0, len(content), MAX_DATA)]
    return frames


def _frame(kind: int, body: bytes) -> bytes:
    return len(body).to_bytes(4, "big") + bytes([kind]) + body


# ---------- the session's kinds of message


class MessageError(ValueError):
    """A message of a kind this MusiKata knows whose fields aren't what the kind needs."""


MAX_TIME = 253402300799999  # 9999-12-31 23:59:59.999 UTC, in milliseconds since 1970
MAX_VERSION = 65535
MAX_VERSIONS = 64
MAX_ID = 100  # a computer's or a library's id (a UUID, 36)
MAX_NAME = 255
MAX_REASON = 200


def _field(message: Message, name: str) -> Any:
    if name not in message:
        raise MessageError(f"{message['type']}: no {name}")
    return message[name]


def _int(message: Message, name: str, low: int, high: int) -> int:
    value = _field(message, name)
    if type(value) is not int or not low <= value <= high:
        raise MessageError(f"{message['type']}: {name} not a number from {low} to {high}")
    return value


def _text(message: Message, name: str, most: int, blank: bool = False) -> str:
    value = _field(message, name)
    if not isinstance(value, str) or len(value) > most or not (blank or value.strip()):
        raise MessageError(f"{message['type']}: {name} not text of 1 to {most} characters")
    if _UNSAFE.search(value):
        raise MessageError(f"{message['type']}: {name} holds a control or bidi character")
    return value


def clean(text: str, most: int) -> str:
    """Text as a field may carry it: its control and bidi characters taken out, cut to `most`
    characters. What this MusiKata writes from what it was told (a type it doesn't know, a reason)
    goes through it, so the other side never refuses it."""
    return _UNSAFE.sub("", text)[:most]


def _objects(message: Message, name: str) -> tuple[Message, ...]:
    """A list of objects (the cluster's records, A8.9: what each holds is `cluster`'s to check)."""
    value = _field(message, name)
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise MessageError(f"{message['type']}: {name} not a list of objects")
    return tuple(value)


def _hex(message: Message, name: str, size: int) -> bytes:
    value = _field(message, name)
    if not isinstance(value, str) or len(value) != 2 * size or not set(value) <= _HEX:
        raise MessageError(f"{message['type']}: {name} not {size} bytes in hexadecimal")
    return bytes.fromhex(value)


@dataclass(frozen=True)
class Hello:
    """Each side's first message (A8.6): the protocol versions it speaks, the log format it writes,
    its UTC time in milliseconds; the caller says why it called, and the listener, answering it,
    gives the 32 random bytes the caller's proof signs."""

    type: ClassVar[str] = "hello"
    versions: tuple[int, ...]
    log_format: int
    time: int
    why: str | None = None
    nonce: bytes | None = None

    @classmethod
    def parse(cls, message: Message) -> Hello:
        versions = _field(message, "versions")
        if not isinstance(versions, list) or not 0 < len(versions) <= MAX_VERSIONS:
            raise MessageError(f"hello: versions not a list of 1 to {MAX_VERSIONS}")
        if not all(type(v) is int and 0 < v <= MAX_VERSION for v in versions):
            raise MessageError(f"hello: a version not a number from 1 to {MAX_VERSION}")
        return cls(
            tuple(versions),
            _int(message, "log_format", 1, MAX_VERSION),
            _int(message, "time", 0, MAX_TIME),
            _text(message, "why", MAX_REASON) if "why" in message else None,
            _hex(message, "nonce", 32) if "nonce" in message else None,
        )

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "versions": list(self.versions)}
        out |= {"log_format": self.log_format, "time": self.time}
        if self.why is not None:
            out["why"] = self.why
        if self.nonce is not None:
            out["nonce"] = self.nonce.hex()
        return out


@dataclass(frozen=True)
class Name:
    """The listener's display name, all an unpaired caller asking `name` gets (R20.3)."""

    type: ClassVar[str] = "name"
    name: str

    @classmethod
    def parse(cls, message: Message) -> Name:
        return cls(_text(message, "name", MAX_NAME))

    def to_wire(self) -> Message:
        return {"type": self.type, "name": clean(self.name, MAX_NAME)}


@dataclass(frozen=True)
class Proof:
    """The caller's proof of its key (A8.6): its id, the library it asks for ("" to pair), its
    public key, and its signature as `keys.PROOF` over the listener's fingerprint, that library
    and the listener's nonce; for `sync`, the cluster's records that vouch for it (A8.9), when it
    has them."""

    type: ClassVar[str] = "proof"
    computer: str
    library: str
    key: bytes
    signature: bytes
    records: tuple[Message, ...] = ()

    @classmethod
    def parse(cls, message: Message) -> Proof:
        return cls(
            _text(message, "computer", MAX_ID),
            _text(message, "library", MAX_ID, blank=True),
            _hex(message, "key", 32),
            _hex(message, "signature", 64),
            _objects(message, "records") if "records" in message else (),
        )

    def to_wire(self) -> Message:
        out: Message = {
            "type": self.type,
            "computer": self.computer,
            "library": self.library,
            "key": self.key.hex(),
            "signature": self.signature.hex(),
        }
        if self.records:
            out["records"] = list(self.records)
        return out


@dataclass(frozen=True)
class Welcome:
    """The listener's answer to a member's proof: who it is, and the library."""

    type: ClassVar[str] = "welcome"
    computer: str
    library: str

    @classmethod
    def parse(cls, message: Message) -> Welcome:
        return cls(_text(message, "computer", MAX_ID), _text(message, "library", MAX_ID))

    def to_wire(self) -> Message:
        return {"type": self.type, "computer": self.computer, "library": self.library}


@dataclass(frozen=True)
class Bye:
    """Said before closing: why, as the side closing sees it; refusing a key the cluster's records
    remove, the removals naming it with the records that vouch for their removers (A8.9)."""

    type: ClassVar[str] = "bye"
    reason: str
    records: tuple[Message, ...] = ()

    @classmethod
    def parse(cls, message: Message) -> Bye:
        records = _objects(message, "records") if "records" in message else ()
        return cls(_text(message, "reason", MAX_REASON), records)

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "reason": clean(self.reason, MAX_REASON)}
        if self.records:
            out["records"] = list(self.records)
        return out


@dataclass(frozen=True)
class Ping:
    """The heartbeat (A8.6): sent after 30 seconds of saying nothing."""

    type: ClassVar[str] = "ping"

    @classmethod
    def parse(cls, message: Message) -> Ping:
        return cls()

    def to_wire(self) -> Message:
        return {"type": self.type}


@dataclass(frozen=True)
class Clock:
    """Asks the other's clock, compared again every 10 minutes (A8.6)."""

    type: ClassVar[str] = "clock"

    @classmethod
    def parse(cls, message: Message) -> Clock:
        return cls()

    def to_wire(self) -> Message:
        return {"type": self.type}


@dataclass(frozen=True)
class ClockReply:
    """The answer to Clock: the answerer's UTC time in milliseconds."""

    type: ClassVar[str] = "clock-reply"
    time: int

    @classmethod
    def parse(cls, message: Message) -> ClockReply:
        return cls(_int(message, "time", 0, MAX_TIME))

    def to_wire(self) -> Message:
        return {"type": self.type, "time": self.time}


@dataclass(frozen=True)
class Records:
    """The cluster's records passed between connected copies (A8.9): `have`, the fingerprints of
    those the sender holds (answered with the records it lacks; `more` when another `records`
    carries the rest of them), and `records`, records the other lacked; either or both."""

    type: ClassVar[str] = "records"
    have: tuple[str, ...] | None = None
    records: tuple[Message, ...] = ()
    more: bool = False

    @classmethod
    def parse(cls, message: Message) -> Records:
        if "have" not in message and "records" not in message:
            raise MessageError("records: neither have nor records")
        have = None
        if "have" in message:
            value = message["have"]
            if not isinstance(value, list) or not all(
                isinstance(h, str) and len(h) == 64 and set(h) <= _HEX for h in value
            ):
                raise MessageError("records: have not a list of fingerprints")
            have = tuple(value)
        records = _objects(message, "records") if "records" in message else ()
        more = message.get("more", False)
        if type(more) is not bool:
            raise MessageError("records: more not true or false")
        return cls(have, records, more)

    def to_wire(self) -> Message:
        out: Message = {"type": self.type}
        if self.have is not None:
            out["have"] = list(self.have)
        if self.more:
            out["more"] = True
        if self.records or self.have is None:
            out["records"] = list(self.records)
        return out


# ---------- the log's kinds of message (A8.10), taken only once a `sync` connection is ready

MAX_HAVE_LOGS = 4096  # logs one `have` lists
MAX_WAITING = 64  # waiting files of entries past a message one `have` lists
MAX_ENTRY = 1 << 26  # 64 MiB: the most an entry past a message may be
MAX_N = MAX_FILE  # an entry's number: JSON's exact integers
# what a `have` listing logs counts in `got`, and each log or waiting file it lists: more than
# their bytes take, and the same on both sides, worked out from what it lists (`Have.counted`)
HAVE_BYTES = 128
HELD_BYTES = 256


def _number(value: object, low: int, high: int) -> TypeIs[int]:
    return type(value) is int and low <= value <= high


def _fingerprint(message: Message, item: Mapping[str, Any], name: str) -> str:
    """A fingerprint in any case, kept in lower case (A8.10)."""
    value = item.get(name)
    if not isinstance(value, str) or len(value) != 64 or not set(value) <= _HEX:
        raise MessageError(f"{message['type']}: {name} not 32 bytes in hexadecimal")
    return value.lower()


@dataclass(frozen=True)
class Held:
    """What a copy holds of one log: its highest `n`, that entry's fingerprint, the first `n` it
    still holds when it dropped any (absent: from 1), and the highest `n` it has applied (absent
    from an older copy's: the drop rule's witness, A8.10)."""

    log: str
    n: int
    fingerprint: str
    first: int | None = None
    applied: int | None = None

    def to_wire(self) -> Message:
        out: Message = {"log": self.log, "n": self.n, "fingerprint": self.fingerprint}
        if self.first is not None:
            out["first"] = self.first
        if self.applied is not None:
            out["applied"] = self.applied
        return out


@dataclass(frozen=True)
class Waiting:
    """An entry past a message partly come: its log, `n` and fingerprint, and the bytes held."""

    log: str
    n: int
    fingerprint: str
    at: int

    def to_wire(self) -> Message:
        return {"log": self.log, "n": self.n, "fingerprint": self.fingerprint, "at": self.at}


def _items(message: Message, name: str, most: int) -> list[Mapping[str, Any]]:
    value = message.get(name, [])
    if not isinstance(value, list) or len(value) > most:
        raise MessageError(f"{message['type']}: {name} not a list of at most {most}")
    if not all(isinstance(v, dict) for v in value):
        raise MessageError(f"{message['type']}: {name} not a list of objects")
    return value


def _log_id(message: Message, item: Mapping[str, Any]) -> str:
    """A log identity: a UUID in lower case, compared exactly as written (A2.8)."""
    value = item.get("log")
    if not isinstance(value, str) or not _LOWER_UUID.fullmatch(value):
        raise MessageError(f"{message['type']}: log not a UUID in lower case")
    return value


@dataclass(frozen=True)
class Have:
    """What the sender holds and has applied of each log (A8.10): said whole when ready, `more`
    while another `have` carries the rest, then again for the logs that changed as it stores
    entries; its waiting files (an entry past a message partly come, which a sender resumes); and
    `got`, what it received on this connection that the sender's window counts against: the bytes
    of entries, and each `have` that lists logs or waiting files (`counted`). A `have` listing
    neither (it says only `got`) isn't counted, so saying it got one never asks for another."""

    type: ClassVar[str] = "have"
    logs: tuple[Held, ...] = ()
    waiting: tuple[Waiting, ...] = ()
    got: int = 0
    more: bool = False

    @classmethod
    def parse(cls, message: Message) -> Have:
        logs, names = [], set()
        for item in _items(message, "logs", MAX_HAVE_LOGS):
            log = _log_id(message, item)
            n, first, applied = item.get("n"), item.get("first"), item.get("applied")
            if not _number(n, 0, MAX_N):
                raise MessageError(f"have: n not a number from 0 to {MAX_N}")
            if first is not None and not _number(first, 1, n + 1):
                raise MessageError("have: first not a number from 1 to one past n")
            if applied is not None and not _number(applied, 0, MAX_N):
                raise MessageError(f"have: applied not a number from 0 to {MAX_N}")
            if log in names:
                raise MessageError(f"have: {log} twice")
            names.add(log)
            fp = _fingerprint(message, item, "fingerprint")
            logs.append(Held(log, n, fp, first, applied))
        waiting = []
        for item in _items(message, "waiting", MAX_WAITING):
            n, at = item.get("n"), item.get("at")
            if not _number(n, 1, MAX_N) or not _number(at, 0, MAX_ENTRY):
                raise MessageError("have: a waiting entry's n or at out of range")
            fp = _fingerprint(message, item, "fingerprint")
            waiting.append(Waiting(_log_id(message, item), n, fp, at))
        got = message.get("got", 0)
        if not _number(got, 0, MAX_FILE):
            raise MessageError(f"have: got not a number from 0 to {MAX_FILE}")
        more = message.get("more", False)
        if type(more) is not bool:
            raise MessageError("have: more not true or false")
        return cls(tuple(logs), tuple(waiting), got, more)

    @property
    def counted(self) -> int:
        """What it counts in the window and in `got`: a bound on its bytes when it lists logs or
        waiting files (HAVE_BYTES, and HELD_BYTES for each), 0 when it lists neither."""
        items = len(self.logs) + len(self.waiting)
        return HAVE_BYTES + HELD_BYTES * items if items else 0

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "logs": [h.to_wire() for h in self.logs]}
        if self.waiting:
            out["waiting"] = [w.to_wire() for w in self.waiting]
        if self.got:
            out["got"] = self.got
        if self.more:
            out["more"] = True
        return out


@dataclass(frozen=True)
class Entry:
    """One entry of a log (A8.10): in the message (`entry`, its JSON whole: what it holds is the
    log's to check) when the message fits in 1 MiB; else named (its log, `n`, fingerprint and
    size) with its bytes from `at` on in data frames after it."""

    type: ClassVar[str] = "entry"
    entry: Message | None = None
    log: str = ""
    n: int = 0
    fingerprint: str = ""
    size: int = 0
    at: int = 0

    @classmethod
    def parse(cls, message: Message) -> Entry:
        if "entry" in message:
            if not isinstance(message["entry"], dict) or "data" in message:
                raise MessageError("entry: entry not an object, or with data after it")
            return cls(message["entry"])
        n, size, at = message.get("n"), message.get("size"), message.get("at", 0)
        if not _number(n, 1, MAX_N):
            raise MessageError(f"entry: n not a number from 1 to {MAX_N}")
        if not _number(size, 1, MAX_ENTRY) or not _number(at, 0, size):
            raise MessageError(f"entry: size not 1 to {MAX_ENTRY} bytes, or at past it")
        if message.get("data") != size - at:
            raise MessageError("entry: data not the bytes from at to its size")
        fp = _fingerprint(message, message, "fingerprint")
        return cls(None, _log_id(message, message), n, fp, size, at)

    def to_wire(self) -> Message:
        if self.entry is not None:
            return {"type": self.type, "entry": self.entry}
        out: Message = {"type": self.type, "log": self.log, "n": self.n}
        out |= {"fingerprint": self.fingerprint, "size": self.size}
        if self.at:
            out["at"] = self.at
        return out | {"data": self.size - self.at}


@dataclass(frozen=True)
class Unknown:
    """The answer to a message whose type this MusiKata doesn't know (A8.6); never answered."""

    type: ClassVar[str] = "unknown"
    of: str

    @classmethod
    def parse(cls, message: Message) -> Unknown:
        return cls(_text(message, "of", MAX_REASON, blank=True))

    def to_wire(self) -> Message:
        return {"type": self.type, "of": clean(self.of, MAX_REASON)}


@dataclass(frozen=True)
class Unrecognized:
    """A message whose type no kind here has: one a newer MusiKata sends, or another mechanism's
    (pairing's, the log's), which the session routes by its type."""

    type: str
    message: Message


Kind = (
    Hello
    | Name
    | Proof
    | Welcome
    | Bye
    | Ping
    | Clock
    | ClockReply
    | Records
    | Have
    | Entry
    | Unknown
)
KINDS: dict[str, type[Kind]] = {
    k.type: k
    for k in (
        Hello,
        Name,
        Proof,
        Welcome,
        Bye,
        Ping,
        Clock,
        ClockReply,
        Records,
        Have,
        Entry,
        Unknown,
    )
}


def parse(message: Message) -> Kind | Unrecognized:
    """The message as its kind, or Unrecognized; MessageError when a known kind's fields aren't
    what it needs (a field missing, `null`, of another type, out of range)."""
    kind = KINDS.get(message["type"])
    if kind is None:
        return Unrecognized(message["type"], message)
    return kind.parse(message)


# ---------- the pairing's kinds of message (A8.8)
#
# The session hands a `pair` connection's messages of these types to the pairing (`pairing`), which
# reads them with `parse_pairing`; they aren't the session's own kinds, so on any other connection,
# or before the pairing begins, they are as unknown to it as any type (`records`, the session's
# kind, it hands to the pairing too while pairing).


_LOWER_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _uuid(message: Message, name: str) -> str:
    """A computer's or a library's id as A2.8 writes it: a UUID in lower case, nothing else (an id
    goes into a signed record, and ids are compared exactly as written)."""
    value = _field(message, name)
    if not isinstance(value, str) or not _LOWER_UUID.fullmatch(value):
        raise MessageError(f"{message['type']}: {name} not a UUID in lower case")
    return value


def _bool(message: Message, name: str) -> bool:
    value = _field(message, name)
    if type(value) is not bool:
        raise MessageError(f"{message['type']}: {name} not true or false")
    return value


@dataclass(frozen=True)
class Commit:
    """Each side's first pairing message: its display name (all either learns of the other before
    the words are confirmed, R20.10) and its commit, the SHA-256 that binds its random number to
    both keys before either is revealed (A8.8)."""

    type: ClassVar[str] = "commit"
    name: str
    commit: bytes

    @classmethod
    def parse(cls, message: Message) -> Commit:
        return cls(_text(message, "name", MAX_NAME), _hex(message, "commit", 32))

    def to_wire(self) -> Message:
        return {"type": self.type, "name": clean(self.name, MAX_NAME), "commit": self.commit.hex()}


@dataclass(frozen=True)
class Reveal:
    """A side's random number, sent once it holds the other's commit (A8.8)."""

    type: ClassVar[str] = "reveal"
    number: bytes

    @classmethod
    def parse(cls, message: Message) -> Reveal:
        return cls(_hex(message, "number", 32))

    def to_wire(self) -> Message:
        return {"type": self.type, "number": self.number.hex()}


@dataclass(frozen=True)
class Confirm:
    """Pair pressed on the side that sends it, its words compared."""

    type: ClassVar[str] = "confirm"

    @classmethod
    def parse(cls, message: Message) -> Confirm:
        return cls()

    def to_wire(self) -> Message:
        return {"type": self.type}


@dataclass(frozen=True)
class Facts:
    """What a side says of its copy once both confirms crossed (A8.8): its computer id and its
    library id (each a UUID in lower case), the cluster it is paired in (absent when none), the
    cluster whose records it holds but is out of (re-keyed or removed: absent when none), whether
    its folder is empty, the library's size and its disk's size and free space, in bytes, and
    whether its records hold the other's proved key in (`holds`, absent when not), and whether its
    cluster holds no other member (`alone`, absent when not)."""

    type: ClassVar[str] = "facts"
    computer: str
    library: str
    cluster: str | None
    former: str | None
    empty: bool
    size: int
    disk: int
    free: int
    holds: bool = False
    alone: bool = False
    songs: int = 0  # the library's, for R20.22's question (absent when none)

    @classmethod
    def parse(cls, message: Message) -> Facts:
        def fingerprint(name: str) -> str | None:
            return _hex(message, name, 32).hex() if name in message else None

        return cls(
            _uuid(message, "computer"),
            _uuid(message, "library"),
            fingerprint("cluster"),
            fingerprint("former"),
            _bool(message, "empty"),
            _int(message, "size", 0, MAX_FILE),
            _int(message, "disk", 0, MAX_FILE),
            _int(message, "free", 0, MAX_FILE),
            _bool(message, "holds") if "holds" in message else False,
            _bool(message, "alone") if "alone" in message else False,
            _int(message, "songs", 0, MAX_FILE) if "songs" in message else 0,
        )

    def to_wire(self) -> Message:
        out: Message = {"type": self.type, "computer": self.computer, "library": self.library}
        if self.cluster is not None:
            out["cluster"] = self.cluster
        if self.former is not None:
            out["former"] = self.former
        out |= {"empty": self.empty, "size": self.size, "disk": self.disk, "free": self.free}
        if self.holds:
            out["holds"] = True
        if self.alone:
            out["alone"] = True
        if self.songs:
            out["songs"] = self.songs
        return out


@dataclass(frozen=True)
class Combine:
    """Combine pressed on the caller (R20.22): the two libraries made one, the joining goes on."""

    type: ClassVar[str] = "combine"

    @classmethod
    def parse(cls, message: Message) -> Combine:
        return cls()

    def to_wire(self) -> Message:
        return {"type": self.type}


@dataclass(frozen=True)
class Joined:
    """The newcomer's last word: it holds its introduction, and sends its `name` record (A8.9)."""

    type: ClassVar[str] = "joined"
    name: Message

    @classmethod
    def parse(cls, message: Message) -> Joined:
        value = _field(message, "name")
        if not isinstance(value, dict):
            raise MessageError("joined: name not an object")
        return cls(value)

    def to_wire(self) -> Message:
        return {"type": self.type, "name": self.name}


PairingKind = Commit | Reveal | Confirm | Facts | Combine | Records | Joined
PAIRING_KINDS: dict[str, type[PairingKind]] = {
    k.type: k for k in (Commit, Reveal, Confirm, Facts, Combine, Records, Joined)
}


def parse_pairing(message: Message) -> PairingKind:
    """A pairing's message as its kind; MessageError when its fields aren't what the kind needs or
    its type isn't one of the pairing's."""
    kind = PAIRING_KINDS.get(message["type"])
    if kind is None:
        raise MessageError(f"{message['type']}: not a pairing's message")
    return kind.parse(message)


def read_all(stream: bytes) -> list[Message | Data | Broken]:
    """Every item of a whole stream, a frame cut short at its end included."""
    reader = Reader()
    out = reader.feed(stream)
    end = reader.end()
    if end is not None and not (out and out[-1] is end):
        out.append(end)
    return out
