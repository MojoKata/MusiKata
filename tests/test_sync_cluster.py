"""The cluster (src/musikata_core/sync/cluster.py; A8.9, R20.9, R20.12): each record made and
checked, its signed bytes against fixed vectors and the test's own construction of A8.9's layout;
every field's shapes (missing, `null`, empty, of another type, in upper case, at its limit and one
past, fields it doesn't know); signatures by another key, after another kind's context, cut short;
records of another cluster; who is in from tables of record sets (chains, removals listing and not
listing, removals made apart, removing each other and oneself, keys replaced, names) and from any
order and duplication of them (Hypothesis); merging; the records passed between copies, a
newcomer's vouching records and a removed computer's proof; `cluster.json` in its shapes; and two
sessions passing records in memory.

Why: who is in decides who gets the whole library and may change it on every computer. A record
that checks where it shouldn't is a stranger let in; two copies that work out different members
from the same records never agree again; a layout that drifts makes every record kept so far fail
its check on the next version (testing.md, "Shapes": `sync.cluster`)."""

import hashlib
import itertools
import json
import os
from datetime import UTC, datetime

import jsonschema
import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from musikata_core.sync import cluster, keys, session, store, wire
from musikata_core.sync.cluster import (
    ANOTHER_CLUSTER,
    BAD_SIGNATURE,
    UNKNOWN_SIGNER,
    Kept,
    RecordError,
    Records,
)
from musikata_core.sync.session import (
    NOT_ACCEPTED,
    REMOVED,
    Closed,
    Learned,
    Me,
    Ready,
    Role,
    Session,
    Standing,
)

KEY = {n: keys.key_from_seed(bytes([i + 1]) * 32) for i, n in enumerate("ABCDEFGH")}
FP = {n: keys.fingerprint(k.public) for n, k in KEY.items()}
ID = {n: f"{c * 8}-0000-4000-8000-00000000000{i + 1}" for i, (n, c) in enumerate(
    zip("ABCDEFGH", "abcdef01", strict=True))}  # fmt: skip
NAMES = dict(zip("ABCDEFGH", ["Desktop", "Laptop", "Studio-PC", "Media-PC", "Den", "Attic",
                              "Garage", "Office"], strict=True))  # fmt: skip
LIBRARY = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
OTHER_LIBRARY = "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c"
T = 1797001200000  # 2026-12-11T15:00:00.000Z
NEW = keys.key_from_seed(b"\x77" * 32)  # a computer's new key, paired again
NEW_FP = keys.fingerprint(NEW.public)


def founding(by="A", time=T, library=LIBRARY):
    return cluster.found(KEY[by], library, ID[by], NAMES[by], time)


FOUNDING = founding()
CLUSTER = FOUNDING.fingerprint
START = Records.start(FOUNDING)


def intro(by, who, time=T, replaces=None, key=None, cid=CLUSTER, name=None):
    public = (key or KEY[who]).public
    return cluster.introduce(
        KEY[by], cid, ID[who], public, name or NAMES[who], time, replaces
    )  # fmt: skip


def removal(by, who, listed=(), time=T, cid=CLUSTER, fp=None):
    return cluster.remove(
        KEY[by], cid, fp or FP[who], ID[who], [r.fingerprint for r in listed], time
    )


def named(by, name, time=T, cid=CLUSTER, key=None):
    return cluster.rename(key or KEY[by], cid, name, time)


def held(*records, start=START):
    added = start.add(records)
    assert not added.refused, added.refused
    return added.records


def who(records):
    """The members as (letter, name), in their order."""
    letter = {v: k for k, v in FP.items()} | {NEW_FP: "new"}
    return [(letter[m.fingerprint], m.name) for m in records.work_out().members]


# ---------- each record, its layout and its signature


def uuid_bytes(text):
    return bytes.fromhex(text.replace("-", ""))


def text_bytes(text):
    raw = text.encode()
    return len(raw).to_bytes(2, "big") + raw


def ms(value):
    return value.to_bytes(8, "big")


def test_each_kinds_signed_bytes_are_its_context_then_its_fields_in_a8_9s_layout():
    """A8.9: the context and a NUL, then each field in order: a UUID's 16 bytes, a key or a
    fingerprint's 32, text after its length in 2 bytes, a list after its count in 2, a time in 8."""
    i = intro("A", "B", T + 1, replaces=FP["C"])
    r = removal("A", "B", [i], T + 2)
    n = named("B", "Lap", T + 3)
    assert FOUNDING.signed == (
        b"MusiKata founding v1\0" + uuid_bytes(LIBRARY) + uuid_bytes(ID["A"]) + KEY["A"].public
        + text_bytes("Desktop") + ms(T)
    )  # fmt: skip
    assert i.signed == (
        b"MusiKata introduction v1\0" + bytes.fromhex(CLUSTER) + uuid_bytes(ID["B"])
        + KEY["B"].public + text_bytes("Laptop") + bytes.fromhex(FP["C"])
        + bytes.fromhex(FP["A"]) + ms(T + 1)
    )  # fmt: skip
    assert r.signed == (
        b"MusiKata removal v1\0" + bytes.fromhex(CLUSTER) + bytes.fromhex(FP["B"])
        + uuid_bytes(ID["B"]) + (1).to_bytes(2, "big") + bytes.fromhex(i.fingerprint)
        + bytes.fromhex(FP["A"]) + ms(T + 2)
    )  # fmt: skip
    assert n.signed == (
        b"MusiKata name v1\0" + bytes.fromhex(CLUSTER) + bytes.fromhex(FP["B"])
        + text_bytes("Lap") + ms(T + 3)
    )  # fmt: skip
    assert intro("A", "B").signed[-40:-8] == bytes.fromhex(FP["A"])
    assert intro("A", "B").signed[-72:-40] == bytes(32)  # replacing none: all zeros


# the signed bytes' SHA-256 and the records' fingerprints, for fixed keys, ids and times: any
# change to the layout or the contexts fails here (every record kept so far would fail its check)
VECTORS = {
    "founding": (
        "48b6d788632c491f2e2512c16eb326b52a674f19973ca82ef3a33bd943ea8596",
        "a17a545b8983787df83771a30f7e4d01d6316be58457f766172eee9f2087e21f",
    ),
    "introduction": (
        "8135553cbcfb5448077ec5e6ae0e57dd852f897b909da66ba99d53bffe7b4f53",
        "acac278a9031f684e49b3a5eef2ede997002e2f2d1f8bfc6cf2ece1a74b2148f",
    ),
    "removal": (
        "ae4842bd46f0d26f6a01368e27c4b071431695deba24fc39da8c6387f6fdfaed",
        "b41ee63ff5ab3d9b46fdfcf3d8271f68da8af7408053720e72cfe3c93bf6b70c",
    ),
    "name": (
        "404f278fad1728b81590585d91ef8b76e45bb1e241eece9638fef8f0b96f33b9",
        "8d1e4c694ac3fa086f621ffbf76e9c9c97b1281d3717e5f52cbc275b4cda5d6d",
    ),
}


def test_each_kind_matches_its_fixed_vector():
    i = intro("A", "B", T + 1, replaces=FP["C"])
    records = [FOUNDING, i, removal("A", "B", [i], T + 2), named("B", "Lap", T + 3)]
    for record in records:
        signed, fingerprint = VECTORS[record.kind]
        assert hashlib.sha256(record.signed).hexdigest() == signed, record.kind
        assert record.fingerprint == fingerprint, record.kind
        assert record.fingerprint == hashlib.sha256(record.signed + record.signature).hexdigest()


def test_each_record_is_signed_by_its_signer_after_its_kinds_context():
    i = intro("A", "B")
    for record, key in [
        (FOUNDING, KEY["A"]),
        (i, KEY["A"]),
        (removal("A", "B", [i]), KEY["A"]),
        (named("B", "Lap"), KEY["B"]),
    ]:
        assert keys.verify(key.public, record.kind, record.body(), record.signature)
        assert record.signer == keys.fingerprint(key.public)
        others = [k for k in cluster.KINDS if k != record.kind] + [keys.PROOF]
        assert not any(keys.verify(key.public, k, record.body(), record.signature) for k in others)


def test_a_record_written_as_json_reads_back_as_itself():
    i = intro("A", "B", replaces=FP["C"])
    for record in [FOUNDING, i, removal("A", "B", [i]), named("B", "Lap"), intro("A", "C")]:
        doc = json.loads(json.dumps(record.to_json()))
        assert cluster.parse(doc) == record
        assert cluster.parse(doc).to_json() == record.to_json()


def test_a_records_json_holds_its_kind_fields_and_signature_in_lower_case_hex():
    doc = intro("A", "B").to_json()
    assert doc == {
        "kind": "introduction",
        "cluster": CLUSTER,
        "computer": ID["B"],
        "key": KEY["B"].public.hex(),
        "name": "Laptop",
        "replaces": "0" * 64,
        "introducer": FP["A"],
        "time": "2026-12-11T15:00:00.000Z",
        "signature": doc["signature"],
    }
    assert len(doc["signature"]) == 128 and doc["signature"] == doc["signature"].lower()


@pytest.mark.parametrize(
    ("time", "text"),
    [
        (0, "1970-01-01T00:00:00.000Z"),
        (T + 7, "2026-12-11T15:00:00.007Z"),
        (cluster.MAX_TIME, "3000-12-31T23:59:59.999Z"),
        (951782400000, "2000-02-29T00:00:00.000Z"),
    ],
)
def test_a_time_is_utc_milliseconds_written_as_iso_8601(time, text):
    assert cluster.iso(time) == text
    record = intro("A", "B", time)
    assert record.to_json()["time"] == text
    assert cluster.parse(record.to_json()).time == time


# ---------- the shapes of a record's JSON

GOOD = {
    "founding": FOUNDING.to_json(),
    "introduction": intro("A", "B", replaces=FP["C"]).to_json(),
    "removal": removal("A", "B", [intro("A", "C")]).to_json(),
    "name": named("B", "Lap").to_json(),
}
FIELDS = {kind: [k for k in doc if k != "kind"] for kind, doc in GOOD.items()}


@pytest.mark.parametrize(("kind", "name"), [(k, f) for k, fs in FIELDS.items() for f in fs])
def test_a_field_missing_or_null_is_refused(kind, name):
    doc = dict(GOOD[kind])
    del doc[name]
    with pytest.raises(RecordError, match=f"no {name}"):
        cluster.parse(doc)
    with pytest.raises(RecordError, match=f"{name} is null"):
        cluster.parse({**GOOD[kind], name: None})


WRONG = {
    "library": ["", "0b6fd2a4", LIBRARY + "0", LIBRARY.replace("-", ""), "{" + LIBRARY + "}", 1],
    "computer": ["", " ", ID["A"][:-1], "urn:uuid:" + ID["A"], 7, ["x"]],
    "key": ["", "ab" * 31, "ab" * 33, "zz" * 32, 0, True, KEY["A"].public.hex()[:-1] + "g"],
    "cluster": ["", "ab" * 31, CLUSTER + "0", "0x" + CLUSTER[2:], 3, {"a": 1}],
    "replaces": ["", "ab" * 31, False, [FP["C"]]],
    "introducer": ["", "-" * 64, 1.5],
    "removed": ["", "ab", 0],
    "remover": ["", "ab" * 32 + " "],
    "signer": ["", "ab" * 31, []],
    "introductions": ["", "ab" * 32, {"a": 1}, ["ab"], [None], [1], ["ab" * 32 + "0"]],
    "name": [
        "",
        "   ",
        5,
        True,
        ["Laptop"],
        "a\x00b",
        "a\nb",
        "‮evil",
        "x" * 256,
        "é" * 128,
        "\ud800",
    ],  # fmt: skip
    "time": [
        0,
        T,
        "",
        "2026-12-11T15:00:00Z",
        "2026-12-11T15:00:00.000+00:00",
        "2026-12-11 15:00:00.000Z",
        "2026-12-11T15:00:00.0000Z",
        "2026-02-30T15:00:00.000Z",
        "10000-01-01T00:00:00.000Z",
        "-001-01-01T00:00:00.000Z",
        "2026-12-11t15:00:00.000z",
        "1969-12-31T23:59:59.999Z",
        "0000-01-01T00:00:00.000Z",
        "noon",
    ],
    "signature": ["", "ab" * 63, "ab" * 65, "zz" * 64, 0, "ab" * 32],
}


@pytest.mark.parametrize(
    ("kind", "name", "value"),
    [(k, f, v) for k, fs in FIELDS.items() for f in fs for v in WRONG[f]],
)
def test_a_field_of_another_type_empty_or_past_its_limit_is_refused(kind, name, value):
    with pytest.raises(RecordError):
        cluster.parse({**GOOD[kind], name: value})


@pytest.mark.parametrize("obj", [None, [], "founding", 1, {"kind": "Founding"}, {"kind": "join"},
                                 {"kind": None}, {"kind": ["name"]}, {}])  # fmt: skip
def test_anything_but_a_record_of_a_kind_it_knows_is_refused(obj):
    with pytest.raises(RecordError):
        cluster.parse(obj)


def test_a_record_in_upper_case_hex_and_uuids_is_the_same_record_written_back_in_lower_case():
    """Shapes: in upper case. The signed bytes are the same, so the record is too."""
    i = intro("A", "B", replaces=FP["C"])
    doc = {k: v.upper() if k not in ("kind", "name", "time") else v for k, v in i.to_json().items()}
    assert doc["computer"] == ID["B"].upper() and doc["introducer"] == FP["A"].upper()
    read = cluster.parse(doc)
    assert read == i and read.fingerprint == i.fingerprint
    assert read.to_json() == i.to_json()
    assert held(read).work_out().member(ID["B"]) is not None


def test_a_field_it_doesnt_know_is_kept_never_signed_and_the_record_still_checks():
    """Shapes: a JSON field it doesn't know (a later version's): kept with the record, written
    back, never signed, and two copies of one record differing only there are one record."""
    i = intro("A", "B")
    doc = {"later": {"colour": "#ff8800"}, **i.to_json(), "z": [1, 2]}
    read = cluster.parse(doc)
    assert read == i and read.fingerprint == i.fingerprint
    assert read.extra == {"later": {"colour": "#ff8800"}, "z": [1, 2]}
    assert read.to_json() == doc
    records = held(read)
    assert records.work_out().member(ID["B"]) is not None
    assert next(r for r in records if r == i).to_json() == doc
    assert held(i, read).held[i.fingerprint].extra == read.extra


def test_two_copies_of_a_record_with_different_unknown_fields_join_the_same_in_any_order():
    i = intro("A", "B")
    x = cluster.parse({**i.to_json(), "a": 1, "b": [2]})
    y = cluster.parse({**i.to_json(), "a": 0, "c": "z"})
    for first, second in [(x, y), (y, x)]:
        records = held(first).add([second]).records
        assert records.held[i.fingerprint].extra == {"a": 0, "b": [2], "c": "z"}
        assert held(first).merge(held(second)) == held(second).merge(held(first))
    assert held(x).add([x]).records == held(x)


# ---------- the limits

FOUR = "𝄞"  # four bytes of UTF-8


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("L" * 255, "L" * 255),
        ("L" * 256, "L" * 255),
        (FOUR * 63 + "abc", FOUR * 63 + "abc"),  # 255 bytes
        (FOUR * 64, FOUR * 63),  # 256 bytes: cut at the character's end, 252
        ("é" * 128, "é" * 127),  # 256 bytes of two-byte characters: 254
        ("a" * 254 + "é", "a" * 254),  # the last character would end past 255
        ("Lap‮top\x00", "Laptop"),  # control and bidi characters taken out
    ],
)
def test_a_display_name_is_cut_to_255_bytes_at_a_characters_end(name, kept):
    assert cluster.cut_name(name) == kept
    for record in (intro("A", "B", name=name), named("B", name), cluster.found(KEY["A"], LIBRARY,
                   ID["A"], name, T)):  # fmt: skip
        assert record.name == kept
        assert len(kept.encode()) <= 255
        assert cluster.parse(record.to_json()).name == kept


def test_a_name_of_256_bytes_signed_by_another_program_is_refused():
    doc = intro("A", "B").to_json() | {"name": FOUR * 64}
    with pytest.raises(RecordError, match="256 bytes, past 255"):
        cluster.parse(doc)


def test_a_name_with_nothing_to_show_isnt_made():
    for bad in ("", "   ", "\x00\x01"):
        with pytest.raises(ValueError, match="something to show"):
            named("B", bad)


def test_a_removal_lists_65535_introductions_and_not_one_more():
    listed = [f"{i:064x}" for i in range(65536)]
    r = cluster.remove(KEY["A"], CLUSTER, FP["B"], ID["B"], listed[:65535], T)
    assert len(r.introductions) == 65535
    assert r.signed[len(b"MusiKata removal v1\0") + 64 + 16 :][:2] == b"\xff\xff"
    assert cluster.parse(r.to_json()) == r
    assert cluster.check(r, CLUSTER, held(intro("A", "B")).key_of) is None
    with pytest.raises(ValueError, match="at most 65535"):
        cluster.remove(KEY["A"], CLUSTER, FP["B"], ID["B"], listed, T)
    with pytest.raises(RecordError, match="at most 65535"):
        cluster.parse(r.to_json() | {"introductions": listed})


@pytest.mark.parametrize("time", [-1, cluster.MAX_TIME + 1, 1.5, True, "0"])
def test_a_time_out_of_range_isnt_made(time):
    with pytest.raises(ValueError, match="UTC milliseconds"):
        named("B", "Lap", time)


def test_a_record_dated_past_3000_is_refused_as_read(tmp_path):
    """The review of S3, finding 2: a time read from another copy or cluster.json is one a date
    can be shown for on every platform and in every zone: up to the end of 3000."""
    record = named("B", "Lap", cluster.MAX_TIME).to_json()
    assert cluster.parse(record).time == cluster.MAX_TIME
    with pytest.raises(RecordError, match="after 3000"):
        cluster.parse(record | {"time": "3001-01-01T00:00:00.000Z"})
    with pytest.raises(RecordError, match="after 3000"):
        cluster.parse(record | {"time": "9999-12-31T23:59:59.999Z"})


def test_making_a_record_from_what_isnt_one_is_musikatas_mistake():
    with pytest.raises(RecordError):
        cluster.found(KEY["A"], "not a uuid", ID["A"], "Desktop", T)
    with pytest.raises(ValueError, match="32 bytes"):
        cluster.introduce(KEY["A"], CLUSTER, ID["B"], b"short", "Laptop", T)
    with pytest.raises(ValueError, match="another key than its own"):
        intro("A", "B", replaces=FP["B"])
    with pytest.raises(RecordError, match="replaces its own key"):
        cluster.parse(intro("A", "B").to_json() | {"replaces": FP["B"]})


# ---------- checking: the signature and the cluster


def resigned(record, key=None, kind=None, body=None):
    """The record signed again: by another key, after another context, or over other bytes."""
    signature = keys.sign(key or KEY["A"], kind or record.kind, body or record.body())
    return record.to_json() | {"signature": signature.hex()}


B_IN = held(intro("A", "B"))


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (lambda: resigned(intro("A", "C"), key=KEY["C"]), BAD_SIGNATURE),  # by another key
        (lambda: resigned(intro("A", "C"), kind=cluster.REMOVAL), BAD_SIGNATURE),
        (lambda: resigned(intro("A", "C"), kind=keys.PROOF), BAD_SIGNATURE),
        (lambda: resigned(intro("A", "C"), body=b"x" * 10), BAD_SIGNATURE),
        (lambda: intro("A", "C").to_json() | {"name": "Changed"}, BAD_SIGNATURE),
        (lambda: intro("A", "C").to_json() | {"time": cluster.iso(T + 1)}, BAD_SIGNATURE),
        (lambda: intro("A", "C").to_json() | {"signature": "00" * 64}, BAD_SIGNATURE),
        (lambda: named("B", "Lap").to_json() | {"signer": FP["A"]}, BAD_SIGNATURE),
        (lambda: resigned(named("B", "Lap"), key=KEY["A"]), BAD_SIGNATURE),  # B's name by A
        (lambda: intro("C", "D"), UNKNOWN_SIGNER),  # a stranger's
        (lambda: named("C", "Studio"), UNKNOWN_SIGNER),
        (lambda: removal("C", "B"), UNKNOWN_SIGNER),
        (lambda: intro("A", "C", cid=FP["A"]), ANOTHER_CLUSTER),
        (lambda: founding("B"), ANOTHER_CLUSTER),  # a second founding: another cluster's
        (lambda: founding("A", T + 1), ANOTHER_CLUSTER),
        (lambda: founding("A", library=OTHER_LIBRARY), ANOTHER_CLUSTER),
    ],
)
def test_a_record_that_doesnt_check_is_refused_with_why_and_nothing_changes(make, reason):
    added = B_IN.add([make()])
    assert [r.reason for r in added.refused] == [reason]
    assert added.records is B_IN and not added.kept


def test_checking_a_record_whose_signer_no_record_brings_says_so():
    assert cluster.check(intro("C", "D"), CLUSTER, START.key_of) == UNKNOWN_SIGNER


def test_a_signature_cut_short_or_not_hexadecimal_is_refused_before_it_is_checked():
    doc = intro("A", "C").to_json()
    for bad in (doc["signature"][:-2], doc["signature"][:-1], "zz" + doc["signature"][2:]):
        added = B_IN.add([doc | {"signature": bad}])
        assert added.refused[0].reason == "signature isn't 64 bytes in hexadecimal"


def test_a_founding_that_isnt_signed_by_its_own_key_starts_no_cluster():
    bad = cluster.parse(resigned(FOUNDING, key=KEY["B"]))
    with pytest.raises(RecordError, match=BAD_SIGNATURE):
        Records.start(bad)
    assert cluster.take([bad.to_json()]) is None


def test_the_cluster_id_is_the_foundings_fingerprint_and_every_other_record_names_it():
    assert START.cluster == FOUNDING.fingerprint == FOUNDING.cluster
    assert START.library == LIBRARY
    for record in (intro("A", "B"), removal("A", "B"), named("A", "D")):
        assert record.cluster == CLUSTER


def test_a_record_whose_signers_key_comes_with_it_is_checked_in_any_order():
    i, j = intro("A", "B"), intro("B", "C")
    n = named("C", "Studio")
    for order in itertools.permutations([n.to_json(), j.to_json(), i.to_json()]):
        added = START.add(order)
        assert not added.refused and len(added.kept) == 3


def test_a_record_whose_signers_introduction_failed_its_check_is_refused_too():
    forged = resigned(intro("A", "C"), key=KEY["C"])
    added = START.add([forged, named("C", "Studio").to_json(), intro("C", "D").to_json()])
    assert sorted(r.reason for r in added.refused) == [BAD_SIGNATURE, UNKNOWN_SIGNER,
                                                       UNKNOWN_SIGNER]  # fmt: skip
    assert len(added.records) == 1


def test_a_record_not_a_record_and_one_of_a_kind_it_doesnt_know_are_refused_and_said():
    added = START.add([{"kind": "colour", "cluster": CLUSTER}, "x", None, intro("A", "B")])
    assert [r.reason for r in added.refused] == [
        "a kind this version doesn't know: 'colour'",
        "not an object",
        "not an object",
    ]
    assert len(added.kept) == 1


# ---------- who is in: tables


def removal_of_b_listing_c():
    return removal("A", "B", [intro("B", "C", T + 1)], T + 2)


SETS = {
    "the founding alone": ([], [("A", "Desktop")]),
    "A brings B": ([intro("A", "B")], [("A", "Desktop"), ("B", "Laptop")]),
    "A brings B, B brings C": (
        [intro("A", "B"), intro("B", "C", T + 1)],
        [("A", "Desktop"), ("B", "Laptop"), ("C", "Studio-PC")],
    ),
    "B removed after seeing C join: C stands": (
        [intro("A", "B"), intro("B", "C", T + 1), removal_of_b_listing_c()],
        [("A", "Desktop"), ("C", "Studio-PC")],
    ),
    "B removed before seeing C join: C void": (
        [intro("A", "B"), intro("B", "C", T + 1), removal("A", "B", [], T + 2)],
        [("A", "Desktop")],
    ),
    "two removals of B, C listed in one only: void": (
        [
            intro("A", "B"),
            intro("A", "D"),
            intro("B", "C", T + 1),
            removal("A", "B", [intro("B", "C", T + 1)], T + 2),
            removal("D", "B", [], T + 2),
        ],
        [("A", "Desktop"), ("D", "Media-PC")],
    ),
    "two removals of B, C listed in both: stands": (
        [
            intro("A", "B"),
            intro("A", "D"),
            intro("B", "C", T + 1),
            removal("A", "B", [intro("B", "C", T + 1)], T + 2),
            removal("D", "B", [intro("B", "C", T + 1)], T + 3),
        ],
        [("A", "Desktop"), ("D", "Media-PC"), ("C", "Studio-PC")],  # D's introduction is first
    ),
    "two removals of others made apart: both stand": (
        [intro("A", "B"), intro("A", "C"), intro("A", "D"), removal("B", "C"), removal("C", "D")],
        [("A", "Desktop"), ("B", "Laptop")],
    ),
    "B and C remove each other apart: both out": (
        [intro("A", "B"), intro("A", "C"), removal("B", "C"), removal("C", "B")],
        [("A", "Desktop")],
    ),
    "B removes itself (Unpair this computer)": (
        [intro("A", "B"), intro("A", "C"), removal("B", "B")],
        [("A", "Desktop"), ("C", "Studio-PC")],
    ),
    "the founder removed, its introductions listed": (
        [intro("A", "B"), intro("A", "C"), removal("B", "A", [intro("A", "B"), intro("A", "C")])],
        [("B", "Laptop"), ("C", "Studio-PC")],
    ),
    "the founder removed by one that lists only itself": (
        [intro("A", "B"), intro("A", "C"), removal("B", "A", [intro("A", "B")])],
        [("B", "Laptop")],
    ),
    "a removed key's later introduction is void": (
        [intro("A", "B"), removal("A", "B", [], T), intro("B", "C", T + 5)],
        [("A", "Desktop")],
    ),
    "a removed key's later removal counts (A8.9: its remover is known)": (
        [intro("A", "B"), intro("A", "D"), removal("A", "B", [], T), removal("B", "D", [], T + 5)],
        [("A", "Desktop")],
    ),
    "that void newcomer's removals count too (known, voids aside)": (
        [
            intro("A", "B"),
            intro("A", "D"),
            removal("A", "B", [], T),
            intro("B", "C", T + 5),
            removal("C", "D", [], T + 6),
        ],
        [("A", "Desktop")],
    ),
    "a key replaced in place: the new one in, the old one's introductions standing": (
        [intro("A", "B"), intro("B", "C", T + 1), intro("A", "B", T + 2, FP["B"], NEW)],
        [("A", "Desktop"), ("new", "Laptop"), ("C", "Studio-PC")],
    ),
    "a key replaced, then the new one removed": (
        [
            intro("A", "B"),
            intro("A", "B", T + 2, FP["B"], NEW),
            cluster.remove(KEY["A"], CLUSTER, NEW_FP, ID["B"], [], T + 3),
        ],
        [("A", "Desktop")],
    ),
    "paired again after its removal with a new key": (
        [intro("A", "B"), removal("A", "B", [], T + 1), intro("A", "B", T + 2, key=NEW)],
        [("A", "Desktop"), ("new", "Laptop")],
    ),
    "paired again after its removal with its old key: still out": (
        [intro("A", "B"), removal("A", "B", [], T + 1), intro("A", "B", T + 2)],
        [("A", "Desktop")],
    ),
    "the founder's key replaced": (
        [intro("A", "B"), intro("B", "A", T + 1, FP["A"], NEW)],
        [("new", "Desktop"), ("B", "Laptop")],
    ),
    "the founder introduced again: its founding's id and name stay": (
        [intro("A", "B"), intro("B", "A", T + 1, name="Elsewhere")],
        [("A", "Desktop"), ("B", "Laptop")],
    ),
    "one introduced twice: once": (
        [intro("A", "B"), intro("A", "B", T + 9), intro("A", "C")],
        [("A", "Desktop"), ("B", "Laptop"), ("C", "Studio-PC")],
    ),
    "two new keys for one id at once: the later introduction keeps the id": (
        [
            intro("A", "B"),
            intro("A", "C"),
            intro("A", "B", T + 4, FP["B"], NEW),
            intro("C", "B", T + 3, FP["B"], KEY["H"]),
        ],
        [("A", "Desktop"), ("new", "Laptop"), ("C", "Studio-PC")],
    ),
    "two new keys for one id at once, the other later": (
        [
            intro("A", "B"),
            intro("A", "C"),
            intro("A", "B", T + 3, FP["B"], NEW),
            intro("C", "B", T + 4, FP["B"], KEY["H"]),
        ],
        [("A", "Desktop"), ("H", "Laptop"), ("C", "Studio-PC")],
    ),
}


@pytest.mark.parametrize("case", list(SETS))
def test_who_is_in_follows_a8_9s_three_steps(case):
    records, members = SETS[case]
    assert who(held(*records)) == members


@pytest.mark.parametrize("case", list(SETS))
def test_who_is_in_is_the_same_in_every_order_the_records_come_in(case):
    records, members = SETS[case]
    for order in itertools.islice(itertools.permutations(records), 24):
        assert who(held(*order)) == members
        one_by_one = START
        for r in order:  # one at a time: one whose signer's key hasn't come is refused for now
            one_by_one = one_by_one.add([r]).records
        assert who(one_by_one.add(order).records) == members  # and kept at the next exchange


def test_a_removal_by_a_key_no_introduction_brings_never_counts_in_a_set_made_by_hand():
    """`add` keeps no record signed by a key it doesn't know; a set built some other way still
    counts only the removals whose removers are known (A8.9's second step)."""
    stray = removal("E", "B")
    by_hand = Records(FOUNDING, {**held(intro("A", "B")).held, stray.fingerprint: stray})
    assert who(by_hand) == [("A", "Desktop"), ("B", "Laptop")]
    assert by_hand.work_out().removed == frozenset()


def test_the_steps_known_removed_void_and_vouched_are_each_given():
    c = held(intro("A", "B"), intro("B", "C", T + 1), removal("A", "B", [], T + 2)).work_out()
    assert c.known == {FP["A"], FP["B"], FP["C"]}
    assert c.removed == {FP["B"]}
    assert c.void == {intro("B", "C", T + 1).fingerprint}
    assert c.vouched == {FP["A"], FP["B"]}
    assert c.names[FP["C"]] == "Studio-PC" and c.computer_of[FP["C"]] == ID["C"]


def test_a_member_is_its_id_name_key_introducer_and_order():
    c = held(intro("A", "B"), intro("B", "C", T + 1)).work_out()
    a, b, cc = c.members
    assert (a.computer, a.name, a.key, a.fingerprint, a.introducer, a.order) == (
        ID["A"], "Desktop", KEY["A"].public, FP["A"], None, 0)  # fmt: skip
    assert (b.introducer, b.order, cc.introducer, cc.order) == (FP["A"], 1, FP["B"], 2)
    assert c.member(ID["C"]) == cc and c.member_by_key(FP["C"].upper()) == cc
    assert c.member("nobody") is None and c.member_by_key(FP["D"]) is None


def test_the_order_is_the_foundings_then_the_introductions_by_time_and_fingerprint():
    """A8.19: a computer's default colour never changes: removed members keep their places, and a
    key replaced keeps its computer's."""
    records = held(
        intro("A", "D", T + 3),
        intro("A", "B", T + 1),
        intro("A", "C", T + 2),
        removal("A", "B", [], T + 4),
        intro("A", "D", T + 5, FP["D"], NEW),
    )
    order = {m.computer: m.order for m in records.work_out().members}
    assert order == {ID["A"]: 0, ID["C"]: 2, ID["D"]: 3}
    tie = [intro("A", "B", T), intro("A", "C", T)]
    first = min(tie, key=lambda i: i.fingerprint)
    assert held(*tie).work_out().member(first.computer).order == 1


NAMED = {
    "the introduction's name until it signs one": ([], "Laptop"),
    "its newest name": ([named("B", "Lap", T + 5), named("B", "Old", T + 1)], "Lap"),
    "a name older than its introduction still wins (the newest name record)": (
        [named("B", "Early", T - 5)],
        "Early",
    ),
    "a tie by time: the higher fingerprint": (
        [named("B", "One", T + 5), named("B", "Two", T + 5)],
        max([named("B", "One", T + 5), named("B", "Two", T + 5)], key=lambda r: r.fingerprint).name,
    ),
    "another member's name record names only it": ([named("A", "Mine", T + 9)], "Laptop"),
}


@pytest.mark.parametrize("case", list(NAMED))
def test_a_members_name_is_the_newest_it_signed(case):
    records, name = NAMED[case]
    c = held(intro("A", "B"), *records).work_out()
    assert c.member(ID["B"]).name == name


def test_a_name_by_a_removed_or_void_key_names_no_member_but_says_who_removed():
    """A removed key's names aren't kept (A8.9's caps): it is named by its introduction; a key
    only void keeps its own."""
    added = START.add([intro("A", "B"), removal("A", "B", [], T + 1), named("B", "Gone", T + 2),
                       intro("B", "C", T + 3), named("C", "Void", T + 4)])  # fmt: skip
    assert [r.reason for r in added.refused] == [cluster.REMOVED_NAME]
    c = added.records.work_out()
    assert [m.name for m in c.members] == ["Desktop"]
    assert c.names[FP["B"]] == "Laptop" and c.names[FP["C"]] == "Void"


@pytest.mark.parametrize(
    ("records", "computer", "paired"),
    [
        ([], "A", False),  # alone
        ([intro("A", "B")], "A", True),
        ([intro("A", "B")], "B", True),
        ([intro("A", "B")], "C", False),
        ([intro("A", "B"), removal("A", "B")], "A", False),  # every other removed
        ([intro("A", "B"), removal("A", "B")], "B", False),
        ([intro("A", "B"), intro("A", "C"), removal("A", "B")], "C", True),
    ],
)
def test_a_copy_is_paired_when_its_id_is_a_member_with_at_least_one_other(
    records, computer, paired
):
    assert held(*records).work_out().paired(ID[computer]) is paired


def test_to_session_gives_the_library_each_members_id_and_key_and_every_key_removed():
    records = held(intro("A", "B"), intro("A", "C"), removal("A", "C"),
                   intro("A", "B", T + 5, FP["B"], NEW))  # fmt: skip
    s = records.to_session()
    assert s == session.Cluster(LIBRARY, {ID["A"]: FP["A"], ID["B"]: NEW_FP}, frozenset({FP["C"]}))
    assert s.standing(ID["C"], FP["C"]) is Standing.REMOVED
    assert s.standing(ID["B"], NEW_FP) is Standing.MEMBER
    assert s.standing(ID["B"], FP["B"]) is Standing.NEW_KEY  # the old key: refused
    assert s.standing(ID["D"], FP["D"]) is Standing.STRANGER


def test_the_notice_names_the_first_removal_of_this_computers_key_and_its_remover():
    records = held(intro("A", "B"), intro("A", "C"), removal("C", "B", [], T + 9),
                   removal("A", "B", [], T + 3))  # fmt: skip
    notice = records.work_out().notice(FP["B"])
    assert (notice.left, notice.by, notice.time) == (False, "Desktop", T + 3)
    assert notice.removal == removal("A", "B", [], T + 3).fingerprint
    assert records.work_out().notice(FP["C"]) is None
    left = held(intro("A", "B"), removal("B", "B", [], T + 2)).work_out().notice(FP["B"])
    assert (left.left, left.by) == (True, "Laptop")


# ---------- who is in: properties

POOL = [
    intro("A", "B", T + 1),
    intro("A", "C", T + 2),
    intro("B", "D", T + 3),
    intro("C", "E", T + 4),
    intro("D", "F", T + 5),
    intro("A", "B", T + 6, FP["B"], NEW),
    removal("A", "B", [intro("B", "D", T + 3)], T + 7),
    removal("C", "B", [], T + 8),
    removal("E", "C", [intro("C", "E", T + 4)], T + 9),
    removal("D", "D", [intro("D", "F", T + 5)], T + 10),
    removal("B", "A", [intro("A", "B", T + 1), intro("A", "C", T + 2)], T + 11),
    named("B", "Lap", T + 12),
    named("C", "Studio", T + 13),
    named("F", "Den2", T + 14),
    intro("E", "G", T + 15),
    removal("G", "E", [], T + 16),
]
subsets = st.lists(st.sampled_from(POOL), max_size=24)


def members_of(records):
    return [(m.computer, m.fingerprint, m.name, m.order) for m in records.work_out().members]


@given(subsets, st.randoms(use_true_random=False))
@example([], None)
def test_any_order_and_any_duplication_of_a_set_gives_the_same_members(chosen, rnd):
    one = START.add(chosen).records
    shuffled = chosen * 2
    if rnd is not None:
        rnd.shuffle(shuffled)
    other = START.add(r.to_json() for r in shuffled).records
    assert members_of(other) == members_of(one)
    by_one = START
    for r in shuffled:  # one at a time, then all again: the next exchange brings the refused
        by_one = by_one.add([r.to_json()]).records
    assert members_of(by_one.add(shuffled).records) == members_of(one)
    assert other.fingerprints == one.fingerprints


@given(subsets, subsets, subsets)
def test_merging_is_commutative_associative_and_idempotent(a, b, c):
    x, y, z = (START.add(s).records for s in (a, b, c))
    assert x.merge(y).fingerprints == y.merge(x).fingerprints
    assert x.merge(y).merge(z).fingerprints == x.merge(y.merge(z)).fingerprints
    assert x.merge(x) == x and x.merge(START) == x
    assert members_of(x.merge(y)) == members_of(y.merge(x))
    assert members_of(x.merge(y)) == members_of(START.add([*x, *y]).records)


@given(subsets)
def test_dump_then_parse_changes_nothing(chosen):
    records = START.add(chosen).records
    kept = Kept(records)
    doc = json.loads(json.dumps(cluster.to_file(kept)))
    back = cluster.from_file(doc)
    assert back.records == records and not back.problems
    assert cluster.to_file(back) == doc


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(), inner, max_size=4),
    max_leaves=12,
)


@given(st.sampled_from(list(GOOD.values())), st.sampled_from(sorted({*itertools.chain(
    *FIELDS.values()), "kind"})), json_values)  # fmt: skip
def test_any_value_in_any_field_is_read_or_refused_never_an_error_of_another_kind(doc, name, value):
    try:
        record = cluster.parse({**doc, name: value})
    except RecordError:
        return
    START.add([record])  # checked: kept or refused, never raising


@given(json_values)
def test_any_json_at_all_is_refused_as_a_record_or_a_file_never_raising(value):
    added = START.add([value])
    assert len(added.records) == 1
    kept = cluster.from_file(value)
    assert kept.records is None or kept.records.cluster


# ---------- merging, and the records passed between copies


def test_merging_two_clusters_records_is_musikatas_mistake():
    with pytest.raises(ValueError, match="two clusters"):
        START.merge(Records.start(founding("B")))


@pytest.mark.parametrize(
    ("mine", "theirs"),
    [
        ([intro("A", "B")], [intro("A", "B")]),  # the same
        ([intro("A", "B"), intro("B", "C", T + 1)], [intro("A", "B")]),  # more
        ([intro("A", "B")], [intro("A", "B"), intro("B", "C", T + 1)]),  # fewer
        ([intro("A", "B"), named("B", "x")], [intro("A", "C"), removal("C", "C")]),  # different
        ([], [intro("A", "B")]),
    ],
)
def test_each_sends_what_the_other_lacks_and_both_then_hold_the_same(mine, theirs):
    a, b = held(*mine), held(*theirs)
    to_b, to_a = a.lacking(b.fingerprints), b.lacking(a.fingerprints)
    assert {r.fingerprint for r in to_b} == a.fingerprints - b.fingerprints
    a2, b2 = a.add([r.to_json() for r in to_a]).records, b.add([r.to_json() for r in to_b]).records
    assert a2.fingerprints == b2.fingerprints == a.fingerprints | b.fingerprints
    assert members_of(a2) == members_of(b2)
    assert a2.lacking(b2.fingerprints) == ()


def test_what_is_sent_comes_founding_first_then_introductions_so_each_follows_its_signer():
    records = held(named("B", "x", T + 9), removal("A", "C", [], T + 1), intro("B", "C", T + 2),
                   intro("A", "B", T + 5))  # fmt: skip
    kinds = [r.kind for r in records.lacking([])]
    assert kinds == ["founding", "introduction", "introduction", "name", "removal"]
    assert [r.kind for r in records.lacking([FOUNDING.fingerprint.upper()])][0] == "introduction"


def test_adding_what_is_held_already_changes_nothing():
    records = held(intro("A", "B"))
    again = records.add([r.to_json() for r in records])
    assert again.records is records and not again.kept and not again.refused


def test_a_removal_lists_the_removed_keys_introductions_the_remover_holds():
    records = held(intro("A", "B"), intro("B", "C", T + 1), intro("B", "D", T + 2), intro("A", "E"))
    r = records.removal(KEY["A"], FP["B"].upper(), T + 3)
    assert set(r.introductions) == {intro("B", "C", T + 1).fingerprint,
                                    intro("B", "D", T + 2).fingerprint}  # fmt: skip
    assert r.computer == ID["B"] and r.remover == FP["A"] and r.removed == FP["B"]
    with pytest.raises(ValueError, match="no record held brings"):
        records.removal(KEY["A"], FP["G"], T)


# ---------- a newcomer's vouching records, and a removed computer's proof


def test_a_newcomers_vouching_records_are_its_introduction_back_to_the_founding():
    i, j, k = intro("A", "B"), intro("B", "C", T + 1), intro("C", "D", T + 2)
    records = held(i, j, k, intro("A", "E"), named("D", "x"))
    assert records.vouching(FP["D"]) == (FOUNDING, i, j, k)
    assert records.vouching(FP["A"]) == (FOUNDING,)
    assert records.vouching(FP["G"]) == ()
    assert held(i, removal("A", "B")).vouching(FP["B"]) == (FOUNDING, i)  # vouched, if out


def test_the_shortest_vouching_chain_is_chosen_and_never_a_void_one():
    long = [intro("A", "B"), intro("B", "C", T + 1), intro("C", "D", T + 2)]
    short = intro("A", "D", T + 5)
    assert held(*long, short).vouching(FP["D"]) == (FOUNDING, short)
    voided = held(*long, intro("A", "E"), removal("E", "B", [intro("B", "C", T + 1)], T + 3))
    assert voided.vouching(FP["D"]) == (FOUNDING, *long)
    void = held(*long, intro("A", "E"), removal("E", "B", [], T + 3))
    assert void.vouching(FP["D"]) == ()


def test_a_chain_through_an_old_key_of_the_same_id_carries_that_keys_removal():
    """The deep run's stranded copy (seed 479001599, drop 0.02): A brought C, C brought B, B
    removed C (listing its own introduction) and brought C's new key. The new key's chain runs
    through C's old one; to a copy holding only A's, B's and C's old introductions, the new key
    takes an id the old one holds without replacing it, counting for nothing, unless the old
    key's removal comes with it. It was left out (each id was looked at once, from the old key's
    introduction), so C's new key was refused by A for good, stranded."""
    c_old, b = intro("A", "C"), intro("C", "B", T + 1)
    gone = removal("B", "C", [b], T + 2)
    c_new = intro("B", "C", T + 3, key=NEW)
    full = held(c_old, b, gone, c_new)
    assert full.work_out().member(ID["C"]).fingerprint == NEW_FP
    vouching = full.vouching(NEW_FP)
    assert vouching[:4] == (FOUNDING, c_old, b, c_new) and gone in vouching
    other = copy_of(c_old, b)  # A's copy: it never heard of the removal nor the new key
    after = other.add([r.to_json() for r in vouching]).records.work_out()
    assert after.member(ID["C"]).fingerprint == NEW_FP and after.is_in(FP["B"])


def copy_of(*records):
    """Another copy holding only these records of the cluster."""
    return held(*records)


@pytest.mark.parametrize(
    ("vouching", "in_after"),
    [
        (lambda full: [r.to_json() for r in full.vouching(FP["C"])], True),
        (lambda full: [r.to_json() for r in full.vouching(FP["C"])][::-1], True),
        (lambda full: [resigned(intro("B", "C", T + 1), key=KEY["C"])], False),  # forged
        (lambda full: [intro("A", "C", cid=founding("B").fingerprint).to_json()], False),
        (lambda full: [intro("D", "C").to_json()], False),  # by a stranger
        (lambda full: [], False),
    ],
)
def test_a_newcomers_vouching_records_are_checked_against_a_copys_own(vouching, in_after):
    full = held(intro("A", "B"), intro("B", "C", T + 1))
    other = copy_of()  # the founder's copy, which hasn't heard of B or C
    added = other.add(vouching(full))
    assert added.records.work_out().is_in(FP["C"]) is in_after


def test_a_removed_computers_proof_is_the_removals_naming_it_after_their_removers_chains():
    i, j = intro("A", "B"), intro("B", "C", T + 1)
    r1, r2 = removal("C", "D", [], T + 3), removal("A", "D", [], T + 4)
    records = held(i, j, intro("A", "D"), r1, r2, named("C", "x"))
    proof = records.removal_proof(FP["D"])
    assert proof == (FOUNDING, i, j, r1, r2)
    assert records.removal_proof(FP["B"]) == ()


@pytest.mark.parametrize(
    ("proof", "out"),
    [
        ("the removal and its remover's chain", True),
        ("the removal alone, its remover unknown here", False),
        ("forged", False),
        ("of another cluster", False),
    ],
)
def test_a_removed_computer_checks_the_removal_it_is_handed_against_its_own(proof, out):
    """The refused side (D) holds only its own introduction; C, who removed it, came later."""
    i, j, d = intro("A", "B"), intro("B", "C", T + 1), intro("A", "D")
    full = held(i, j, d, removal("C", "D", [], T + 3))
    mine = copy_of(d)
    handed = {
        "the removal and its remover's chain": full.removal_proof(FP["D"]),
        "the removal alone, its remover unknown here": [removal("C", "D", [], T + 3)],
        "forged": [i, j, cluster.parse(resigned(removal("C", "D", [], T + 3), key=KEY["E"]))],
        "of another cluster": [removal("C", "D", [], T + 3, cid=FP["E"])],
    }[proof]
    after = mine.add([r.to_json() for r in handed]).records.work_out()
    assert (not after.is_in(FP["D"])) is out
    assert (after.notice(FP["D"]) is not None) is out


# ---------- a set from records alone


def test_a_set_is_made_from_the_one_founding_among_records_or_the_named_one():
    records = [intro("A", "B").to_json(), FOUNDING.to_json()]
    assert cluster.take(records).records.fingerprints == held(intro("A", "B")).fingerprints
    two = [*records, founding("B").to_json()]
    assert cluster.take(two) is None
    assert cluster.take(two, CLUSTER).records.cluster == CLUSTER
    assert cluster.take(two, CLUSTER.upper()).records.cluster == CLUSTER
    assert cluster.take(two, founding("B").fingerprint).refused[0].reason == ANOTHER_CLUSTER
    assert cluster.take([intro("A", "B")]) is None
    assert cluster.take(records, FP["C"]) is None
    assert cluster.take(["junk", FOUNDING]).refused[0].reason == "not an object"


# ---------- cluster.json

SCHEMA = os.path.join(
    os.path.dirname(cluster.__file__), "..", "schemas", "sync-cluster.v1.schema.json"
)


def schema():
    with open(SCHEMA) as f:
        return json.load(f)


def a_file(records=None, **more):
    records = records or held(intro("A", "B"), intro("A", "C"), removal("A", "C"),
                              named("B", "Lap"))  # fmt: skip
    return json.loads(json.dumps({**cluster.to_file(Kept(records)), **more}))


def test_cluster_json_holds_the_records_and_what_is_worked_out_from_them():
    doc = a_file()
    assert doc["format"] == 1 and doc["cluster"] == CLUSTER and doc["library"] == LIBRARY
    assert doc["members"] == [
        {"computer": ID["A"], "name": "Desktop", "key": KEY["A"].public.hex(), "introducer": None,
         "order": 0},
        {"computer": ID["B"], "name": "Lap", "key": KEY["B"].public.hex(), "introducer": FP["A"],
         "order": 1},
    ]  # fmt: skip
    assert doc["removed"] == [FP["C"]]
    assert [r["kind"] for r in doc["records"]] == ["founding", "introduction", "introduction",
                                                   "name", "removal"]  # fmt: skip
    jsonschema.validate(doc, schema())


def test_cluster_json_with_a_notice_is_held_to_its_schema():
    records = held(intro("A", "B"), removal("A", "B", [], T + 1))
    notice = records.work_out().notice(FP["B"]).removal
    doc = a_file(records, notice={"removal": notice, "closed": False})
    assert cluster.to_file(cluster.from_file(doc)) == doc
    jsonschema.validate(doc, schema())


def test_cluster_json_missing_or_broken_holds_no_records():
    for data in (None, store.parse_json("{", 1).data, store.parse_json("[]", 1).data):
        assert cluster.from_file(data) == Kept(None)
    with pytest.raises(ValueError, match="holds a cluster's records"):
        cluster.to_file(Kept(None))


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"records": None}, "records isn't a list"),
        ({"records": {"a": 1}}, "records isn't a list"),
        ({"records": []}, "no founding of its cluster"),
        ({"cluster": FP["E"]}, "no founding of its cluster"),
    ],
)
def test_cluster_json_without_records_it_can_use_is_said(change, problem):
    kept = cluster.from_file(a_file() | change)
    assert kept.records is None and kept.problems == (problem,)


def test_cluster_json_from_a_newer_version_is_read_and_not_written():
    text = json.dumps(a_file(format=2, later={"x": 1}))
    read = store.parse_json(text, cluster.FORMAT)
    assert read.state == store.NEWER and not read.writable
    kept = cluster.from_file(read.data)
    assert who(kept.records) == [("A", "Desktop"), ("B", "Lap")]
    assert kept.unknown == {"later": {"x": 1}}


def test_cluster_json_keeps_the_fields_it_doesnt_know_at_every_level():
    doc = a_file(later=[1, {"a": None}])
    doc["members"][1]["colour"] = "#ff8800"
    doc["records"][1]["signed_later"] = True
    kept = cluster.from_file(doc)
    out = cluster.to_file(kept)
    assert out["later"] == [1, {"a": None}]
    assert out["members"][1]["colour"] == "#ff8800"
    assert out["records"][1]["signed_later"] is True
    assert kept.records.work_out().member(ID["B"]) is not None


def test_cluster_json_reads_its_members_from_the_records_never_from_the_file():
    doc = a_file()
    doc["members"] = [{"computer": ID["E"], "name": "Intruder", "key": KEY["E"].public.hex()},
                      "junk", {"key": "zz"}]  # fmt: skip
    doc["removed"] = []
    doc["library"] = OTHER_LIBRARY
    kept = cluster.from_file(doc)
    assert who(kept.records) == [("A", "Desktop"), ("B", "Lap")]
    assert cluster.to_file(kept)["removed"] == [FP["C"]]
    assert cluster.to_file(kept)["library"] == LIBRARY


def test_cluster_json_records_that_fail_their_check_are_dropped_and_said():
    doc = a_file()
    doc["records"][1] = doc["records"][1] | {"name": "Changed"}  # B's introduction: broken
    doc["records"].append({"kind": "colour"})
    doc["records"].append(intro("A", "D", cid=FP["E"]).to_json())
    kept = cluster.from_file(doc)
    assert who(kept.records) == [("A", "Desktop")]
    assert sorted(kept.problems) == sorted([
        "a record dropped: bad signature",
        "a record dropped: unknown signer",  # B's name: its key came with the broken one
        f"a record dropped: {ANOTHER_CLUSTER}",
    ])  # fmt: skip
    assert kept.later == ({"kind": "colour"},)  # a later version's: kept (finding 12)


def test_a_later_versions_record_kinds_are_written_back_as_read():
    """A2.10 (the review of S3, finding 12): a record of a kind this version doesn't know was
    dropped at its next write; it is kept as read, written back, and never used."""
    doc = a_file()
    colour = {"kind": "colour", "computer": ID["B"], "colour": "#aa3355", "signature": "00" * 64}
    doc["records"].append(colour)
    kept = cluster.from_file(doc)
    assert kept.later == (colour,) and not kept.problems
    again = cluster.to_file(kept)
    assert again["records"][-1] == colour and cluster.from_file(again).later == (colour,)
    jsonschema.validate(json.loads(json.dumps(again)), schema())
    assert who(cluster.from_file(again).records) == who(kept.records)


def test_the_notice_closed_is_kept_across_a_restart_and_goes_when_paired_again():
    records = held(intro("A", "B"), removal("A", "B", [], T + 1))
    removal_fp = records.work_out().notice(FP["B"]).removal
    closed = Kept(records, removal_fp, closed=True)
    back = cluster.from_file(json.loads(json.dumps(cluster.to_file(closed))))
    assert (back.notice, back.closed) == (removal_fp, True)
    paired_again = Kept(records.add([intro("A", "B", T + 2, key=NEW)]).records)
    assert "notice" not in cluster.to_file(paired_again)  # a copy paired again replaces the file


@pytest.mark.parametrize(
    "notice", [{"removal": FP["E"], "closed": True}, {"removal": 5}, {"closed": True}]
)
def test_a_notice_whose_removal_isnt_held_is_dropped_and_said(notice):
    kept = cluster.from_file(a_file(notice=notice))
    assert kept.notice is None and kept.problems == ("the notice's removal isn't held: dropped",)


def test_a_notice_closed_written_as_anything_but_true_is_open():
    records = held(intro("A", "B"), removal("A", "B", [], T + 1))
    fp = records.work_out().notice(FP["B"]).removal
    for closed in ("true", 1, None):
        doc = a_file(records, notice={"removal": fp, "closed": closed})
        assert cluster.from_file(doc).closed is False


# ---------- two sessions passing records (A8.6, A8.9)


class Clock:
    def __init__(self):
        self.wall = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
        self.mono = 1000.0

    def now(self):
        return self.wall

    def monotonic(self):
        return self.mono


class Pipe:
    """Two sessions wired to each other in memory, caller and listener, each with its records."""

    def __init__(self, caller="B", listener="A", caller_records=None, listener_records=None,
                 caller_key=None):  # fmt: skip
        ck = caller_key or KEY[caller]
        self.events = {"caller": [], "listener": []}
        self.sent = {"caller": [], "listener": []}
        self.caller = Session(
            Role.CALLER, Me(ID[caller], NAMES[caller], ck), session.Cluster(), Clock(),
            why=session.SYNC, other_key=KEY[listener].public, records=caller_records,
        )  # fmt: skip
        self.listener = Session(
            Role.LISTENER, Me(ID[listener], NAMES[listener], KEY[listener]), session.Cluster(),
            Clock(), nonce=b"\x09" * 32, records=listener_records,
        )  # fmt: skip
        self.queue = []

    def side(self, name):
        return self.caller if name == "caller" else self.listener

    def out(self, name, step):
        self.events[name] += step.events
        self.sent[name] += step.send
        if step.send:
            self.queue.append(("listener" if name == "caller" else "caller", step.bytes()))

    def run(self):
        self.out("listener", self.listener.start())
        self.out("caller", self.caller.start())
        return self.flow()

    def flow(self):
        while self.queue:
            to, data = self.queue.pop(0)
            self.out(to, self.side(to).receive(data))
        return self

    def learned(self, name):
        return [r for e in self.events[name] if isinstance(e, Learned) for r in e.kept]

    def closed(self, name):
        return [e for e in self.events[name] if isinstance(e, Closed)]


def test_two_ready_sessions_pass_each_other_the_records_each_lacks():
    full = held(intro("A", "B"), intro("A", "C"), named("C", "x"))
    b_side = held(intro("A", "B"), named("B", "Lap", T + 4))
    pipe = Pipe(caller_records=b_side, listener_records=held(intro("A", "B"), intro("A", "C"),
                                                             named("C", "x")))  # fmt: skip
    pipe.run()
    assert any(isinstance(e, Ready) for e in pipe.events["caller"])
    assert pipe.caller.records.fingerprints == pipe.listener.records.fingerprints
    assert pipe.caller.records.fingerprints == full.fingerprints | b_side.fingerprints
    assert {r.kind for r in pipe.learned("caller")} == {"introduction", "name"}
    assert [r.name for r in pipe.learned("listener")] == ["Lap"]
    assert not pipe.closed("caller") and not pipe.closed("listener")
    assert pipe.caller.theirs == full.fingerprints | b_side.fingerprints  # it said so, grown
    types = [m["type"] for m in pipe.sent["caller"] + pipe.sent["listener"]]
    assert types.count("records") >= 2


def test_sessions_holding_the_same_records_say_so_and_send_none():
    records = held(intro("A", "B"))
    pipe = Pipe(caller_records=records, listener_records=records).run()
    sent = [m for m in pipe.sent["caller"] + pipe.sent["listener"] if m["type"] == "records"]
    assert [sorted(m) for m in sent] == [["have", "type"], ["have", "type"]]
    assert not pipe.learned("caller") and not pipe.learned("listener")


def test_a_newcomer_calling_a_copy_that_lacks_its_introduction_is_let_in_by_its_vouching_records():
    full = held(intro("A", "B"), intro("B", "C", T + 1))
    pipe = Pipe(caller="C", listener="A", caller_records=full, listener_records=START).run()
    proof = next(m for m in pipe.sent["caller"] if m["type"] == "proof")
    assert [r["kind"] for r in proof["records"]] == ["founding", "introduction", "introduction"]
    assert any(isinstance(e, Ready) for e in pipe.events["listener"])
    assert pipe.listener.records.fingerprints == full.fingerprints


def test_a_newcomers_forged_vouching_records_let_nothing_in_and_are_passed_by():
    forged = cluster.parse(resigned(intro("A", "C"), key=KEY["C"]))  # C's own, as A's
    shown = Records(FOUNDING, {FOUNDING.fingerprint: FOUNDING, forged.fingerprint: forged})
    pipe = Pipe(caller="C", listener="A", caller_records=shown, listener_records=START).run()
    proof = next(m for m in pipe.sent["caller"] if m["type"] == "proof")
    assert len(proof["records"]) == 2
    assert [e.reason for e in pipe.closed("listener")] == [session.NOT_IN_CLUSTER]
    assert pipe.listener.records is START
    assert not any(isinstance(e, Learned) for e in pipe.events["listener"])


def test_a_removed_caller_is_handed_its_removal_and_learns_it_is_out():
    full = held(intro("A", "B"), intro("A", "C"), intro("C", "D", T + 1),
                removal("D", "B", [], T + 2))  # fmt: skip
    pipe = Pipe(caller="B", listener="A", caller_records=held(intro("A", "B")),
                listener_records=full).run()  # fmt: skip
    bye = next(m for m in pipe.sent["listener"] if m["type"] == "bye")
    assert bye["reason"] == NOT_ACCEPTED
    assert [r["kind"] for r in bye["records"]] == ["founding", "introduction", "introduction",
                                                   "removal"]  # fmt: skip
    (closed,) = pipe.closed("caller")
    assert closed.by_other and closed.reason == NOT_ACCEPTED
    after = pipe.caller.records.work_out()
    assert not after.is_in(FP["B"]) and after.notice(FP["B"]).by == "Media-PC"
    assert [e.reason for e in pipe.closed("listener")] == [REMOVED]


def test_a_refusal_handing_removals_is_delivered_only_once_the_removed_key_says_it_holds_them():
    """A8.9 (the review of S3, finding 7): a refusal that hands a removed key its removals waits
    for that key's bye, which says what it holds now; only those count as delivered (`theirs`),
    never TLS's goodbye. Its Closed comes once that bye is read."""
    full = held(intro("A", "B"), intro("A", "C"), intro("C", "D", T + 1),
                removal("D", "B", [], T + 2))  # fmt: skip
    gone = full.work_out().removals_of[FP["B"]][0].fingerprint
    pipe = Pipe(caller="B", listener="A", caller_records=held(intro("A", "B")),
                listener_records=full).run()  # fmt: skip
    answer = [m for m in pipe.sent["caller"] if m["type"] == "bye"]
    assert len(answer) == 1 and answer[0]["reason"] == f"{REMOVED}: {session.THIS_COMPUTER}"
    assert gone in pipe.listener.theirs and pipe.listener.closed
    (closed,) = pipe.closed("listener")
    assert closed.reason == REMOVED and not closed.by_other and gone in closed.handed


def refused_and_waiting():
    """A listener that refused a removed caller, handing it its removal, waiting for its bye."""
    full = held(intro("A", "B"), intro("A", "C"), intro("C", "D", T + 1),
                removal("D", "B", [], T + 2))  # fmt: skip
    pipe = Pipe(caller="B", listener="A", caller_records=held(intro("A", "B")),
                listener_records=full)  # fmt: skip
    pipe.out("listener", pipe.listener.start())
    pipe.out("caller", pipe.caller.start())
    while pipe.queue and not any(m["type"] == "bye" for m in pipe.sent["listener"]):
        to, data = pipe.queue.pop(0)
        pipe.out(to, pipe.side(to).receive(data))
    assert not pipe.listener.closed and not pipe.closed("listener")
    return pipe


def test_a_refusal_never_answered_is_said_after_its_wait_with_nothing_delivered():
    pipe = refused_and_waiting()
    listener, clock = pipe.listener, pipe.listener.clock
    assert listener.deadline == clock.mono + session.ANSWER_FOR
    clock.mono += session.ANSWER_FOR - 1
    assert listener.tick().events == [] and not listener.closed
    clock.mono += 1
    (closed,) = [e for e in listener.tick().events if isinstance(e, Closed)]
    assert closed.reason == REMOVED and listener.closed and listener.deadline is None


@pytest.mark.parametrize("how", ["end", "close", "malformed", "another message", "bye, nothing"])
def test_a_refusal_waiting_for_its_answer_is_said_whatever_else_ends_it(how):
    pipe = refused_and_waiting()
    listener = pipe.listener
    if how == "end":
        step = listener.end()
    elif how == "close":
        step = listener.close(session.DONE)
    elif how == "malformed":
        step = listener.receive(wire.encode({"type": "bye"}))
    elif how == "another message":
        step = listener.receive(wire.encode(wire.Ping().to_wire()))
    else:
        step = listener.receive(wire.encode(wire.Bye(NOT_ACCEPTED, ()).to_wire()))
    (closed,) = [e for e in step.events if isinstance(e, Closed)]
    assert closed.reason == REMOVED and listener.closed
    assert step.send == []  # nothing more said: its bye went


def test_a_removed_keys_answer_counts_only_the_removals_it_was_handed():
    pipe = refused_and_waiting()
    other = held(intro("A", "C"), removal("A", "C", [], T + 3))
    forged = {"kind": "removal", "nonsense": True}
    said = (*[r.to_json() for r in other.held.values()], forged)
    handed = set(pipe.listener._refused.handed)
    pipe.listener.receive(wire.encode(wire.Bye(NOT_ACCEPTED, said).to_wire()))
    assert pipe.listener.closed and pipe.listener.theirs <= handed  # only what it was handed
    assert not any(r.kind == "removal" and r.fingerprint in pipe.listener.theirs
                   for r in other.held.values())  # fmt: skip


def test_a_forged_removal_in_a_bye_takes_no_one_out():
    mine = held(intro("A", "B"))
    caller = Session(Role.CALLER, Me(ID["B"], "Laptop", KEY["B"]), session.Cluster(), Clock(),
                     why=session.SYNC, other_key=KEY["A"].public, records=mine)  # fmt: skip
    caller.start()
    forged = cluster.parse(resigned(removal("A", "B"), key=KEY["E"]))
    step = caller.receive(wire.encode(wire.Bye(NOT_ACCEPTED, (forged.to_json(),)).to_wire()))
    (learned,) = [e for e in step.events if isinstance(e, Learned)]
    assert not learned.kept and learned.refused[0].reason == BAD_SIGNATURE
    assert caller.records.work_out().is_in(FP["B"])


def test_records_arriving_mid_connection_that_remove_the_other_end_it_with_the_proof():
    records = held(intro("A", "B"), intro("A", "C"))
    pipe = Pipe(caller_records=records, listener_records=records).run()
    grown = records.add([removal("C", "B", [], T + 5)]).records
    pipe.out("listener", pipe.listener.hold(grown))
    pipe.flow()
    assert [e.reason for e in pipe.closed("listener")] == [REMOVED]
    assert not pipe.caller.records.work_out().is_in(FP["B"])
    assert pipe.caller.closed


def test_records_arriving_that_remove_this_side_end_the_connection():
    records = held(intro("A", "B"), intro("A", "C"))
    pipe = Pipe(caller_records=records, listener_records=records).run()
    pipe.out("caller", pipe.caller.hold(records.add([removal("C", "A", [], T + 5)]).records))
    pipe.flow()
    assert [(e.reason, e.detail) for e in pipe.closed("listener")] == [
        (REMOVED, session.THIS_COMPUTER)]  # fmt: skip


def test_hold_says_records_again_only_when_they_grew():
    records = held(intro("A", "B"))
    pipe = Pipe(caller_records=records, listener_records=records).run()
    assert pipe.caller.hold(records).send == []
    grown = records.add([named("B", "New", T + 9)]).records
    said, pushed = pipe.caller.hold(grown).send
    assert said["type"] == "records" and grown.held.keys() == set(said["have"])
    assert pushed["records"] == [named("B", "New", T + 9).to_json()]  # what the other lacks


def test_a_session_without_records_answers_records_as_a_type_it_doesnt_know():
    pipe = Pipe(caller_records=held(intro("A", "B")), listener_records=None)
    pipe.listener = Session(Role.LISTENER, Me(ID["A"], "Desktop", KEY["A"]), held(
        intro("A", "B")).to_session(), Clock(), nonce=b"\x09" * 32)  # fmt: skip
    pipe.run()
    assert {"type": "unknown", "of": "records"} in pipe.sent["listener"]
    assert not pipe.closed("caller")


def test_records_past_a_messages_1_mib_go_in_several_and_one_that_never_fits_is_passed_by():
    many = [intro("A", "B", T, name="n" * 255)] * 2000  # 2,000 of 700 bytes: past 1 MiB
    huge = cluster.remove(KEY["A"], CLUSTER, FP["C"], ID["C"], [f"{i:064x}" for i in range(20000)],
                          T)  # fmt: skip
    chunks = session.chunks([*many, huge])
    assert len(chunks) >= 2 and sum(map(len, chunks)) == len(many)
    for chunk in chunks:
        wire.encode(wire.Records(records=chunk).to_wire())  # within 1 MiB
    big = wire.Bye(NOT_ACCEPTED, tuple(r.to_json() for r in many))
    fitted = session._fitted(big)
    assert (
        0 < len(fitted.records) < len(many) and fitted.records == big.records[: len(fitted.records)]
    )
    wire.encode(fitted.to_wire())
    small = wire.Bye(NOT_ACCEPTED, (FOUNDING.to_json(),))
    assert session._fitted(small) is small


def test_any_time_a_records_message_comes_before_ready_it_is_out_of_step():
    records = held(intro("A", "B"))
    listener = Session(Role.LISTENER, Me(ID["A"], "Desktop", KEY["A"]), session.Cluster(),
                       Clock(), nonce=b"\x09" * 32, records=records)  # fmt: skip
    listener.start()
    step = listener.receive(wire.encode(wire.Records(have=()).to_wire()))
    assert [e.reason for e in step.events if isinstance(e, Closed)] == [session.OUT_OF_STEP]


# ---------- out: a stranded newcomer, removals delivered, a self-removal under a lost key


def notice_of(records, who):
    n = records.work_out().notice(FP[who])
    return None if n is None else (n.kind, n.by, n.introducer)


VOIDED = {
    "its introducer removed by a removal not listing it": (
        [intro("A", "B"), intro("B", "C", T + 1), removal("A", "B", [], T + 2)],
        "C",
        (cluster.VOID, "Desktop", "Laptop"),
    ),
    "two removals of its introducer, one listing it": (
        [
            intro("A", "B"),
            intro("A", "D"),
            intro("B", "C", T + 1),
            removal("A", "B", [intro("B", "C", T + 1)], T + 2),
            removal("D", "B", [], T + 3),
        ],
        "C",
        (cluster.VOID, "Media-PC", "Laptop"),
    ),
    "a key it brought in turn: the nearest void introduction": (
        [intro("A", "B"), intro("B", "C", T + 1), intro("C", "D", T + 2),
         removal("A", "B", [], T + 3)],
        "D",
        (cluster.VOID, "Desktop", "Laptop"),
    ),
    "voided, then removed itself: the removal": (
        [intro("A", "B"), intro("B", "C", T + 1), removal("A", "B", [], T + 2),
         removal("A", "C", [], T + 4)],
        "C",
        (cluster.REMOVED, "Desktop", ""),
    ),
    "voided, and it left: left": (
        [intro("A", "B"), intro("B", "C", T + 1), removal("A", "B", [], T + 2),
         removal("C", "C", [], T + 4)],
        "C",
        (cluster.LEFT, "Studio-PC", ""),
    ),
    "brought by two, both removed unlisting it: the earlier pairing": (
        [intro("A", "B"), intro("A", "D"), intro("B", "C", T + 1), intro("D", "C", T + 2),
         removal("A", "B", [], T + 3), removal("A", "D", [], T + 4)],
        "C",
        (cluster.VOID, "Desktop", "Laptop"),
    ),
    "listed: in, no notice": (
        [intro("A", "B"), intro("B", "C", T + 1), removal_of_b_listing_c()],
        "C",
        None,
    ),
    "a key replaced: no notice": (
        [intro("A", "B"), intro("A", "B", T + 2, FP["B"], NEW)],
        "B",
        None,
    ),
    "a key no record brings: none": ([intro("A", "B")], "E", None),
}  # fmt: skip


@pytest.mark.parametrize("case", list(VOIDED))
def test_a_stranded_newcomers_notice_names_its_introducer_and_the_remover_in_every_order(case):
    """R20.12: "Laptop was unpaired before its pairing of this computer reached Studio-PC.": the
    computer whose introduction of it is void, and who removed that computer."""
    records, who_, notice = VOIDED[case]
    for order in itertools.islice(itertools.permutations(records), 24):
        assert notice_of(START.add(order).records, who_) == notice


def test_a_void_notice_points_at_the_removal_that_voids_it():
    r = removal("A", "B", [], T + 2)
    c = held(intro("A", "B"), intro("B", "C", T + 1), r).work_out()
    n = c.notice(FP["C"])
    assert (n.removal, n.time, n.left) == (r.fingerprint, T + 2, False)
    assert not c.paired(ID["C"])  # its card's sync icon goes, as for a removed computer


@pytest.mark.parametrize("case", [k for k, v in VOIDED.items() if v[2] is not None])
def test_the_records_that_put_a_key_out_are_handed_and_checked_by_its_own_copy(case):
    """A8.9: the refusal of a key the records put out carries them: a removal naming it, or the
    removals voiding its introductions with its introductions back to the founding, each after
    its remover's; the refused copy, holding only what it held when paired, works out the same
    notice."""
    records, who_, notice = VOIDED[case]
    full = held(*records)
    mine = START.add([r for r in records if r.kind == "introduction"]).records
    handed = full.removal_proof(FP[who_])
    assert handed and handed[0] == FOUNDING
    assert [r.kind for r in handed].count("removal") >= 1
    after = mine.add([r.to_json() for r in handed]).records
    assert notice_of(after, who_) == notice


def test_no_records_are_handed_for_a_key_that_is_in_or_unknown():
    records = held(intro("A", "B"), intro("A", "B", T + 2, FP["B"], NEW))
    assert records.removal_proof(NEW_FP) == records.removal_proof(FP["B"]) == ()
    assert records.removal_proof(FP["E"]) == ()


def test_taking_removals_alone_keeps_each_with_its_removers_introductions_and_nothing_else():
    carried = [intro("A", "B"), intro("B", "C", T + 1), removal("C", "B", [], T + 2),
               named("B", "x"), intro("A", "D")]  # fmt: skip
    added = START.add_removals(r.to_json() for r in carried)
    assert {r.kind for r in added.kept} == {"introduction", "removal"}
    assert added.records.fingerprints == {
        FOUNDING.fingerprint, carried[0].fingerprint, carried[1].fingerprint, carried[2].fingerprint
    }  # fmt: skip
    assert added.seen == {carried[2].fingerprint}
    none = START.add_removals([intro("A", "B").to_json()])
    assert none.records is START and not none.kept and not none.seen
    again = added.records.add_removals([carried[2]])
    assert again.records is added.records and again.seen == {carried[2].fingerprint}


def test_adding_says_every_record_among_them_now_held_new_or_not():
    records = held(intro("A", "B"))
    added = records.add([intro("A", "B"), named("B", "x"), intro("C", "D"), "junk"])
    assert added.seen == {intro("A", "B").fingerprint, named("B", "x").fingerprint}


# the removals a copy must still deliver, and to whom (A8.9)

R_AB = removal("A", "B", [], T + 1)
R_BA = removal("B", "A", [], T + 2)
LEAVE_B = removal("B", "B", [], T + 3)
DELIVERIES = {
    "a removal of another: to it": ([intro("A", "B"), R_AB], "A", (), [(R_AB, "B", FP["B"])]),
    "delivered: none": ([intro("A", "B"), R_AB], "A", (R_AB.fingerprint,), []),
    "made by another: none for this copy": ([intro("A", "B"), R_AB], "C", (), []),
    "the removed computer delivers nothing": ([intro("A", "B"), R_AB], "B", (), []),
    "two removed each other: each its own": (
        [intro("A", "B"), intro("A", "C"), R_AB, R_BA], "B", (), [(R_BA, "A", FP["A"])]),
    "its own removal: to every other member": (
        [intro("A", "B"), intro("A", "C"), LEAVE_B], "B", (),
        [(LEAVE_B, "A", FP["A"]), (LEAVE_B, "C", FP["C"])]),
    "its own, under a key it has since lost: still": (
        [intro("A", "B"), intro("A", "C"), LEAVE_B, intro("C", "B", T + 9, key=NEW)], "B", (),
        [(LEAVE_B, "A", FP["A"]), (LEAVE_B, "C", FP["C"])]),
    "its own, delivered: none": (
        [intro("A", "B"), LEAVE_B], "B", (LEAVE_B.fingerprint.upper(),), []),
    "its own with no other member: none": ([intro("A", "B"), R_AB, removal("A", "A")], "A",
                                           (R_AB.fingerprint,), []),
}  # fmt: skip


@pytest.mark.parametrize("case", list(DELIVERIES))
def test_whom_a_copy_still_calls_to_deliver_a_removal_it_made_in_every_order(case):
    records, me, done, want = DELIVERIES[case]
    expected = [cluster.Delivery(r.fingerprint, ID[c], fp) for r, c, fp in want]
    for order in itertools.islice(itertools.permutations(records), 24):
        assert list(cluster.deliveries(START.add(order).records, ID[me], done)) == expected


@pytest.mark.parametrize(
    ("records", "me", "key", "holds", "done"),
    [
        ([intro("A", "B"), R_AB], "A", FP["B"], [R_AB], [R_AB]),  # the removed holds it
        ([intro("A", "B"), intro("A", "C"), R_AB], "A", FP["C"], [R_AB], []),  # another does
        ([intro("A", "B"), R_AB], "A", FP["B"], [], []),
        ([intro("A", "B"), R_AB], "B", FP["A"], [R_AB], []),  # not this copy's
        ([intro("A", "B"), LEAVE_B], "B", FP["A"], [LEAVE_B], [LEAVE_B]),  # its own: any other
        ([intro("A", "B"), LEAVE_B, intro("A", "B", T + 9, key=NEW)], "B", NEW_FP, [LEAVE_B], []),
    ],
)
def test_a_removal_is_delivered_once_the_computer_it_goes_to_is_known_to_hold_it(
    records, me, key, holds, done
):
    held_ = held(*records)
    got = cluster.delivered(held_, ID[me], key.upper(), [r.fingerprint.upper() for r in holds])
    assert got == {r.fingerprint for r in done}


def test_cluster_json_keeps_the_removals_delivered_and_drops_marks_it_cant_use():
    records = held(intro("A", "B"), R_AB)
    doc = a_file(records)
    assert "delivered" not in doc
    kept = cluster.from_file(a_file(records, delivered=[R_AB.fingerprint.upper()]))
    assert kept.delivered == {R_AB.fingerprint} and not kept.problems
    out = cluster.to_file(kept)
    assert out["delivered"] == [R_AB.fingerprint]
    jsonschema.validate(out, schema())
    assert cluster.from_file(out) == kept
    stale = cluster.from_file(a_file(records, delivered=[FP["E"], R_AB.fingerprint, 3]))
    assert stale.delivered == {R_AB.fingerprint}
    assert stale.problems == ("a delivered mark whose removal isn't held: dropped",)
    assert cluster.from_file(a_file(records, delivered="x")).problems == (
        "delivered isn't a list: dropped",)  # fmt: skip


# each refusal carrying its records, two sessions piped


def test_a_stranded_newcomer_calling_a_copy_holding_the_voiding_removal_is_told():
    full = held(intro("A", "B"), intro("B", "C", T + 1))
    listener = held(intro("A", "B"), removal("A", "B", [], T + 2))  # never heard of C's joining
    pipe = Pipe(caller="C", listener="A", caller_records=full, listener_records=listener).run()
    (closed,) = pipe.closed("listener")
    assert closed.reason == session.NOT_IN_CLUSTER and closed.handed
    bye = next(m for m in pipe.sent["listener"] if m["type"] == "bye")
    assert bye["reason"] == NOT_ACCEPTED
    assert [r["kind"] for r in bye["records"]].count("removal") == 1
    assert notice_of(pipe.caller.records, "C") == (cluster.VOID, "Desktop", "Laptop")
    assert pipe.listener.records is listener  # its records pass by: C isn't let in


def test_a_stranded_newcomer_called_by_a_member_is_told_by_the_callers_refusal():
    full = held(intro("A", "B"), intro("B", "C", T + 1))
    member = full.add([removal("A", "B", [], T + 2)]).records
    pipe = Pipe(caller="A", listener="C", caller_records=member, listener_records=full).run()
    assert [e.reason for e in pipe.closed("caller")] == [session.NOT_IN_CLUSTER]
    assert notice_of(pipe.listener.records, "C") == (cluster.VOID, "Desktop", "Laptop")


def test_a_remover_calling_the_computer_it_removed_hands_it_the_removal():
    records = held(intro("A", "B"), R_AB)
    pipe = Pipe(caller="A", listener="B", caller_records=records,
                listener_records=held(intro("A", "B"))).run()  # fmt: skip
    (closed,) = pipe.closed("caller")
    assert closed.reason == REMOVED and R_AB.fingerprint in closed.handed
    assert cluster.delivered(records, ID["A"], FP["B"], closed.handed) == {R_AB.fingerprint}
    assert notice_of(pipe.listener.records, "B") == (cluster.REMOVED, "Desktop", "")


def test_two_copies_that_removed_each_other_each_hand_over_their_removal_and_both_are_told():
    base = [intro("A", "B"), intro("A", "C")]
    a, b = held(*base, R_AB), held(*base, R_BA)
    one = Pipe(caller="A", listener="B", caller_records=a, listener_records=b).run()
    two = Pipe(caller="B", listener="A", caller_records=one.listener.records,
               listener_records=a).run()  # fmt: skip
    assert notice_of(one.listener.records, "B") == (cluster.REMOVED, "Desktop", "")
    assert notice_of(two.listener.records, "A") == (cluster.REMOVED, "Laptop", "")
    for pipe in (one, two):
        assert pipe.caller.closed and pipe.listener.closed


def test_a_self_removal_under_a_lost_key_is_carried_by_a_call_with_the_new_key_and_taken():
    """The listener refuses the new key, takes the removal it carries, drops the member, and its
    refusal carries the removal back: the caller knows it is delivered."""
    mine = held(intro("A", "B"), intro("A", "C"), LEAVE_B)
    pipe = Pipe(caller="B", listener="A", caller_records=mine, caller_key=NEW,
                listener_records=held(intro("A", "B"), intro("A", "C"))).run()  # fmt: skip
    proof = next(m for m in pipe.sent["caller"] if m["type"] == "proof")
    assert LEAVE_B.to_json() in proof["records"]
    (learned,) = [e for e in pipe.events["listener"] if isinstance(e, Learned)]
    assert LEAVE_B in learned.kept
    assert pipe.listener.records.work_out().member(ID["B"]) is None
    assert [e.reason for e in pipe.closed("listener")] == [session.NOT_IN_CLUSTER]
    assert LEAVE_B.fingerprint in pipe.caller.theirs
    assert cluster.delivered(mine, ID["B"], FP["A"], pipe.caller.theirs) == {LEAVE_B.fingerprint}


def test_a_self_removal_carried_with_the_key_still_held_is_taken_and_refused_as_removed():
    mine = held(intro("A", "B"), intro("A", "C"), LEAVE_B)
    pipe = Pipe(caller="B", listener="A", caller_records=mine,
                listener_records=held(intro("A", "B"), intro("A", "C"))).run()  # fmt: skip
    assert [e.reason for e in pipe.closed("listener")] == [REMOVED]
    assert LEAVE_B.fingerprint in pipe.caller.theirs
    assert not pipe.listener.records.work_out().is_in(FP["B"])


def test_a_refused_callers_records_other_than_removals_and_forged_removals_are_not_taken():
    forged = cluster.parse(resigned(removal("B", "C"), key=KEY["E"]))
    stray = named("B", "Not kept", T + 9)
    mine = Records(FOUNDING, {**held(intro("A", "B"), LEAVE_B).held, stray.fingerprint: stray,
                              forged.fingerprint: forged})  # fmt: skip
    listener = held(intro("A", "B"), intro("A", "C"))
    pipe = Pipe(caller="B", listener="A", caller_records=mine, caller_key=NEW,
                listener_records=listener)  # fmt: skip
    pipe.run()
    assert stray.fingerprint not in pipe.listener.records
    assert forged.fingerprint not in pipe.listener.records
    assert LEAVE_B.fingerprint in pipe.listener.records


# ---------- a replaced key (review, finding 1 and 6)


def rekeyed_b():
    """B (Laptop) paired again in place with a new key by A: its introduction and the removal of
    its old key."""
    records = held(intro("A", "B"), intro("A", "C"))
    return records.add(records.rekeyed(KEY["A"], ID["B"], NEW.public, "Laptop", T + 5)).records


def test_pairing_again_in_place_removes_the_old_key_listing_what_it_introduced():
    records = held(intro("A", "B"), intro("B", "D", T + 1))
    new_intro, gone = records.rekeyed(KEY["A"], ID["B"], NEW.public, "Laptop", T + 5)
    assert new_intro.replaces == FP["B"] and new_intro.computer == ID["B"]
    assert (gone.removed, gone.computer, gone.remover) == (FP["B"], ID["B"], FP["A"])
    assert gone.introductions == (intro("B", "D", T + 1).fingerprint,)
    after = records.add([new_intro, gone]).records.work_out()
    assert after.member(ID["B"]).fingerprint == NEW_FP and after.is_in(FP["D"])
    for bad in (ID["E"], ID["A"]):  # no member, or the member already has the key
        with pytest.raises(ValueError, match="no member with another key"):
            records.rekeyed(KEY["A"], bad, KEY["A"].public, "x", T)


def test_a_replaced_keys_later_introductions_are_void_and_take_no_ones_id():
    """Review finding 1: whoever holds the old key (a backup, a stolen laptop re-keyed instead of
    unpaired) brings no one in after the computer is paired again, nor takes a member's id."""
    records = rekeyed_b()
    evil = intro("B", "E", T + 9)
    take = intro("B", "C", T + 10, replaces=FP["C"], key=KEY["H"])
    for order in itertools.permutations([evil, take]):
        c = records.add(order).records.work_out()
        assert not c.is_in(FP["E"]) and not c.is_in(FP["H"])
        assert c.member(ID["C"]).fingerprint == FP["C"]
    assert records.to_session().standing(ID["B"], FP["B"]) is Standing.REMOVED


def test_a_newcomer_brought_by_a_replaced_key_is_refused_by_a_copy():
    records = rekeyed_b()
    theirs = records.add([intro("B", "E", T + 9)]).records
    pipe = Pipe(caller="E", listener="A", caller_records=theirs, listener_records=records).run()
    assert [e.reason for e in pipe.closed("listener")] == [session.NOT_IN_CLUSTER]
    assert not pipe.listener.records.work_out().is_in(FP["E"])
    assert notice_of(pipe.caller.records, "E") == (cluster.VOID, "Desktop", "Laptop")


def test_a_key_put_back_from_a_backup_and_paired_again_is_refused_with_its_notice():
    """Review finding 6: B re-keyed to NEW, then its old key restored from a backup and
    introduced again under its id. Pairing again then makes a new key first (S2); here the old
    key's outcome is a clear refusal with its notice, never a silent nothing: the removal that
    re-keying signed names it."""
    restored = rekeyed_b().add([intro("A", "B", T + 9, replaces=NEW_FP)]).records.work_out()
    assert restored.to_session().standing(ID["B"], FP["B"]) is Standing.REMOVED
    notice = restored.notice(FP["B"])
    assert (notice.kind, notice.by) == (cluster.REMOVED, "Desktop")


# ---------- what is taken before the other proved itself, and unknown fields (review, finding 2)


def a_listener_of(records, who="A"):
    s = Session(Role.LISTENER, Me(ID[who], NAMES[who], KEY[who]), session.Cluster(), Clock(),
                nonce=b"\x09" * 32, records=records)  # fmt: skip
    s.start()
    return s


def test_a_bye_before_any_proof_adds_no_unknown_fields_to_records_held():
    """Review finding 2 (a): a keyless party sending, as its first frame, a bye with the founding
    (from any copy of cluster.json) and a megabyte of unknown field joins nothing."""
    records = held(intro("A", "B"))
    s = a_listener_of(records)
    padded = {**FOUNDING.to_json(), "junk": "A" * 1_000_000}
    step = s.receive(
        wire.encode({"type": "bye", "reason": "x", "records": [padded, {"kind": "name"}]})
    )
    assert not s.proved and s.closed
    assert s.records.held[CLUSTER].extra == {} and s.records.fingerprints == records.fingerprints
    assert not any(isinstance(e, Learned) and e.kept for e in step.events)


def test_a_bye_before_any_proof_gives_removals_only():
    """Review finding 2 (b): an introduction or a name in an unproved bye is not kept; a removal,
    with the introductions that make its remover known, is."""
    records = held(intro("A", "B"), intro("A", "C"))
    s = a_listener_of(records)
    carried = [intro("C", "E", T + 1), named("C", "Renamed", T + 2), intro("A", "D"),
               removal("D", "B", [], T + 3)]  # fmt: skip
    s.receive(wire.encode(wire.Bye("x", tuple(r.to_json() for r in carried)).to_wire()))
    assert intro("C", "E", T + 1).fingerprint not in s.records
    assert named("C", "Renamed", T + 2).fingerprint not in s.records
    assert {intro("A", "D").fingerprint, removal("D", "B", [], T + 3).fingerprint} <= set(
        s.records.fingerprints
    )


def test_a_ready_connections_records_keep_their_unknown_fields_and_a_proofs_dont():
    records = held(intro("A", "B"))
    later = {**named("B", "Lap", T + 4).to_json(), "later": 1}
    ready = records.add([later]).records
    assert ready.held[named("B", "Lap", T + 4).fingerprint].extra == {"later": 1}
    stripped = records.add([later], extra=False).records
    assert stripped.held[named("B", "Lap", T + 4).fingerprint].extra == {}
    assert (
        records.add_removals([{**removal("A", "B").to_json(), "x": 1}])
        .records.held[removal("A", "B").fingerprint]
        .extra
        == {}
    )


@pytest.mark.parametrize(
    ("extra", "kept"),
    [
        ({f"f{i:02d}": i for i in range(20)}, {f"f{i:02d}": i for i in range(16)}),  # 16 at most
        ({"a": "x" * 5000, "b": 1}, {}),  # past 4,096 bytes: the rest from there dropped
        ({"a": 1, "b": "x" * 4100, "c": 2}, {"a": 1}),
        ({"n": float("nan"), "i": float("inf"), "s": "\ud800", "ok": [1]}, {"ok": [1]}),
    ],
)
def test_a_records_unknown_fields_are_capped_and_only_those_json_can_write_kept(extra, kept):
    """Review finding 2 and 10: at most 16 unknown fields and 4,096 bytes of them per record,
    wherever it was read (a message, cluster.json), and none JSON can't write again (NaN, a lone
    surrogate: they broke sending the record on)."""
    read = cluster.parse({**intro("A", "B").to_json(), **extra})
    assert read.extra == kept
    wire.encode(wire.Records(records=(read.to_json(),)).to_wire())
    joined = held(read).add([cluster.parse({**intro("A", "B").to_json(), "zz": "y" * 4000})])
    assert (
        sum(len(json.dumps(v)) for v in joined.records.held[read.fingerprint].extra.values()) < 4096
    )


# ---------- the caps, and what passes at a time (review, finding 3)


def test_a_removed_key_plants_nothing_past_what_the_rules_need():
    """Review finding 3: a removed key's refused proofs carried 2,000 removals each, all kept: past
    15,600 records an honest connection raised. Now its removals of one key are one, of keys no
    record brings none, and its names none."""
    records = held(intro("A", "B"), intro("A", "C"), intro("A", "E"), removal("A", "B", [], T + 1))
    spam = [removal("B", "B", [], T + 10 + i) for i in range(50)]
    spam += [cluster.remove(KEY["B"], CLUSTER, f"{i:064x}", ID["D"], [], T + 100 + i)
             for i in range(50)]  # fmt: skip
    spam += [removal("B", "C", [], T + 300 + i) for i in range(50)] + [named("B", "x", T + 9)]
    added = records.add_removals(r.to_json() for r in spam)
    by_b = [r for r in added.records if r.signer == FP["B"]]
    assert sorted((r.kind, r.removed) for r in by_b) == [("removal", FP["B"]), ("removal", FP["C"])]
    assert min(r.time for r in by_b) == T + 10  # the oldest of each
    reasons = {r.reason for r in added.refused}
    assert reasons == {cluster.REMOVED_AGAIN, cluster.REMOVED_UNKNOWN, cluster.REMOVED_NAME}
    pipe = Pipe(caller="E", listener="A", caller_records=records,
                listener_records=added.records).run()  # fmt: skip
    assert any(isinstance(e, Ready) for e in pipe.events["caller"])  # an honest connection
    assert pipe.caller.records.fingerprints == added.records.fingerprints


def test_a_signers_records_are_capped_keeping_its_oldest_and_its_newest_name(monkeypatch):
    monkeypatch.setattr(cluster, "MAX_PER_SIGNER", 3)
    names_ = [named("A", f"n{i}", T + i) for i in range(5)]
    intros = [intro("A", w, T + i) for i, w in enumerate("BCDE")]
    added = START.add([*names_, *intros])
    by_a = [r for r in added.records if r.signer == FP["A"] and r.kind != "founding"]
    assert [r.kind for r in by_a] == ["introduction"] * 3
    assert {r.reason for r in added.refused} == {cluster.PAST_SIGNER}
    only_names = START.add(names_).records
    assert [r.name for r in only_names if r.kind == "name"] == ["n4", "n3", "n2"][::-1]


def test_records_by_keys_that_arent_members_are_capped_and_members_keep_theirs(monkeypatch):
    monkeypatch.setattr(cluster, "MAX_OUT", 2)
    base = [intro("A", "B"), intro("A", "C"), removal("A", "B", [], T + 1)]
    void = [intro("B", w, T + 5 + i) for i, w in enumerate("DEF")]  # void: B removed unlisting
    added = START.add([*base, *void, named("C", "c", T + 9)])
    kept = {r.fingerprint for r in added.records}
    assert sum(i.fingerprint in kept for i in void) == 2
    assert named("C", "c", T + 9).fingerprint in kept
    assert [r.reason for r in added.refused] == [cluster.PAST_OUT]


def test_the_cluster_keeps_at_most_its_cap_members_records_first(monkeypatch):
    monkeypatch.setattr(cluster, "MAX_RECORDS", 4)
    added = START.add([intro("A", "B"), intro("A", "C"), named("B", "b", T + 3),
                       named("C", "c", T + 4)])  # fmt: skip
    assert len(added.records) == 4 and [r.reason for r in added.refused] == [cluster.PAST_CLUSTER]


def test_a_record_whose_signers_introduction_a_cap_dropped_goes_with_it(monkeypatch):
    monkeypatch.setattr(cluster, "MAX_PER_SIGNER", 1)
    added = START.add([intro("A", "B", T), intro("A", "C", T + 1), named("C", "c", T + 2)])
    assert intro("A", "C", T + 1).fingerprint not in added.records
    assert named("C", "c", T + 2).fingerprint not in added.records
    assert sorted(r.reason for r in added.refused) == [cluster.PAST_SIGNER, UNKNOWN_SIGNER]


def test_merging_settles_the_caps_too(monkeypatch):
    monkeypatch.setattr(cluster, "MAX_PER_SIGNER", 2)
    a = START.add([intro("A", "B", T)]).records
    b = START.add([intro("A", "C", T + 1), intro("A", "D", T + 2)]).records
    assert a.merge(b).fingerprints == b.merge(a).fingerprints
    assert len([r for r in a.merge(b) if r.kind == "introduction"]) == 2


def test_fingerprints_are_said_in_chunks_and_answered_once_all_have_come(monkeypatch):
    monkeypatch.setattr(session, "HAVE_CHUNK", 2)
    mine = held(intro("A", "B"), intro("A", "C"), named("B", "b"), named("C", "c"))
    pipe = Pipe(caller_records=held(intro("A", "B")), listener_records=mine).run()
    haves = [m for m in pipe.sent["listener"] if m["type"] == "records" and "have" in m]
    assert [len(m["have"]) for m in haves[:3]] == [2, 2, 1]
    assert [m.get("more", False) for m in haves[:3]] == [True, True, False]
    assert pipe.caller.records.fingerprints == mine.fingerprints


def test_lacking_records_go_a_message_at_a_time_each_taken_bringing_the_next(monkeypatch):
    """Review finding 3: a copy lacking more than 4 MiB was sent it all at once, past A8.6's cap on
    what waits to be sent; now one message, and the other's `records` once it took it brings the
    next."""
    monkeypatch.setattr(session, "_ROOM", 1500)  # one record a message
    mine = held(intro("A", "B"), intro("A", "C"), named("B", "b"), named("C", "c"))
    pipe = Pipe(caller_records=START, listener_records=mine, caller="B")
    pipe.caller = Session(Role.CALLER, Me(ID["B"], "Laptop", KEY["B"]), session.Cluster(),
                          Clock(), why=session.SYNC, other_key=KEY["A"].public,
                          records=held(intro("A", "B")))  # fmt: skip
    pipe.out("listener", pipe.listener.start())
    pipe.out("caller", pipe.caller.start())
    while pipe.queue:
        to, data = pipe.queue.pop(0)
        frames = wire.read_all(data)
        assert sum(1 for m in frames if isinstance(m, dict) and m.get("records")) <= 1
        pipe.out(to, pipe.side(to).receive(data))
    assert pipe.caller.records.fingerprints == mine.fingerprints


# ---------- no exchange without end (review, finding 4)


def unsendable():
    """A removal listing so many introductions that no message carries it on."""
    listed = [f"{i:064x}" for i in range(16_000)]
    return cluster.remove(KEY["A"], CLUSTER, FP["B"], ID["B"], listed, T + 7)


def test_a_record_no_message_could_carry_on_is_refused_on_receipt():
    r = unsendable()
    assert len(json.dumps(r.to_json())) > wire.ROOM
    added = held(intro("A", "B")).add([r.to_json()])
    assert [x.reason for x in added.refused] == [cluster.TOO_BIG] and not added.kept


def test_two_copies_each_holding_a_record_it_cant_send_stop_saying_records():
    """Review finding 4: each `records` listing one the receiver lacked was answered with another
    `records`, for ever. Now a side says what it holds again only once it has changed."""
    base = held(intro("A", "B"), intro("A", "C"))
    big = unsendable()
    listed = [f"{i:064x}" for i in range(16_001)]
    other = cluster.remove(KEY["C"], CLUSTER, FP["B"], ID["B"], listed, T + 8)
    a = Records(FOUNDING, {**base.held, big.fingerprint: big})  # held before the cap, by hand
    c = Records(FOUNDING, {**base.held, other.fingerprint: other})
    pipe = Pipe(caller="C", listener="A", caller_records=c, listener_records=a)
    pipe.out("listener", pipe.listener.start())
    pipe.out("caller", pipe.caller.start())
    for _ in range(50):
        if not pipe.queue:
            break
        to, data = pipe.queue.pop(0)
        pipe.out(to, pipe.side(to).receive(data))
    assert not pipe.queue
    records_said = [
        m for m in pipe.sent["caller"] + pipe.sent["listener"] if m["type"] == "records"
    ]
    assert len(records_said) <= 4


# ---------- what a removed key's frames cost (review, finding 5): work counted, never timed


def counting(monkeypatch, owner, name):
    calls = []
    real = getattr(owner, name)

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, counted)
    return calls


def a_chain(n, first="B"):
    """`n` introductions, each signed by the key the one before brings, from `first` on."""
    chain, signer = [], KEY[first]
    for i in range(n):
        k = keys.key_from_seed(hashlib.sha256(b"chain%d" % i).digest())
        chain.append(cluster.introduce(signer, CLUSTER, f"{i:08x}-0000-4000-8000-{i:012x}",
                                       k.public, "x", T + 100 + i))  # fmt: skip
        signer = k
    return chain, signer


def test_a_chain_sent_last_first_is_checked_once_a_record(monkeypatch):
    """Each pass over what waited rescanned it all: n squared checks for a chain sent backwards."""
    chain, _ = a_chain(150)
    records = held(intro("A", "B"))
    calls = counting(monkeypatch, cluster, "check")
    added = records.add([r.to_json() for r in reversed(chain)])
    assert len(added.kept) == 150 and len(calls) == 150


def test_removals_by_one_remover_walk_its_chain_once(monkeypatch):
    chain, last = a_chain(40)
    records = held(intro("A", "B"), *chain)
    removals = [cluster.remove(last, CLUSTER, i.newcomer, i.computer, [], T + 900)
                for i in chain[:30]]  # 30 distinct keys: none a second removal of one  # fmt: skip
    calls = counting(monkeypatch, Records, "_chain")
    records.add_removals(r.to_json() for r in removals)
    assert len(calls) == 1


def test_removals_a_removed_key_wrote_under_a_members_id_are_none_of_its_own(monkeypatch):
    """own_removals picked self-removals by the id their remover wrote: a removed key writing an
    honest member's id made that member carry and prove them on every call."""
    records = held(intro("A", "B"), intro("A", "C"), removal("A", "B", [], T + 1))
    forged = [
        cluster.remove(KEY["B"], CLUSTER, FP["B"], ID["C"], [], T + 10 + i) for i in range(20)
    ]
    records = Records(FOUNDING, {**records.held, **{r.fingerprint: r for r in forged}})
    calls = counting(monkeypatch, Records, "removal_proof")
    assert records.own_removals(ID["C"]) == () and not calls
    left = held(intro("A", "B"), intro("A", "C"), LEAVE_B)
    assert LEAVE_B in left.own_removals(ID["B"])


# ---------- the review's lows (findings 7 to 10)


def test_a_removal_is_delivered_once_the_removed_computer_paired_again_holds_it():
    """Finding 7: once the removed computer is paired again under a new key, the old key never
    calls again; a key of the removed computer's id holding the removal delivers it."""
    records = held(intro("A", "B"), R_AB, intro("A", "B", T + 20, key=NEW))
    assert records.work_out().member(ID["B"]).fingerprint == NEW_FP  # its line was removed
    assert cluster.delivered(records, ID["A"], NEW_FP, [R_AB.fingerprint]) == {R_AB.fingerprint}
    assert not cluster.deliveries(records, ID["A"], {R_AB.fingerprint})


def test_a_removed_computer_calling_with_a_key_made_again_is_handed_its_ids_removals():
    """Finding 8: refused "not in the cluster" with nothing, it read itself paired for ever."""
    listener = held(intro("A", "B"), intro("A", "C"), R_AB)
    mine = held(intro("A", "B"), intro("A", "C"))  # what B held, before its key was lost
    pipe = Pipe(caller="B", listener="A", caller_records=mine, caller_key=NEW,
                listener_records=listener).run()  # fmt: skip
    (closed,) = pipe.closed("listener")
    assert closed.reason == session.NOT_IN_CLUSTER and R_AB.fingerprint in closed.handed
    after = pipe.caller.records.work_out()
    assert not after.paired(ID["B"])
    notice = after.notice(NEW_FP, ID["B"].upper())
    assert (notice.kind, notice.by) == (cluster.REMOVED, "Desktop")
    assert after.notice(NEW_FP) is None and after.notice(NEW_FP, ID["C"]) is None
    assert listener.removals_of_id(ID["C"]) == () and listener.removals_of_id(ID["E"]) == ()


@pytest.mark.parametrize(
    ("taker", "counts"),
    [
        (intro("B", "C", T + 9, key=KEY["H"]), False),  # another member's id, no `replaces`
        (intro("B", "C", T + 9, replaces=FP["C"], key=KEY["H"]), True),  # replacing its key
        (intro("B", "C", T + 9), True),  # its own key again
        (intro("B", "A", T + 9, key=KEY["H"]), False),  # the founder's id
    ],
)
def test_an_introduction_takes_a_members_id_only_by_replacing_its_key(taker, counts):
    """Finding 9: any member could sign an introduction of another key under a member's id, and
    that member was out with no removal and no notice. One member per id (R20.9): an
    introduction under an id another key holds counts only replacing that key; else it is held
    and counts for nothing, so what copies hold never hangs on the order records came in."""
    for order in itertools.permutations([intro("A", "B"), intro("A", "C"), taker]):
        c = START.add(order).records.work_out()
        assert (taker.newcomer in {m.fingerprint for m in c.members}) is counts
        if not counts:
            assert c.member(ID["C"]).fingerprint == FP["C"]
            assert c.member(ID["A"]).fingerprint == FP["A"]
            assert taker.newcomer in c.known and taker.newcomer not in c.vouched


def test_an_id_whose_keys_are_all_removed_is_free_for_a_new_key():
    records = held(intro("A", "B"), R_AB, intro("A", "B", T + 9, key=NEW))
    assert records.work_out().member(ID["B"]).fingerprint == NEW_FP


def test_a_self_removal_is_delivered_only_to_a_key_a_record_brings():
    """Finding 10: any key, one no record brings, counted as holding it."""
    left = held(intro("A", "B"), LEAVE_B)
    assert cluster.delivered(left, ID["B"], FP["E"], [LEAVE_B.fingerprint]) == frozenset()
    assert cluster.delivered(left, ID["B"].upper(), FP["A"], [LEAVE_B.fingerprint]) == {
        LEAVE_B.fingerprint
    }


def test_a_proofs_records_that_would_take_the_listener_out_are_refused():
    """Finding 10: a proof's records taking the listener out were kept, and it welcomed on."""
    records = held(intro("A", "B"), intro("A", "C"))
    listener = Session(Role.LISTENER, Me(ID["A"], "Desktop", KEY["A"]), session.Cluster(),
                       Clock(), nonce=b"\x09" * 32, records=records)  # fmt: skip
    caller = Session(Role.CALLER, Me(ID["B"], "Laptop", KEY["B"]), session.Cluster(), Clock(),
                     why=session.SYNC, other_key=KEY["A"].public, records=records)  # fmt: skip
    hello = caller.start().send
    step = listener.start()
    step = listener.receive(b"".join(wire.encode(m) for m in hello))
    proof = caller.receive(step.bytes()).send
    assert proof[0]["type"] == "proof"  # its records aren't signed: a hostile caller's own
    proof[0]["records"] = [removal("B", "A", [intro("A", "C")], T + 9).to_json()]
    step = listener.receive(wire.encode(proof[0]))
    assert not any(isinstance(e, Learned) for e in step.events)
    assert listener.records is records and listener.ready


def test_a_time_is_ascii_digits_only():
    """Finding 10: `\\d` read Arabic-Indic digits as the same record, a form the schema refuses."""
    doc = FOUNDING.to_json()
    with pytest.raises(RecordError, match="time"):
        cluster.parse(doc | {"time": doc["time"].replace("2", "٢")})


def test_the_files_notice_and_delivered_marks_name_removals_only():
    """Finding 10: the founding's fingerprint was taken as a notice, or a mark of delivery."""
    kept = cluster.from_file(a_file(held(intro("A", "B")), notice={"removal": CLUSTER},
                                    delivered=[CLUSTER]))  # fmt: skip
    assert kept.notice is None and kept.delivered == frozenset()
    assert len(kept.problems) == 2


def test_the_founding_kept_is_the_one_held_its_unknown_fields_joined():
    added = START.add([{**FOUNDING.to_json(), "x": 1}])
    assert added.records.founding.extra == added.records.held[CLUSTER].extra == {"x": 1}
    merged = START.merge(added.records)
    assert merged.founding.extra == {"x": 1}


def test_this_computers_id_is_written_in_lower_case_and_looked_up_in_either():
    """Finding 10: an id in capitals founded a cluster it was never a member of: records keep ids
    in lower case and sessions compare them as written (A8.6), so this computer's id is lower
    case, and the cluster's lookups take either."""
    with pytest.raises(ValueError, match="lower case"):
        Me(ID["A"].upper(), "Desktop", KEY["A"])
    upper = cluster.found(KEY["A"], LIBRARY, ID["A"].upper(), "Desktop", T)
    c = Records.start(upper).add([intro("A", "B")]).records.work_out()
    assert c.paired(ID["A"].upper()) and c.member(ID["A"].upper()).computer == ID["A"]


def test_a_removed_keys_introduction_stands_whatever_the_clocks_said():
    """B left, lost its key and was paired again by C, whose clock ran behind: the new key's
    introduction is the earlier, but B's old introduction stands, and its self-removal with it
    (the simulation found it dropped, and the removal never handed over)."""
    leave = removal("B", "B", [], T + 60)
    records = held(intro("A", "C"), intro("A", "B", T + 50), leave, intro("C", "B", T, key=NEW))
    assert leave.fingerprint in records
    assert records.work_out().member(ID["B"]).fingerprint == NEW_FP


def test_a_removal_by_a_key_that_took_its_ids_line_carries_what_freed_the_line():
    """The founder left, lost its key and was paired again by C: its new key removes B. B, holding
    nothing of that, is handed the removal with the founder's leaving (what frees the founder's id
    for the new key), and is told; the simulation found it refused, and B never told."""
    leave_a = removal("A", "A", [intro("A", "B"), intro("A", "C")], T + 2)
    again = intro("C", "A", T + 3, key=NEW)
    gone_b = cluster.remove(NEW, CLUSTER, FP["B"], ID["B"], [], T + 4)
    full = held(intro("A", "B"), intro("A", "C"), leave_a, again, gone_b)
    proof = full.removal_proof(FP["B"])
    assert leave_a in proof and again in proof
    told = held(intro("A", "B"), intro("A", "C")).add_removals(r.to_json() for r in proof)
    notice = told.records.work_out().notice(FP["B"])
    assert (notice.kind, notice.by) == (cluster.REMOVED, "Desktop")


TANGLED = [
    intro("A", "B", T + 1),
    intro("A", "C", T + 2),
    intro("B", "D", T + 3),
    intro("D", "C", T + 4, key=KEY["H"]),  # takes C's id without replacing its key
    removal("H", "C", [], T + 5),  # then removes C: the id's line is free, the taking counts
    removal("A", "B", [intro("B", "D", T + 3)], T + 6),
    named("H", "h", T + 7),
    removal("B", "B", [], T + 8),
    named("D", "d", T + 9),
]


@given(st.permutations(TANGLED), st.lists(st.integers(1, 4), min_size=1, max_size=9))
def test_records_offered_in_any_batches_until_nothing_moves_are_held_and_read_alike(order, sizes):
    """Review finding 10 (t06): records came in batches the reviewer's way, each offered again
    until nothing moved; dropping an introduction that took an id until the removal freeing it came
    left copies stuck on different sets. Now any batching ends on the one set, read the one way."""
    alike = START.add(TANGLED).records
    held_ = START
    while True:
        before, at, i = held_.fingerprints, 0, 0
        while at < len(order):
            step = sizes[i % len(sizes)]
            held_ = held_.add(r.to_json() for r in order[at : at + step]).records
            at, i = at + step, i + 1
        if held_.fingerprints == before:
            break
    assert held_.fingerprints == alike.fingerprints
    assert members_of(held_) == members_of(alike)
    assert cluster.to_file(Kept(held_)) == cluster.to_file(Kept(alike))


def test_cluster_json_keeps_the_clusters_left_aside_with_their_keys():
    """Re-review of S2, finding 3: the clusters this copy left, each with its key there, a list in
    `aside`; a delivered mark may name one of their removals; an entry that isn't a cluster's
    records and a key is dropped and said; past MAX_ASIDE, the oldest go."""
    old = held(intro("A", "B"), R_AB)
    new = cluster.Records.start(cluster.found(KEY["C"], LIBRARY, ID["C"], "Studio", T + 50))
    aside = (cluster.Aside(old, FP["A"]),)
    kept = Kept(new, aside=aside, delivered=frozenset({R_AB.fingerprint}))
    doc = json.loads(json.dumps(cluster.to_file(kept)))
    assert doc["aside"] == [{"key": FP["A"], "records": old.to_json()}]
    assert doc["delivered"] == [R_AB.fingerprint]
    jsonschema.validate(doc, schema())
    back = cluster.from_file(doc)
    assert [(a.key, a.records.fingerprints) for a in back.aside] == [(FP["A"], old.fingerprints)]
    assert back.delivered == {R_AB.fingerprint} and back.records.cluster == new.cluster
    assert not back.problems
    for broken in (["x"], [{"key": FP["A"], "records": [{"kind": "name"}]}],
                   [{"key": "no", "records": old.to_json()}]):  # fmt: skip
        bad = cluster.from_file({**doc, "aside": broken, "delivered": []})
        assert bad.aside == ()
        assert bad.problems == ("an aside that isn't a cluster's records and a key: dropped",)
    bad = cluster.from_file({**doc, "aside": "x", "delivered": []})
    assert bad.problems == ("aside isn't a list: dropped",)
    many = [{"key": FP["A"], "records": old.to_json()}] * (cluster.MAX_ASIDE + 2)
    read = cluster.from_file({**doc, "aside": many})
    assert len(read.aside) == cluster.MAX_ASIDE
    assert read.problems == (f"more than {cluster.MAX_ASIDE} clusters aside: the oldest dropped",)
    assert "aside" not in cluster.to_file(Kept(new))
