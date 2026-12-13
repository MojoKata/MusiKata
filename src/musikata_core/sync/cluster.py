"""The cluster (A8.9, R20.9, R20.12): its four signed records, who is in as a function of the set of
records a copy holds, the records passed between copies, and `cluster.json`'s content. Plain data
in and out, no network, no file and no clock: the time a record is made at is passed in, and the
file's bytes are `store`'s to read and write.

    founding = found(key, library, computer, "Desktop", now_ms)
    records = Records.start(founding)              # the cluster's id is the founding's fingerprint
    intro = introduce(key, records.cluster, laptop_id, laptop_key.public, "Laptop", now_ms)
    added = records.add([intro.to_json(), ...])    # each checked: Added(records, kept, refused)
    added.records.work_out().members               # who is in, the same whatever the order
    added.records.to_session()                     # what a connection checks a key against
    records.lacking(their_fingerprints)            # what to send the other
    records.vouching(fp)                           # a newcomer's introduction, back to the founding
    records.removal_proof(fp)                      # the removals naming a key, and their removers'
    to_file(records, notice) / from_file(data)     # cluster.json's content, as plain data

**The records**, each signed by one computer's key after its own context (`keys.FOUNDING` …), over a
fixed binary layout: the fields in the order A8.9 lists them, a UUID as its 16 bytes, a public key
or fingerprint as its 32, a time as UTC milliseconds in 8 bytes big-endian, text as its UTF-8 bytes
after their length in 2 bytes (at most 255 bytes), a list as its count in 2 bytes then its items.
A record travels and is kept as JSON: its `kind`, its fields (UUIDs and hexadecimal in lower case,
the time as ISO 8601 with milliseconds), and its `signature` in hexadecimal; a JSON field this
version doesn't know is kept with it and never signed. A record's fingerprint is the SHA-256 of its
signed bytes (context included) and its signature. Upper-case hexadecimal and UUIDs read as the
same bytes, so as the same record, and are written back in lower case.

**Which records are held.** A copy keeps a record only when it checks: its form (every field there,
of its type, within its limits), its cluster (the founding's fingerprint; a record naming another is
passed by), and its signature, by the key its signer's fingerprint names among the keys of the
records already held or checked with it: the founder's, and each introduction's newcomer. So a
record signed by a key no introduction from the founding brings is refused ("unknown signer"), and
comes again from the other at a later exchange, once the introduction that brings its key has come.
Every record held is then signed by a key that is **known** (A8.9's first step), so every removal
held **counts**.

**Who is in** (A8.9's three steps, each reading only the one before): known, then the removals
(all count) and the introductions they void (signed by a removed key and not listed in every removal
of it), then **vouched** (the founder's key, and each key a non-void introduction signed by a
vouched key brings). A vouched key is **in** until a removal names it or an introduction that
vouches replaces it. Two keys in under one computer id (two copies pairing it again at once, each
replacing its old key) keep the one whose introduction is the latest (time, then fingerprint), so
an id is one member. A member's id and name are its latest vouching introduction's (or the
founding's), its name then the newest `name` record it signed (time, then fingerprint). Its
**order** (the default colour's place in the palette, A8.19) is its id's place among the founding's
id and then every introduction's, by time and fingerprint, removed ones counted."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import cached_property
from typing import TYPE_CHECKING, Any, ClassVar

from musikata_core.sync import keys, session, wire

FOUNDING, INTRODUCTION, REMOVAL, NAME = keys.FOUNDING, keys.INTRODUCTION, keys.REMOVAL, keys.NAME
KINDS = (FOUNDING, INTRODUCTION, REMOVAL, NAME)
FORMAT = 1  # cluster.json's
MAX_TEXT = 255  # bytes of UTF-8: a display name
MAX_LIST = 65535  # items of a list: a removal's introductions
MAX_PER_SIGNER = 1024  # records kept signed by one key
MAX_OUT = 4096  # records kept signed by keys that aren't members
MAX_RECORDS = 16384  # records a cluster keeps, its founding included
MAX_EXTRA_FIELDS = 16  # unknown fields kept with one record
MAX_EXTRA_BYTES = 4096  # their JSON, together
NONE = "0" * 64  # an introduction replacing no key
# a record's time, read or made: from 1970 to the end of 3000, which a date can be shown for on
# every platform and in every zone (Windows' local time ends early in 3001; Python's at 9999,
# which a zone east of UTC passes)
MAX_TIME = 32535215999999  # 3000-12-31 23:59:59.999 UTC, in milliseconds since 1970

# a notice's kinds (R20.12)
REMOVED, LEFT, VOID = "removed", "left", "void"

# why a record is refused
ANOTHER_CLUSTER = "another cluster"
TOO_BIG = "too big to pass on"
REMOVED_NAME = "a name by a removed key"
REMOVED_AGAIN = "a removed key's removal of a key it has removed already"
REMOVED_UNKNOWN = "a removed key's removal of a key no record brings"
PAST_SIGNER = "past the records one key may sign"
PAST_OUT = "past the records keys that aren't members may have kept"
PAST_CLUSTER = "past the records a cluster keeps"
UNKNOWN_SIGNER = "unknown signer"
BAD_SIGNATURE = "bad signature"

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_HEX128 = re.compile(r"[0-9a-fA-F]{128}")
_TIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.([0-9]{3})Z"
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class RecordError(ValueError):
    """A record that isn't one: a field missing, `null`, of another type or past its limit, or a
    kind this version doesn't know. The text says why."""


# ---------- fields: their JSON and their signed bytes


def iso(ms: int) -> str:
    """A time in UTC milliseconds as a record's JSON writes it: `2026-12-11T20:45:12.120Z`."""
    t = _EPOCH + timedelta(milliseconds=ms)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ms % 1000:03d}Z"


def _ms(text: object, name: str) -> int:
    if not isinstance(text, str) or not (m := _TIME.fullmatch(text)):
        raise RecordError(f"{name} isn't a time as 2026-12-11T20:45:12.120Z")
    year, month, day, hour, minute, second, milli = (int(g) for g in m.groups())
    try:
        t = datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except ValueError:
        raise RecordError(f"{name} isn't a date: {text}") from None
    ms = (t - _EPOCH) // timedelta(milliseconds=1) + milli
    if not 0 <= ms <= MAX_TIME:
        raise RecordError(f"{name} before 1970 or after 3000")
    return ms


def _uuid(text: object, name: str) -> str:
    if not isinstance(text, str) or not _UUID.fullmatch(text):
        raise RecordError(f"{name} isn't a UUID")
    return text.lower()


def _hex(text: object, name: str) -> str:
    if not isinstance(text, str) or not _HEX64.fullmatch(text):
        raise RecordError(f"{name} isn't 32 bytes in hexadecimal")
    return text.lower()


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f"{name} isn't text with something to show")
    try:
        size = len(value.encode())
    except UnicodeEncodeError:
        raise RecordError(f"{name} isn't UTF-8") from None
    if size > MAX_TEXT:
        raise RecordError(f"{name} is {size} bytes, past {MAX_TEXT}")
    if wire.clean(value, len(value)) != value:
        raise RecordError(f"{name} holds a control or bidi character")
    return value


def cut_name(name: str) -> str:
    """A display name as a record carries it: its control and bidi characters taken out, cut to
    255 bytes of UTF-8 at a character's end."""
    raw = wire.clean(name, len(name)).encode("utf-8", "replace")[:MAX_TEXT]
    return raw.decode("utf-8", "ignore")


def _b_uuid(text: str) -> bytes:
    return bytes.fromhex(text.replace("-", ""))


def _b_text(text: str) -> bytes:
    raw = text.encode()
    return len(raw).to_bytes(2, "big") + raw


def _b_time(ms: int) -> bytes:
    return ms.to_bytes(8, "big")


def _b_list(items: Sequence[str]) -> bytes:
    return len(items).to_bytes(2, "big") + b"".join(bytes.fromhex(i) for i in items)


def _field(obj: Mapping[str, Any], name: str) -> Any:
    if name not in obj:
        raise RecordError(f"no {name}")
    if obj[name] is None:
        raise RecordError(f"{name} is null")
    return obj[name]


# ---------- the records


class _Record:
    """What every record has: its kind and fields, its signature, and the JSON fields this version
    doesn't know (kept, never signed, never compared: two copies of one record are one record)."""

    kind: ClassVar[str]
    _fields: ClassVar[tuple[str, ...]]
    if TYPE_CHECKING:
        signature: bytes
        extra: Mapping[str, Any]
        time: int

        @property
        def signer(self) -> str:
            """The fingerprint of the key that signs it."""

        def body(self) -> bytes:
            """The fields in their fixed layout, as signed after the context."""

    @property
    def signed(self) -> bytes:
        """The bytes signed: the context, then the fields (A8.9)."""
        return keys.context(self.kind) + self.body()

    @cached_property
    def fingerprint(self) -> str:
        """The SHA-256 of its signed bytes and its signature, in lower-case hexadecimal."""
        return hashlib.sha256(self.signed + self.signature).hexdigest()

    def to_json(self) -> dict[str, Any]:
        """As it travels and is kept: its kind, fields and signature, and what it didn't know."""
        out: dict[str, Any] = {"kind": self.kind}
        for name in self._fields:
            value = getattr(self, name)
            if name == "time":
                value = iso(value)
            elif name == "key":
                value = value.hex()
            elif name == "introductions":
                value = list(value)
            elif name == "replaces" and value is None:
                value = NONE
            out[name] = value
        out["signature"] = self.signature.hex()
        return {**self.extra, **out}


@dataclass(frozen=True)
class Founding(_Record):
    """The cluster's first record: the library id kept, and the founder (A8.9)."""

    kind: ClassVar[str] = FOUNDING
    _fields: ClassVar[tuple[str, ...]] = ("library", "computer", "key", "name", "time")
    library: str
    computer: str
    key: bytes
    name: str
    time: int
    signature: bytes = field(repr=False)
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def body(self) -> bytes:
        return (
            _b_uuid(self.library)
            + _b_uuid(self.computer)
            + self.key
            + _b_text(self.name)
            + _b_time(self.time)
        )

    @property
    def signer(self) -> str:
        return keys.fingerprint(self.key)

    @property
    def cluster(self) -> str:
        """The cluster's id: its own fingerprint."""
        return self.fingerprint


@dataclass(frozen=True)
class Introduction(_Record):
    """A newcomer brought in by the introducer, which signs it; `replaces` is the fingerprint of
    the key it takes the place of (a known computer paired again with a new key), or None."""

    kind: ClassVar[str] = INTRODUCTION
    _fields: ClassVar[tuple[str, ...]] = (
        "cluster",
        "computer",
        "key",
        "name",
        "replaces",
        "introducer",
        "time",
    )
    cluster: str
    computer: str
    key: bytes
    name: str
    replaces: str | None
    introducer: str
    time: int
    signature: bytes = field(repr=False)
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def body(self) -> bytes:
        return (
            bytes.fromhex(self.cluster)
            + _b_uuid(self.computer)
            + self.key
            + _b_text(self.name)
            + bytes.fromhex(self.replaces or NONE)
            + bytes.fromhex(self.introducer)
            + _b_time(self.time)
        )

    @property
    def signer(self) -> str:
        return self.introducer

    @property
    def newcomer(self) -> str:
        """The fingerprint of the key it brings."""
        return keys.fingerprint(self.key)


@dataclass(frozen=True)
class Removal(_Record):
    """A key taken out, signed by the remover (the removed computer itself for Unpair this
    computer), listing the introductions signed by the removed key that the remover held."""

    kind: ClassVar[str] = REMOVAL
    _fields: ClassVar[tuple[str, ...]] = (
        "cluster",
        "removed",
        "computer",
        "introductions",
        "remover",
        "time",
    )
    cluster: str
    removed: str
    computer: str
    introductions: tuple[str, ...]
    remover: str
    time: int
    signature: bytes = field(repr=False)
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def body(self) -> bytes:
        return (
            bytes.fromhex(self.cluster)
            + bytes.fromhex(self.removed)
            + _b_uuid(self.computer)
            + _b_list(self.introductions)
            + bytes.fromhex(self.remover)
            + _b_time(self.time)
        )

    @property
    def signer(self) -> str:
        return self.remover

    @cached_property
    def listed(self) -> frozenset[str]:
        """The introductions it lists, as a set to look each up in."""
        return frozenset(self.introductions)


@dataclass(frozen=True)
class Name(_Record):
    """A computer's display name, signed by its own key; the newest wins (A8.9)."""

    kind: ClassVar[str] = NAME
    _fields: ClassVar[tuple[str, ...]] = ("cluster", "signer", "name", "time")
    cluster: str
    signer: str  # the computer's fingerprint
    name: str
    time: int
    signature: bytes = field(repr=False)
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def body(self) -> bytes:
        return (
            bytes.fromhex(self.cluster)
            + bytes.fromhex(self.signer)
            + _b_text(self.name)
            + _b_time(self.time)
        )


Record = Founding | Introduction | Removal | Name
RECORDS = (Founding, Introduction, Removal, Name)
_BY_KIND: dict[str, type[_Record]] = {c.kind: c for c in RECORDS}
_ORDER = {FOUNDING: 0, INTRODUCTION: 1, NAME: 2, REMOVAL: 3}  # how they are listed and sent


def _sort_key(r: Record) -> tuple[int, int, str]:
    return (_ORDER[r.kind], r.time, r.fingerprint)


def _keep_first(r: Record) -> tuple[int, int, str]:
    """Which of a signer's records, or of those by keys that are out, a cap keeps first: removals
    of one's own key, other removals, introductions, then names; the oldest first, but of names
    the newest (the one that counts)."""
    if isinstance(r, Removal):
        rank = 0 if r.remover == r.removed else 1
    else:
        rank = 2 if isinstance(r, Introduction) else 3
    return (rank, -r.time if isinstance(r, Name) else r.time, r.fingerprint)


def _settle(founding: Founding, held: dict[str, Record]) -> dict[str, str]:
    """The caps (A8.9), on a set in place, as a function of the set alone: a removed key's names
    dropped, and of its removals one per key it removes (the oldest), none of a key no record
    brings; at most MAX_PER_SIGNER
    records by one key, MAX_OUT by keys that aren't members, MAX_RECORDS in all (members' first);
    then each record whose signer only a dropped introduction brought. Gives what it dropped, with
    why."""
    dropped: dict[str, str] = {}
    while True:
        c = _work_out(Records(founding, held))
        drop: dict[str, str] = {}
        first: dict[tuple[str, str], Removal] = {}
        for r in sorted(held.values(), key=_keep_first):
            if r.signer not in c.removed or isinstance(r, Founding):
                continue
            if isinstance(r, Name):
                drop[r.fingerprint] = REMOVED_NAME
            elif isinstance(r, Removal) and r.removed not in c.known:
                drop[r.fingerprint] = REMOVED_UNKNOWN
            elif isinstance(r, Removal):
                if (r.remover, r.removed) in first:
                    drop[r.fingerprint] = REMOVED_AGAIN
                first.setdefault((r.remover, r.removed), r)
        rest = [r for r in held.values() if r.fingerprint not in drop and r is not founding]
        by_signer: dict[str, list[Record]] = {}
        for r in rest:
            by_signer.setdefault(r.signer, []).append(r)
        for group in by_signer.values():
            for r in sorted(group, key=_keep_first)[MAX_PER_SIGNER:]:
                drop[r.fingerprint] = PAST_SIGNER
        inside = {m.fingerprint for m in c.members}
        rest = [r for r in rest if r.fingerprint not in drop]
        outs = sorted((r for r in rest if r.signer not in inside), key=_keep_first)
        for r in outs[MAX_OUT:]:
            drop[r.fingerprint] = PAST_OUT
        rest = [r for r in rest if r.fingerprint not in drop]
        rest.sort(key=lambda r: (r.signer not in inside, _keep_first(r)))
        for r in rest[MAX_RECORDS - 1 :]:
            drop[r.fingerprint] = PAST_CLUSTER
        for fp in drop:
            del held[fp]
        drop |= _unbrought(founding, held)
        if not drop:
            return dropped
        dropped |= drop


def _founding_of(held: Mapping[str, Record], cluster: str) -> Founding:
    """The founding as held: its unknown fields joined with the others' (Records.founding is
    always this one)."""
    founding = held[cluster]
    assert isinstance(founding, Founding)
    return founding


def _takers(founding: Founding, held: Mapping[str, Record]) -> set[str]:
    """Introductions taking an id another key holds without replacing it, which count for
    nothing (A8.9, R20.9: one member per id), as a function of the set held: an id's line is the
    key its founding or its first introduction (time, then fingerprint) brings, and a later
    introduction under the id counts only when it brings a key of the line, replaces one, or
    every key of the line is removed (a computer removed, then paired again with a new key); one
    bringing a removed key always stands, as it takes no line. Held, not dropped, so what copies
    hold never hangs on the order records came in."""
    removed = {r.removed for r in held.values() if isinstance(r, Removal)}
    lines: dict[str, list[Introduction]] = {}
    for r in held.values():
        if isinstance(r, Introduction):
            lines.setdefault(r.computer, []).append(r)
    out: set[str] = set()
    for cid, group in lines.items():
        group.sort(key=lambda i: (i.time, i.fingerprint))
        line = {founding.signer} if cid == founding.computer else {group[0].newcomer}
        for i in group:
            if i.newcomer in removed:  # out already: it takes no line, and its records stand
                continue
            if i.newcomer in line or i.replaces in line or line <= removed:
                line.add(i.newcomer)
            else:
                out.add(i.fingerprint)
    return out


def _unbrought(founding: Founding, held: dict[str, Record]) -> dict[str, str]:
    """Records whose signer no introduction left in `held` brings from the founding: dropped."""
    by_introducer: dict[str, list[str]] = {}
    for r in held.values():
        if isinstance(r, Introduction):
            by_introducer.setdefault(r.introducer, []).append(r.newcomer)
    brought, frontier = {founding.signer}, [founding.signer]
    while frontier:  # each key's introductions read once
        frontier = [k for f in frontier for k in by_introducer.get(f, ()) if k not in brought]
        brought |= set(frontier)
    gone = {fp: UNKNOWN_SIGNER for fp, r in held.items() if r.signer not in brought}
    for fp in gone:
        del held[fp]
    return gone


# ---------- reading one


def parse(obj: object) -> Record:
    """A record from its JSON (as `to_json` writes it, or as another version did), its form checked:
    RecordError when a field is missing, `null`, of another type or past its limit, or its kind is
    one this version doesn't know. Its cluster and signature are `check`'s."""
    if not isinstance(obj, Mapping):
        raise RecordError("not an object")
    kind = obj.get("kind")
    if kind not in KINDS:
        raise RecordError(f"a kind this version doesn't know: {kind!r:.40}")
    signature_text = _field(obj, "signature")
    if not isinstance(signature_text, str) or not _HEX128.fullmatch(signature_text):
        raise RecordError("signature isn't 64 bytes in hexadecimal")
    signature = bytes.fromhex(signature_text)
    cls: type[_Record] = _BY_KIND[kind]
    known = {"kind", "signature", *cls._fields}
    extra = _capped({k: v for k, v in obj.items() if k not in known})
    if kind == FOUNDING:
        return Founding(
            _uuid(_field(obj, "library"), "library"),
            _uuid(_field(obj, "computer"), "computer"),
            bytes.fromhex(_hex(_field(obj, "key"), "key")),
            _text(_field(obj, "name"), "name"),
            _ms(_field(obj, "time"), "time"),
            signature,
            extra,
        )
    cluster = _hex(_field(obj, "cluster"), "cluster")
    if kind == INTRODUCTION:
        key = bytes.fromhex(_hex(_field(obj, "key"), "key"))
        replaces = _hex(_field(obj, "replaces"), "replaces")
        if replaces == keys.fingerprint(key):
            raise RecordError("replaces its own key")
        return Introduction(
            cluster,
            _uuid(_field(obj, "computer"), "computer"),
            key,
            _text(_field(obj, "name"), "name"),
            None if replaces == NONE else replaces,
            _hex(_field(obj, "introducer"), "introducer"),
            _ms(_field(obj, "time"), "time"),
            signature,
            extra,
        )
    if kind == REMOVAL:
        listed = _field(obj, "introductions")
        if not isinstance(listed, list) or len(listed) > MAX_LIST:
            raise RecordError(f"introductions isn't a list of at most {MAX_LIST}")
        return Removal(
            cluster,
            _hex(_field(obj, "removed"), "removed"),
            _uuid(_field(obj, "computer"), "computer"),
            tuple(_hex(i, "an introduction listed") for i in listed),
            _hex(_field(obj, "remover"), "remover"),
            _ms(_field(obj, "time"), "time"),
            signature,
            extra,
        )
    return Name(
        cluster,
        _hex(_field(obj, "signer"), "signer"),
        _text(_field(obj, "name"), "name"),
        _ms(_field(obj, "time"), "time"),
        signature,
        extra,
    )


def check(record: Record, cluster: str, key_of: Callable[[str], bytes | None]) -> str | None:
    """Why a record whose form is checked isn't one of this cluster's, or None when it is: it names
    another cluster (a founding: is another), its signer's key isn't among those `key_of` gives,
    or its signature isn't that key's over its signed bytes after its kind's context."""
    if (record.fingerprint if isinstance(record, Founding) else record.cluster) != cluster:
        return ANOTHER_CLUSTER
    key = record.key if isinstance(record, Founding) else key_of(record.signer)
    if key is None:
        return UNKNOWN_SIGNER
    if not keys.verify(key, record.kind, record.body(), record.signature):
        return BAD_SIGNATURE
    return None


# ---------- making one


def _too_big(record: Record) -> str | None:
    """Why a record can't be kept: one no message could carry on (wire.ROOM), which the copies
    holding it would offer each other for ever."""
    size = len(json.dumps(record.to_json(), ensure_ascii=False, separators=(",", ":")).encode())
    return TOO_BIG if size > wire.ROOM else None


def _make[R: Record](key: keys.Key, record: R) -> R:
    return replace(record, signature=keys.sign(key, record.kind, record.body()))


def _name(name: str) -> str:
    cut = cut_name(name)
    if not cut.strip():
        raise ValueError(f"a display name with something to show: {name!r}")
    return cut


def _time(ms: int) -> int:
    if type(ms) is not int or not 0 <= ms <= MAX_TIME:
        raise ValueError(f"a time in UTC milliseconds from 1970 to 3000: {ms!r}")
    return ms


def found(key: keys.Key, library: str, computer: str, name: str, time: int) -> Founding:
    """The founding, signed by the founder (`key`): the copy whose library id is kept (A8.8)."""
    return _make(
        key,
        Founding(
            _uuid(library, "library"),
            _uuid(computer, "computer"),
            key.public,
            _name(name),
            _time(time),
            b"",
        ),
    )


def introduce(
    key: keys.Key,
    cluster: str,
    computer: str,
    public: bytes,
    name: str,
    time: int,
    replaces: str | None = None,
) -> Introduction:
    """A newcomer's introduction, signed by the introducer (`key`); `replaces`, the fingerprint the
    cluster held for the newcomer's id when it has a new key (R20.12)."""
    if len(public) != keys.KEY_BYTES:
        raise ValueError("a newcomer's public key is 32 bytes")
    if replaces is not None and _hex(replaces, "replaces") == keys.fingerprint(public):
        raise ValueError("an introduction replaces another key than its own")
    return _make(
        key,
        Introduction(
            _hex(cluster, "cluster"),
            _uuid(computer, "computer"),
            bytes(public),
            _name(name),
            None if replaces is None else replaces.lower(),
            keys.fingerprint(key.public),
            _time(time),
            b"",
        ),
    )


def remove(
    key: keys.Key,
    cluster: str,
    removed: str,
    computer: str,
    introductions: Iterable[str],
    time: int,
) -> Removal:
    """A removal of the key `removed` (computer `computer`), signed by the remover (`key`), listing
    the introductions signed by that key that the remover holds (`Records.removal` finds them)."""
    listed = tuple(sorted({_hex(i, "an introduction") for i in introductions}))
    if len(listed) > MAX_LIST:
        raise ValueError(f"a removal lists at most {MAX_LIST} introductions")
    return _make(
        key,
        Removal(
            _hex(cluster, "cluster"),
            _hex(removed, "removed"),
            _uuid(computer, "computer"),
            listed,
            keys.fingerprint(key.public),
            _time(time),
            b"",
        ),
    )


def rename(key: keys.Key, cluster: str, name: str, time: int) -> Name:
    """A computer's display name, signed by its own key (`key`)."""
    return _make(
        key,
        Name(_hex(cluster, "cluster"), keys.fingerprint(key.public), _name(name), _time(time), b""),
    )


# ---------- the set a copy holds


@dataclass(frozen=True)
class Refused:
    """A record not kept, and why: the reason `parse` or `check` gave."""

    record: object
    reason: str


@dataclass(frozen=True)
class Added:
    """What adding records gave: the records now held, those new among them, those refused."""

    records: Records
    kept: tuple[Record, ...] = ()
    refused: tuple[Refused, ...] = ()
    seen: frozenset[str] = frozenset()  # every record among them now held, new or not


def _merge_extra(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """Two copies' unknown fields of one record, joined: a field either has, and of a field both
    have, the value whose JSON sorts first, so any order of merging keeps the same."""
    out = dict(a)
    for k, v in b.items():
        if k not in out or _canon(v) < _canon(out[k]):
            out[k] = v
    return _capped(out)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _capped(extra: Mapping[str, Any]) -> dict[str, Any]:
    """A record's unknown fields as kept: those JSON can write again (no NaN or infinity, no lone
    surrogate), at most MAX_EXTRA_FIELDS of them and MAX_EXTRA_BYTES of JSON together, taken in
    the order of their names, the rest dropped."""
    out: dict[str, Any] = {}
    used = 0
    for k in sorted(extra):
        try:
            size = len(k.encode()) + len(
                json.dumps(extra[k], allow_nan=False, ensure_ascii=False).encode()
            )
        except ValueError, UnicodeEncodeError, TypeError:
            continue
        if len(out) == MAX_EXTRA_FIELDS or used + size > MAX_EXTRA_BYTES:
            break
        out[k], used = extra[k], used + size
    return out


@dataclass(frozen=True)
class Records:
    """The set of a cluster's records a copy holds, each checked: its founding, and every other
    by its fingerprint. Adding and merging give a new set; who is in is `work_out`'s."""

    founding: Founding
    held: Mapping[str, Record]

    @classmethod
    def start(cls, founding: Founding) -> Records:
        """The set holding a founding alone. RecordError when its signature isn't its own key's."""
        reason = check(founding, founding.fingerprint, lambda _: None)
        if reason is not None:
            raise RecordError(reason)
        return cls(founding, {founding.fingerprint: founding})

    @property
    def cluster(self) -> str:
        """The cluster's id: the founding's fingerprint."""
        return self.founding.fingerprint

    @property
    def library(self) -> str:
        return self.founding.library

    @cached_property
    def fingerprints(self) -> frozenset[str]:
        return frozenset(self.held)

    def __iter__(self) -> Iterator[Record]:
        return iter(sorted(self.held.values(), key=_sort_key))

    def __len__(self) -> int:
        return len(self.held)

    def __contains__(self, fingerprint: object) -> bool:
        return fingerprint in self.held

    @cached_property
    def _keys(self) -> dict[str, bytes]:
        """Each known key by its fingerprint: the founder's and every newcomer's."""
        out = {self.founding.signer: self.founding.key}
        for r in self.held.values():
            if isinstance(r, Introduction):
                out[r.newcomer] = r.key
        return out

    def key_of(self, fingerprint: str) -> bytes | None:
        """The public key a known fingerprint names, or None."""
        return self._keys.get(fingerprint.lower()) if isinstance(fingerprint, str) else None

    def add(self, items: Iterable[object], *, extra: bool = True) -> Added:
        """Records from another copy (their JSON, or records), each read and checked against this
        cluster and the keys held or brought by those that check with them; the rest refused with
        why. Those held already are kept once, their unknown fields joined; with `extra` False
        (records that came outside a ready connection) their unknown fields are dropped instead."""
        refused: list[Refused] = []
        pending: dict[str, Record] = {}
        for item in items:
            try:
                record = item if isinstance(item, RECORDS) else parse(item)
            except RecordError as e:
                refused.append(Refused(item, str(e)))
                continue
            if not extra and record.extra:
                record = replace(record, extra={})
            if record.fingerprint in pending:
                prior = pending[record.fingerprint]
                record = replace(record, extra=_merge_extra(prior.extra, record.extra))
            pending[record.fingerprint] = record
        held = dict(self.held)
        known = dict(self._keys)
        kept: list[Record] = []
        seen: set[str] = set()
        joined = False  # a held record's unknown fields joined with another copy's
        waiting: dict[str, list[Record]] = {}  # by the signer whose key hasn't come yet
        ready: list[Record] = []
        for fp, record in pending.items():
            if fp in held:
                seen.add(fp)
                merged = _merge_extra(held[fp].extra, record.extra)
                if merged != dict(held[fp].extra):
                    held[fp] = replace(held[fp], extra=merged)
                    joined = True
            elif isinstance(record, Founding) or record.signer in known:
                ready.append(record)
            else:
                waiting.setdefault(record.signer, []).append(record)
        while ready:  # each checked once: one whose signer another brings, once that one is in
            record = ready.pop()
            reason = check(record, self.cluster, known.get) or _too_big(record)
            if reason is not None:
                refused.append(Refused(record, reason))
                continue
            held[record.fingerprint] = record
            kept.append(record)
            seen.add(record.fingerprint)
            if isinstance(record, Introduction) and record.newcomer not in known:
                known[record.newcomer] = record.key
                ready += waiting.pop(record.newcomer, [])
        refused += [Refused(r, UNKNOWN_SIGNER) for group in waiting.values() for r in group]
        if kept:
            dropped = _settle(self.founding, held)
            refused += [
                Refused(r, dropped[r.fingerprint]) for r in kept if r.fingerprint in dropped
            ]
            kept = [r for r in kept if r.fingerprint not in dropped]
            seen -= set(dropped)
        records = (
            Records(_founding_of(held, self.cluster), held)
            if kept or joined or held != self.held
            else self
        )
        kept_sorted = tuple(sorted(kept, key=_sort_key))
        return Added(records, kept_sorted, tuple(refused), frozenset(seen))

    def add_removals(self, items: Iterable[object]) -> Added:
        """Of records from another copy, the removals alone (A8.9: a removal is taken on its
        signature and the usual checks, whoever carries it, even on a call refused), each with the
        introductions that make its remover known; nothing else among them is kept, nor any
        unknown field: they come outside a ready connection."""
        full = self.add(items, extra=False)
        removals = [r for r in full.kept if isinstance(r, Removal)]
        held_removals = [fp for fp in full.seen if isinstance(full.records.held[fp], Removal)]
        if not removals:
            return Added(self, (), full.refused, frozenset(held_removals))
        keep = {r.fingerprint: r for r in full.records._justified(removals)}
        held = dict(self.held)
        new = [r for fp, r in keep.items() if fp not in held]  # checked already: not again
        held |= {r.fingerprint: r for r in new}
        dropped = _settle(self.founding, held)
        kept = tuple(sorted((r for r in new if r.fingerprint not in dropped), key=_sort_key))
        records = Records(_founding_of(held, self.cluster), held) if kept else self
        return Added(records, kept, full.refused, frozenset(held_removals) & records.fingerprints)

    def merge(self, other: Records) -> Records:
        """The union of two copies' sets of one cluster (commutative, associative, idempotent).
        ValueError for another cluster's."""
        if other.cluster != self.cluster:
            raise ValueError("records of two clusters don't merge")
        held = dict(self.held)
        changed = False
        for fp, r in other.held.items():
            if fp not in held:
                held[fp], changed = r, True
                continue
            merged = _merge_extra(held[fp].extra, r.extra)
            if merged != dict(held[fp].extra):
                held[fp], changed = replace(held[fp], extra=merged), True
        if changed:
            _settle(self.founding, held)
        return Records(_founding_of(held, self.cluster), held) if changed else self

    def lacking(self, have: Iterable[str]) -> tuple[Record, ...]:
        """The records held whose fingerprints aren't in `have` (the other's), the founding and the
        introductions first, so each comes after the key that signs it."""
        theirs = {h.lower() for h in have if isinstance(h, str)}
        return tuple(r for r in self if r.fingerprint not in theirs)

    def to_json(self) -> list[dict[str, Any]]:
        return [r.to_json() for r in self]

    @cached_property
    def _worked_out(self) -> Cluster:
        return _work_out(self)

    def work_out(self) -> Cluster:
        """Who is in, from these records alone (A8.9)."""
        return self._worked_out

    def to_session(self) -> session.Cluster:
        """What a connection checks a key against (`session.Cluster`)."""
        return self.work_out().to_session()

    # ----- the records shown to another copy

    def vouching(self, fingerprint: str) -> tuple[Record, ...]:
        """The records that vouch for a key: its introduction, and its introducer's, back to the
        founding (A8.9), each chosen by the shortest chain (ties by time, then fingerprint); empty
        when the key isn't vouched."""
        c = self.work_out()
        return self._justified(self._chain(fingerprint.lower(), c.depth, c.vouching_intros))

    def removal_proof(self, fingerprint: str) -> tuple[Record, ...]:
        """What a refused key is handed, the records that put it out (A8.9): for a removed key,
        every removal naming it; for a key no removal names whose introductions are void (it, or
        a key that brought it, introduced by a removed key not listing it), the removals voiding
        them, after the key's own introductions back to the founding; each removal after the
        records that make its remover known. Empty for a key that is vouched and not removed, or
        that no record brings."""
        fp = fingerprint.lower()
        c = self.work_out()
        if fp in c.removed:
            removals = list(c.removals_of[fp])
            shown: tuple[Record, ...] = ()
        elif fp in c.known and fp not in c.vouched and _voiding(c, fp):
            removals = sorted({r for i, r in _voiding(c, fp)}, key=_sort_key)
            shown = self._chain(fp, c.known_depth, c.introductions_of)
            shown += tuple(sorted({i for i, r in _voiding(c, fp)} - set(shown), key=_sort_key))
        else:
            return ()
        out: dict[str, Record] = {r.fingerprint: r for r in shown}
        for removal in sorted(removals, key=_sort_key):
            for r in self._chain(removal.remover, c.known_depth, c.introductions_of):
                out.setdefault(r.fingerprint, r)
        for removal in sorted(removals, key=_sort_key):
            out[removal.fingerprint] = removal
        return self._justified(out.values())

    def _justified(self, records: Iterable[Record]) -> tuple[Record, ...]:
        """Records, then what makes each count on a copy holding less (A8.9's one member per id):
        for an introduction, the others under its id and the removals of their keys, each with the
        introductions that make its signer known; in their order, what they need after."""
        c = self.work_out()
        under: dict[str, list[Introduction]] = {}
        for i in sorted(
            (r for r in self.held.values() if isinstance(r, Introduction)), key=_sort_key
        ):
            under.setdefault(i.computer, []).append(i)  # in one order, whatever the arrival
        out: dict[str, Record] = {}
        work, brought, lined = list(records), {self.founding.signer}, set()
        while work:
            r = work.pop(0)
            if r.fingerprint in out:
                continue
            out[r.fingerprint] = r
            if r.signer not in brought:  # a signer no record here brings yet: its chain, once
                brought.add(r.signer)
                work += self._chain(r.signer, c.known_depth, c.introductions_of)
            if isinstance(r, Introduction):
                brought.add(r.newcomer)
                if r.computer not in lined:  # each id's line once: the others under it
                    lined.add(r.computer)
                    work += [i for i in under[r.computer] if i.newcomer != r.newcomer]
                # and for each introduction, the removals of the id's other keys: a chain may
                # pass through two keys of one id (an old key introduced the introducer of its
                # new one), and the new one counts only with the old one's removal
                others = [i.newcomer for i in under[r.computer]]
                if r.computer == self.founding.computer:  # the founder's id: its key too
                    others.append(self.founding.signer)
                for k in others:
                    if k != r.newcomer:
                        work += c.removals_of.get(k, ())
        return tuple(out.values())

    def removals_of_id(self, computer: str) -> tuple[Record, ...]:
        """What a proved caller claiming this id is handed when refused: the records that put out
        each key the records bring under the id and remove (A8.9), so a computer that lost its
        key and made a new one still hears it was unpaired. Empty while the id is a member."""
        c = self.work_out()
        cid = computer.lower()
        if c.member(cid) is not None:
            return ()
        out: dict[str, Record] = {}
        for fp in sorted(k for k, i in c.computer_of.items() if i == cid and k in c.removed):
            out |= {r.fingerprint: r for r in self.removal_proof(fp) if r.fingerprint not in out}
        return tuple(out.values())

    def own_removals(self, computer: str) -> tuple[Record, ...]:
        """What this computer's calls carry while it has left (A8.9): each removal it signed of
        itself, under any key its vouching introductions (or the founding) bring under its id,
        with the records that make it count; so a call made under a new key still hands it over.
        A removal another key signed naming its id is none of its own."""
        c = self.work_out()
        computer = computer.lower()
        mine = {fp for fp, g in c.vouching_intros.items() if any(i.computer == computer for i in g)}
        if self.founding.computer == computer:
            mine.add(self.founding.signer)
        out: dict[str, Record] = {}
        for fp in sorted(mine):  # only its own keys, each one's proof once
            if any(r.remover == fp for r in c.removals_of.get(fp, ())):
                for record in self.removal_proof(fp):
                    out.setdefault(record.fingerprint, record)
        return tuple(out.values())

    def _chain(
        self,
        fp: str,
        depth: Mapping[str, int],
        intros: Mapping[str, Sequence[Introduction]],
    ) -> tuple[Record, ...]:
        if fp not in depth:
            return ()
        chain: list[Record] = []
        while fp != self.founding.signer:
            best = min(
                (i for i in intros[fp] if depth.get(i.introducer, -2) == depth[fp] - 1),
                key=lambda i: (i.time, i.fingerprint),
            )
            chain.append(best)
            fp = best.introducer
        return (self.founding, *reversed(chain))

    def removal(self, key: keys.Key, removed: str, time: int) -> Removal:
        """A removal of the key `removed` by `key`, listing every introduction it signed that these
        records hold. ValueError when no record held brings that key."""
        fp = removed.lower()
        computer = self.work_out().computer_of.get(fp)
        if computer is None:
            raise ValueError(f"no record held brings the key {removed}")
        listed = (
            r.fingerprint
            for r in self.held.values()
            if isinstance(r, Introduction) and r.introducer == fp
        )
        return remove(key, self.cluster, fp, computer, listed, time)

    def rekeyed(
        self, key: keys.Key, computer: str, public: bytes, name: str, time: int
    ) -> tuple[Introduction, Removal]:
        """A member paired again in place with a new key (R20.12), by `key`: the introduction
        replacing the key the cluster holds for its id, which moves the id's line to the new key,
        and a removal of the old key listing the introductions by it these records hold, so the
        old key (a backup's, a stolen laptop's) can bring no one in after (A8.9). ValueError when
        the id is no member's, or its member already has that key."""
        held = self.work_out().member(computer)
        if held is None or held.fingerprint == keys.fingerprint(public):
            raise ValueError(f"{computer} is no member with another key")
        intro = introduce(key, self.cluster, computer, public, name, time, held.fingerprint)
        return intro, self.removal(key, held.fingerprint, time)


def take(items: Iterable[object], cluster: str | None = None) -> Added | None:
    """A set made from records alone (a newcomer's records from its introducer, a file read): the
    founding whose fingerprint is `cluster`, or the one founding among them when none is named;
    None when there is no such founding, or several and none named."""
    founds: dict[str, Founding] = {}
    rest: list[object] = []
    for item in items:
        try:
            record = item if isinstance(item, RECORDS) else parse(item)
        except RecordError:
            rest.append(item)
            continue
        if (
            isinstance(record, Founding)
            and check(record, record.fingerprint, lambda _: None) is None
        ):
            founds.setdefault(record.fingerprint, record)
        rest.append(record)
    if cluster is not None:
        founding = founds.get(cluster.lower())
    else:
        founding = next(iter(founds.values())) if len(founds) == 1 else None
    if founding is None:
        return None
    return Records.start(founding).add(rest)


# ---------- who is in


@dataclass(frozen=True)
class Member:
    """A computer in the cluster: its id, display name, public key and its fingerprint, the
    fingerprint of the key that introduced it (None for the founder's), and its order (its default
    colour's place, A8.19)."""

    computer: str
    name: str
    key: bytes
    fingerprint: str
    introducer: str | None
    order: int


@dataclass(frozen=True)
class Notice:
    """What a copy that is out says (R20.12), by its kind: REMOVED, "Desktop unpaired this computer
    on Dec 11"; LEFT, "This computer left sync on Dec 11"; VOID, "Laptop was unpaired before its
    pairing of this computer reached Studio-PC". `by` is the remover's name, `introducer` the name
    of the computer whose pairing of this one didn't count (VOID's), `time` the removal's, and
    `removal` its fingerprint."""

    kind: str
    by: str
    time: int
    removal: str
    introducer: str = ""

    @property
    def left(self) -> bool:
        return self.kind == LEFT


@dataclass(frozen=True)
class Cluster:
    """Who is in, worked out from a set of records (A8.9): each step's keys, by fingerprint."""

    cluster: str
    library: str
    members: tuple[Member, ...]
    known: frozenset[str]
    removed: frozenset[str]  # every key a removal names
    void: frozenset[str]  # the fingerprints of the void introductions
    vouched: frozenset[str]
    replaced: frozenset[str]  # keys an introduction that vouches replaces
    names: Mapping[str, str]  # each known key's latest name, members or not
    computer_of: Mapping[str, str]  # each known key's computer id
    removals: tuple[Removal, ...]
    removals_of: Mapping[str, tuple[Removal, ...]] = field(repr=False)  # by the key removed
    depth: Mapping[str, int] = field(repr=False)  # each vouched key's steps from the founder
    known_depth: Mapping[str, int] = field(repr=False)
    vouching_intros: Mapping[str, Sequence[Introduction]] = field(repr=False)
    introductions_of: Mapping[str, Sequence[Introduction]] = field(repr=False)

    def member(self, computer: str) -> Member | None:
        """The member of this id, in either case (records keep ids in lower case)."""
        cid = computer.lower()
        return next((m for m in self.members if m.computer == cid), None)

    def member_by_key(self, fingerprint: str) -> Member | None:
        fp = fingerprint.lower()
        return next((m for m in self.members if m.fingerprint == fp), None)

    def paired(self, computer: str) -> bool:
        """Whether a copy is paired (R20.9): its id a member's, with at least one other."""
        return self.member(computer) is not None and len(self.members) >= 2

    def is_in(self, fingerprint: str) -> bool:
        return self.member_by_key(fingerprint) is not None

    def to_session(self) -> session.Cluster:
        """What a connection checks a key against: the library id, each member's id and
        fingerprint, and every key removed."""
        return session.Cluster(
            self.library, {m.computer: m.fingerprint for m in self.members}, self.removed
        )

    def notice(self, fingerprint: str, computer: str | None = None) -> Notice | None:
        """What this computer's copy says once its key (`fingerprint`) is out: the first removal
        naming it (time, then fingerprint), LEFT when it signed it itself, else REMOVED; for a key
        no removal names that is known but not vouched, VOID: the removal that voids the nearest
        introduction on its way back to the founding (its introducer's removed, the pairing
        unlisted). With this computer's id, a key no record brings (one made again after it was
        lost) takes the notice of a key the records bring under that id. None while it is in, or
        no record brings it."""
        fp = fingerprint.lower()
        if computer is not None and fp not in self.known and self.member(computer) is None:
            cid = computer.lower()
            mine_ = [k for k, c in sorted(self.computer_of.items()) if c == cid]
            told = [n for n in (self.notice(k) for k in mine_) if n is not None]
            return min(told, key=lambda n: (n.time, n.removal), default=None)
        mine = self.removals_of.get(fp, ())
        if mine:
            first = min(mine, key=lambda r: (r.time, r.fingerprint))
            kind = LEFT if first.remover == fp else REMOVED
            return Notice(kind, self.names[first.remover], first.time, first.fingerprint)
        voiding = [] if fp not in self.known or fp in self.vouched else _voiding(self, fp)
        if not voiding:  # in, unknown, or out only by an introduction taking another's id
            return None
        intro, removal = voiding[0]
        return Notice(
            VOID, self.names[removal.remover], removal.time, removal.fingerprint,
            self.names[intro.introducer],
        )  # fmt: skip


def _voiding(c: Cluster, fp: str) -> list[tuple[Introduction, Removal]]:
    """The void introductions on the ways from a key back to the founding, nearest first (by
    steps, then time and fingerprint), each with the first removal voiding it."""
    out: list[tuple[Introduction, Removal]] = []
    seen, frontier = {fp}, [fp]
    while frontier:
        nxt: list[str] = []
        for key in frontier:
            for i in sorted(c.introductions_of.get(key, ()), key=lambda i: (i.time, i.fingerprint)):
                if i.fingerprint in c.void:
                    voiding = [
                        r for r in c.removals_of[i.introducer] if i.fingerprint not in r.listed
                    ]
                    out.append((i, voiding[0]))
                if i.introducer not in seen:
                    seen.add(i.introducer)
                    nxt.append(i.introducer)
        frontier = nxt
    return out


def _latest[R: Record](records: Iterable[R]) -> R | None:
    return max(records, key=lambda r: (r.time, r.fingerprint), default=None)


def _depths(founder: str, intros: Mapping[str, Sequence[Introduction]]) -> dict[str, int]:
    """Each key reachable from the founder through these introductions, by its fewest steps."""
    by_introducer: dict[str, list[Introduction]] = {}
    for group in intros.values():
        for i in group:
            by_introducer.setdefault(i.introducer, []).append(i)
    depth = {founder: 0}
    frontier = [founder]
    while frontier:
        nxt = []
        for fp in frontier:
            for i in by_introducer.get(fp, ()):
                if i.newcomer not in depth:
                    depth[i.newcomer] = depth[fp] + 1
                    nxt.append(i.newcomer)
        frontier = nxt
    return depth


def _member(
    records: Records,
    fp: str,
    computer: str,
    name: str,
    vouching: Mapping[str, Sequence[Introduction]],
    order: Mapping[str, int],
) -> Member:
    latest = _latest(vouching.get(fp, ()))
    introducer = None if fp == records.founding.signer or latest is None else latest.introducer
    key = records.key_of(fp)
    assert key is not None
    return Member(computer, name, key, fp, introducer, order[computer])


def _work_out(records: Records) -> Cluster:
    founding = records.founding
    founder = founding.signer
    intros = [r for r in records.held.values() if isinstance(r, Introduction)]
    removals = tuple(
        sorted(
            (r for r in records.held.values() if isinstance(r, Removal)),
            key=lambda r: (r.time, r.fingerprint),
        )
    )
    newest_name: dict[str, Name] = {}  # each signer's newest
    for n in (r for r in records.held.values() if isinstance(r, Name)):
        was = newest_name.get(n.signer)
        if was is None or (n.time, n.fingerprint) > (was.time, was.fingerprint):
            newest_name[n.signer] = n
    # 1. known: the founder's key, and every key an introduction by a known key brings (every
    # record held is signed by a known key: `add` keeps no other)
    by_newcomer: dict[str, list[Introduction]] = {}
    for i in intros:
        by_newcomer.setdefault(i.newcomer, []).append(i)
    known_depth = _depths(founder, by_newcomer)
    known = frozenset(known_depth)
    # 2. the removals (each counts: its remover is known) and the introductions they void
    removed_by: dict[str, list[Removal]] = {}
    for r in removals:
        if r.remover in known:
            removed_by.setdefault(r.removed, []).append(r)
    void = frozenset(
        i.fingerprint
        for i in intros
        if i.introducer in removed_by
        and any(i.fingerprint not in r.listed for r in removed_by[i.introducer])
    )
    # 3. vouched: the founder's key, and each key a non-void introduction by a vouched key brings;
    # an introduction taking another key's id without replacing it counts for nothing (one member
    # per id), though the key it brings is known
    takers = frozenset(_takers(founding, records.held))
    vouching = {
        fp: [i for i in group if i.fingerprint not in void and i.fingerprint not in takers]
        for fp, group in by_newcomer.items()
    }
    depth = _depths(founder, vouching)
    vouched = frozenset(depth)
    vouching = {fp: [i for i in g if i.introducer in vouched] for fp, g in vouching.items()}
    vouching = {fp: g for fp, g in vouching.items() if g}
    # in: vouched, until a removal names it or an introduction that vouches replaces it
    removed = frozenset(removed_by)
    replaced = frozenset(i.replaces for g in vouching.values() for i in g if i.replaces is not None)
    inside = vouched - removed - replaced
    # who each key is: its id and name from its latest vouching introduction (or the founding),
    # then its newest `name`; a key only known takes its latest introduction's
    computer_of: dict[str, str] = {founder: founding.computer}
    names: dict[str, str] = {founder: founding.name}
    joined: dict[str, tuple[int, str]] = {founder: (founding.time, founding.fingerprint)}
    for fp, group in by_newcomer.items():
        latest = _latest(vouching.get(fp) or group)
        assert latest is not None
        if fp != founder:
            computer_of[fp] = latest.computer
            names[fp] = latest.name
            joined[fp] = (latest.time, latest.fingerprint)
    for fp, newest in newest_name.items():  # every record held is signed by a known key
        names[fp] = newest.name
    # one member per id: the key whose introduction is the latest
    by_id: dict[str, str] = {}
    for fp in sorted(inside):
        other = by_id.get(computer_of[fp])
        if other is None or joined[fp] > joined[other]:
            by_id[computer_of[fp]] = fp
    # the order of ids: the founding's, then every introduction's by time and fingerprint
    order: dict[str, int] = {founding.computer: 0}
    for i in sorted(intros, key=lambda i: (i.time, i.fingerprint)):
        order.setdefault(i.computer, len(order))
    members = tuple(
        sorted(
            (
                _member(records, fp, computer, names[fp], vouching, order)
                for computer, fp in by_id.items()
            ),
            key=lambda m: m.order,
        )
    )
    return Cluster(
        records.cluster,
        founding.library,
        members,
        known,
        removed,
        void,
        vouched,
        replaced,
        names,
        computer_of,
        removals,
        {k: tuple(v) for k, v in removed_by.items()},
        depth,
        known_depth,
        vouching,
        by_newcomer,
    )


# ---------- delivering a removal


@dataclass(frozen=True)
class Delivery:
    """A call this copy still makes to hand over a removal it made (A8.9): the removal's
    fingerprint, and the computer to call with the key it is known by."""

    removal: str
    computer: str
    key: str


def deliveries(records: Records, computer: str, delivered: Iterable[str]) -> tuple[Delivery, ...]:
    """Whom this copy (`computer`) must still call to deliver the removals it made, under any of
    its keys, and not yet `delivered`: a removal of another, to the computer removed, until it
    holds it; its own (Unpair this computer), to each other member, until one holds it. A call to
    a removed key ends in a refusal carrying the removal; one to a member, in the records passed."""
    c = records.work_out()
    computer = computer.lower()
    done = {d.lower() for d in delivered}
    out: list[Delivery] = []
    for r in c.removals:
        if r.fingerprint in done or c.computer_of.get(r.remover) != computer:
            continue
        if r.remover != r.removed:
            out.append(Delivery(r.fingerprint, r.computer, r.removed))
            continue
        others = [m for m in c.members if m.computer != computer]
        out += [Delivery(r.fingerprint, m.computer, m.fingerprint) for m in others]
    return tuple(out)


def delivered(records: Records, computer: str, key: str, holds: Iterable[str]) -> frozenset[str]:
    """Of the removals this copy (`computer`) made, those delivered now that the computer with
    `key` is known to hold `holds` (a session's `theirs`, or the records its refusal carried and
    the connection closed gracefully after): a removal of another once a key of the removed
    computer (its id's, by the records) holds it; its own once another computer's key the
    records bring holds it."""
    c = records.work_out()
    computer = computer.lower()
    fp, held = key.lower(), {h.lower() for h in holds}
    return frozenset(
        r.fingerprint
        for r in c.removals
        if r.fingerprint in held
        and c.computer_of.get(r.remover) == computer
        and (
            r.removed == fp
            or c.computer_of.get(fp) == r.computer != computer  # a key of the removed computer
            or (r.remover == r.removed and c.computer_of.get(fp) not in (None, computer))
        )
    )


# ---------- clusters left, kept aside for the removals this copy made there

MAX_ASIDE = 8  # clusters kept aside at once: beyond, the oldest goes first


@dataclass(frozen=True)
class Aside:
    """The records of a cluster this copy left: alone in it, it joined another, or out of it, it
    founded anew (A8.8). They are kept only to hand out the removals this copy signed there with
    `key`, its key in that cluster (never any other key the records hold under its id), to the
    computers they remove, and are dropped once every one is delivered (A8.9)."""

    records: Records
    key: str  # this copy's key's fingerprint in that cluster

    def removals(self) -> tuple[Removal, ...]:
        """The removals this copy signed there."""
        return tuple(r for r in self.records.work_out().removals if r.remover == self.key)

    def owed(self, computer: str, delivered: Iterable[str]) -> tuple[Delivery, ...]:
        """The calls still to make to deliver them (`deliveries`, its own removals alone)."""
        mine = {r.fingerprint for r in self.removals()}
        return tuple(d for d in deliveries(self.records, computer, delivered) if d.removal in mine)

    def removes(self, fingerprint: str) -> bool:
        """Whether one of them removes this key."""
        fp = fingerprint.lower()
        return any(r.removed == fp for r in self.removals())

    def proof(self, fingerprint: str, computer: str | None = None) -> tuple[Record, ...]:
        """What a refusal of this key (or of a key under `computer`, the id it proved a key for)
        hands it: each of its removals naming it, after the records that make this copy's key
        known there."""
        fp = fingerprint.lower()
        named = [
            r for r in self.removals() if r.removed == fp or (computer and r.computer == computer)
        ]
        if not named:
            return ()
        c = self.records.work_out()
        chain = self.records._chain(self.key, c.known_depth, c.introductions_of)
        out: dict[str, Record] = {r.fingerprint: r for r in chain}
        for r in sorted(named, key=_sort_key):
            out[r.fingerprint] = r
        return tuple(out.values())

    def delivered(self, computer: str, key: str, holds: Iterable[str]) -> frozenset[str]:
        """Of its removals, those delivered now that `key` is known to hold `holds`."""
        mine = {r.fingerprint for r in self.removals()}
        return delivered(self.records, computer, key, holds) & mine


def aside_key(records: Records, computer: str, own: str) -> str:
    """This copy's key in a cluster it leaves: its own key (`own`) while that is in; else the key
    under its id that removed itself there (it left, then made a new key, A8.4), the latest;
    else `own`."""
    c = records.work_out()
    if c.is_in(own):
        return own.lower()
    left = [r for r in c.removals if r.remover == r.removed and r.computer == computer]
    return max(left, key=lambda r: (r.time, r.fingerprint)).remover if left else own.lower()


def keep_aside(
    kept: Iterable[Aside], new: Aside | None, computer: str, delivered: Iterable[str]
) -> tuple[Aside, ...]:
    """The clusters kept aside once `new` joins them: one per cluster (the newer kept), those
    with a removal still to deliver, at most MAX_ASIDE (the oldest dropped first)."""
    done = set(delivered)
    out: dict[str, Aside] = {}
    for a in (*kept, *([new] if new is not None else [])):
        out.pop(a.records.cluster, None)
        out[a.records.cluster] = a
    owing = [a for a in out.values() if a.owed(computer, done)]
    return tuple(owing[-MAX_ASIDE:])


# ---------- cluster.json


@dataclass(frozen=True)
class Kept:
    """cluster.json's content as read: the records (None when there are none it can use), the
    notice's state (the removal it is about, and whether it was closed), the fields this version
    doesn't know (the file's own, and each member's by its key), and what was wrong, for the log."""

    records: Records | None
    notice: str | None = None  # the fingerprint of the removal the notice is about
    closed: bool = False
    unknown: Mapping[str, Any] = field(default_factory=dict)
    member_unknown: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    problems: tuple[str, ...] = ()
    delivered: frozenset[str] = frozenset()  # the removals this copy made that are delivered
    # the clusters this copy left, kept aside only to hand out the removals it made there (A8.9)
    aside: tuple[Aside, ...] = ()
    # records of kinds a later version made, kept as read and written back (A2.10), never used
    later: tuple[Mapping[str, Any], ...] = ()


_FILE_FIELDS = (
    "format",
    "cluster",
    "library",
    "members",
    "removed",
    "records",
    "notice",
    "delivered",
    "aside",
)
_MEMBER_FIELDS = ("computer", "name", "key", "introducer", "order")


def from_file(data: object) -> Kept:
    """cluster.json's content (the object `store.parse_json` read; None when the file is missing
    or broken): its records read and checked, those that fail dropped and said; what is worked out
    from them (the members, the keys removed) never read, as the records say it; the notice kept
    while its removal is held; fields it doesn't know kept, and records of kinds it doesn't know
    (a later version's) kept as they are, to be written back (A2.10)."""
    if not isinstance(data, Mapping):
        return Kept(None)
    problems: list[str] = []
    unknown = {k: v for k, v in data.items() if k not in _FILE_FIELDS}
    items = data.get("records")
    if not isinstance(items, list):
        return Kept(None, unknown=unknown, problems=("records isn't a list",))
    named = data.get("cluster")
    named = named if isinstance(named, str) and _HEX64.fullmatch(named) else None
    later = tuple(
        i for i in items if isinstance(i, Mapping) and isinstance(i.get("kind"), str)
        and i["kind"] not in KINDS
    )[:MAX_OUT]  # fmt: skip
    passed = {id(i) for i in later}
    items = [i for i in items if id(i) not in passed]
    added = take(items, named)
    if added is None:
        return Kept(None, unknown=unknown, problems=("no founding of its cluster",))
    problems += [f"a record dropped: {r.reason}" for r in added.refused]
    records = added.records
    member_unknown: dict[str, dict[str, Any]] = {}
    members = data.get("members")
    for m in members if isinstance(members, list) else ():
        key = m.get("key") if isinstance(m, Mapping) else None
        if isinstance(m, Mapping) and isinstance(key, str) and _HEX64.fullmatch(key):
            extra = {k: v for k, v in m.items() if k not in _MEMBER_FIELDS}
            if extra:
                member_unknown[keys.fingerprint(bytes.fromhex(key))] = extra
    notice, closed = None, False
    raw = data.get("notice")
    if isinstance(raw, Mapping):
        fp = raw.get("removal")
        if isinstance(fp, str) and isinstance(records.held.get(fp.lower()), Removal):
            notice, closed = fp.lower(), raw.get("closed") is True
        else:
            problems.append("the notice's removal isn't held: dropped")
    aside: list[Aside] = []
    raw_aside = data.get("aside")
    for raw in raw_aside if isinstance(raw_aside, list) else ():
        items, key = (raw.get("records"), raw.get("key")) if isinstance(raw, Mapping) else (0, 0)
        taken = take(items) if isinstance(items, list) else None
        if taken is None or not isinstance(key, str) or not _HEX64.fullmatch(key):
            problems.append("an aside that isn't a cluster's records and a key: dropped")
            continue
        aside.append(Aside(taken.records, key.lower()))
    if raw_aside is not None and not isinstance(raw_aside, list):
        problems.append("aside isn't a list: dropped")
    if len(aside) > MAX_ASIDE:
        problems.append(f"more than {MAX_ASIDE} clusters aside: the oldest dropped")
        aside = aside[-MAX_ASIDE:]
    held: dict[str, Record] = {}
    for a in aside:
        held.update(a.records.held)
    held.update(records.held)
    done = data.get("delivered")
    delivered: frozenset[str] = frozenset()
    if isinstance(done, list):
        delivered = frozenset(
            d.lower()
            for d in done
            if isinstance(d, str) and isinstance(held.get(d.lower()), Removal)
        )
        if len(delivered) != len(done):
            problems.append("a delivered mark whose removal isn't held: dropped")
    elif done is not None:
        problems.append("delivered isn't a list: dropped")
    return Kept(
        records, notice, closed, unknown, member_unknown, tuple(problems), delivered, tuple(aside),
        later,
    )  # fmt: skip


def to_file(kept: Kept) -> dict[str, Any]:
    """cluster.json's content: the cluster id and library id, each member (id, name, public key,
    introducer, order), every key removed, every record, the notice's state, the removals this
    copy made that are delivered, and the fields this version doesn't know as they were read.
    ValueError without records: there is no file then."""
    if kept.records is None:
        raise ValueError("cluster.json holds a cluster's records")
    c = kept.records.work_out()
    out: dict[str, Any] = dict(kept.unknown)
    out |= {
        "format": FORMAT,
        "cluster": c.cluster,
        "library": c.library,
        "members": [
            {
                **kept.member_unknown.get(m.fingerprint, {}),
                "computer": m.computer,
                "name": m.name,
                "key": m.key.hex(),
                "introducer": m.introducer,
                "order": m.order,
            }
            for m in c.members
        ],
        "removed": sorted(c.removed),
        "records": [*kept.records.to_json(), *kept.later],
    }
    if kept.notice is not None:
        out["notice"] = {"removal": kept.notice, "closed": kept.closed}
    if kept.delivered:
        out["delivered"] = sorted(kept.delivered)
    if kept.aside:
        out["aside"] = [{"key": a.key, "records": a.records.to_json()} for a in kept.aside]
    return out
