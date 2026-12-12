"""Messages on a sync connection (src/musikata_core/sync/wire.py; A8.6): frames read from bytes in
any chunking, every limit at its edges, every malformed frame closing with its own reason, and each
of the session's kinds of message written and read back, the log's `have` and `entry` among them.

Why: everything another computer sends comes through here (testing.md, "Shapes": `sync.wire`). A
reader that loses a message at an unlucky split, reads past a limit, or raises instead of saying
the stream is broken stops sync, or lets a stranger's bytes reach code that trusted them."""

import json
import string

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from musikata_core.sync import wire
from musikata_core.sync.wire import MAX_DATA, MAX_JSON, Broken, Data, MessageError, Reader


def frame(kind: int, body: bytes, length: int | None = None) -> bytes:
    """A frame made by hand: the length may lie."""
    n = len(body) if length is None else length
    return n.to_bytes(4, "big") + bytes([kind]) + body


def split(stream: bytes, cuts: list[int]) -> list[bytes]:
    """The stream cut at each point given, in any order."""
    points = [0, *sorted(cuts), len(stream)]
    return [stream[a:b] for a, b in zip(points, points[1:], strict=False)]


def json_frame(text: str | bytes) -> bytes:
    return frame(wire.JSON, text.encode() if isinstance(text, str) else text)


def feed_all(chunks: list[bytes]) -> list:
    reader = Reader()
    out = [item for chunk in chunks for item in reader.feed(chunk)]
    end = reader.end()
    if end is not None and not (out and out[-1] is end):
        out.append(end)
    return out


# a stream of every shape of frame that reads: JSON messages short and long, non-ASCII, a file's
# message and its data in several frames with a message between them, a file of no data
MIXED = [
    {"type": "hello", "versions": [1], "log_format": 1, "time": 0, "why": "sync"},
    {"type": "name", "name": "Studio-PC ünïcödé 音楽"},
    {"type": "file", "path": "a.flac", "data": 5},
    {"type": "ping"},
]
MIXED_STREAM = b"".join(
    [
        wire.encode(MIXED[0]),
        wire.encode(MIXED[1]),
        wire.encode(MIXED[2]),
        wire.encode_data(b"ab"),
        wire.encode(MIXED[3]),
        wire.encode_data(b"cde"),
        *wire.encode_file({"type": "file", "path": "empty"}, b""),
        wire.encode({"type": "x", "pad": "é" * 300}),
    ]
)
MIXED_ITEMS = [
    MIXED[0],
    MIXED[1],
    MIXED[2],
    Data(b"ab"),
    MIXED[3],
    Data(b"cde"),
    {"type": "file", "path": "empty", "data": 0},
    {"type": "x", "pad": "é" * 300},
]


# ---------- chunking


def test_a_stream_read_whole_gives_each_message_and_data_frame_in_order():
    """Shapes: two messages in one read."""
    assert feed_all([MIXED_STREAM]) == MIXED_ITEMS


def test_a_stream_split_at_every_byte_gives_the_same_items():
    """Shapes: one message over many reads, every split point of a mixed stream."""
    for at in range(len(MIXED_STREAM) + 1):
        assert feed_all([MIXED_STREAM[:at], MIXED_STREAM[at:]]) == MIXED_ITEMS, at


def test_a_stream_split_at_every_pair_of_points_gives_the_same_items():
    head = MIXED_STREAM[:120]  # every three-way split of the first frames, whole
    items = feed_all([head])
    for i in range(len(head) + 1):
        for j in range(i, len(head) + 1):
            assert feed_all([head[:i], head[i:j], head[j:]]) == items, (i, j)


def test_a_stream_fed_a_byte_at_a_time_gives_the_same_items():
    assert feed_all([bytes([b]) for b in MIXED_STREAM]) == MIXED_ITEMS


@given(st.lists(st.integers(0, len(MIXED_STREAM)), max_size=30))
def test_a_stream_split_anywhere_gives_the_same_items(cuts):
    assert feed_all(split(MIXED_STREAM, cuts)) == MIXED_ITEMS


messages_st = st.fixed_dictionaries(
    {"type": st.text(min_size=1).filter(str.strip)},
    optional={
        "n": st.integers(-(2**53), 2**53),
        "s": st.text(),
        "b": st.booleans(),
        "x": st.none(),
        "f": st.floats(allow_nan=False, allow_infinity=False),
        "l": st.lists(st.integers(0, 9), max_size=5),
        "o": st.dictionaries(st.text(max_size=5), st.text(max_size=5), max_size=3),
    },
)
files_st = st.tuples(messages_st, st.binary(max_size=3 * MAX_DATA // 2))


@given(st.lists(st.one_of(messages_st, files_st), max_size=8), st.data())
@example([({"type": "f"}, b"\x00" * (MAX_DATA + 1))], None)
def test_any_messages_and_files_written_then_split_anyhow_are_read_back(items, data):
    """Shapes: any message written and read back (a property), with files' data among them."""
    stream, want = b"", []
    for item in items:
        if isinstance(item, tuple):
            message, content = item
            frames = wire.encode_file(message, content)
            want.append({**message, "data": len(content)})
            want += [Data(content[i : i + MAX_DATA]) for i in range(0, len(content), MAX_DATA)]
            stream += b"".join(frames)
        else:
            want.append(item)
            stream += wire.encode(item)
    cuts = [] if data is None else data.draw(st.lists(st.integers(0, len(stream)), max_size=10))
    assert feed_all(split(stream, cuts)) == want


@given(st.binary(max_size=400))
@example(b"\x00\x00\x00\x02\x01{}")
@example(b"\x00\x00\x00\x01\x02x")
@example(frame(1, b'{"type":"a","data":3}') + frame(2, b"xyz") + frame(2, b"q"))
def test_any_bytes_give_items_or_broken_last_and_never_raise(stream):
    """Shapes: any bytes at all (a property): whole messages, data, and at most one Broken, last."""
    items = feed_all([stream])
    assert all(isinstance(i, dict | Data) for i in items[:-1])
    if items:
        assert isinstance(items[-1], dict | Data | Broken)
        if isinstance(items[-1], dict):
            assert isinstance(items[-1]["type"], str) and items[-1]["type"].strip()


def test_a_broken_reader_stays_broken_and_gives_nothing_more():
    reader = Reader()
    first = reader.feed(frame(9, b"x") + wire.encode({"type": "ping"}))
    assert first == [Broken("unknown kind 9")]
    assert reader.feed(wire.encode({"type": "ping"})) == first
    assert reader.end() is first[0]


def test_messages_read_before_the_break_are_given_before_it():
    items = feed_all([wire.encode({"type": "ping"}) + json_frame("[]")])
    assert items == [{"type": "ping"}, Broken("not an object")]


def test_read_all_gives_the_items_of_a_whole_stream_and_its_cut():
    assert wire.read_all(MIXED_STREAM) == MIXED_ITEMS
    assert wire.read_all(MIXED_STREAM[:-1]) == [*MIXED_ITEMS[:-1], Broken("cut short")]
    assert wire.read_all(json_frame("[]")) == [Broken("not an object")]


# ---------- limits


def padded(size: int) -> dict:
    """A message whose JSON body is exactly `size` bytes."""
    message = {"type": "x", "pad": ""}
    message["pad"] = "a" * (size - len(wire.encode(message)) + wire.HEADER_BYTES)
    return message


@pytest.mark.parametrize("size", [len(b'{"type":"x","pad":""}'), 1000, MAX_JSON - 1, MAX_JSON])
def test_a_json_frame_up_to_1_mib_is_read(size):
    """Shapes: a frame's body at the most JSON may be (and the least a message takes)."""
    message = padded(size)
    encoded = wire.encode(message)
    assert len(encoded) == wire.HEADER_BYTES + size
    assert feed_all([encoded]) == [message]


def test_a_json_frame_past_1_mib_is_too_long_from_its_header_alone():
    """Shapes: past 1 MB for JSON; refused before its body comes."""
    assert Reader().feed(frame(wire.JSON, b"", MAX_JSON + 1)) == [Broken("too long")]
    assert Reader().feed(frame(wire.JSON, b"", 2**32 - 1)) == [Broken("too long")]
    with pytest.raises(ValueError, match="past 1048576"):
        wire.encode(padded(MAX_JSON + 1))


@pytest.mark.parametrize("size", [1, 2, MAX_DATA - 1, MAX_DATA])
def test_a_data_frame_of_1_byte_to_256_kib_is_read(size):
    content = bytes(range(256)) * (size // 256) + bytes(size % 256)
    stream = wire.encode({"type": "f", "data": size}) + wire.encode_data(content)
    assert feed_all([stream]) == [{"type": "f", "data": size}, Data(content)]


def test_a_data_frame_past_256_kib_is_too_long_and_none_is_written():
    """Shapes: past 256 KB for a file's data."""
    head = wire.encode({"type": "f", "data": MAX_DATA + 1})
    assert feed_all([head + frame(wire.DATA, b"", MAX_DATA + 1)])[-1] == Broken("too long")
    for size in (0, MAX_DATA + 1):
        with pytest.raises(ValueError, match="a data frame holds 1 to 262144 bytes"):
            wire.encode_data(bytes(size))


@pytest.mark.parametrize("kind", [wire.JSON, wire.DATA])
def test_a_frame_of_length_0_is_empty(kind):
    """Shapes: a length of 0."""
    head = wire.encode({"type": "f", "data": 1}) if kind == wire.DATA else b""
    assert feed_all([head + frame(kind, b"")])[-1] == Broken("empty")


@pytest.mark.parametrize("kind", [0, 3, 0x7B, 0xFF])
def test_a_kind_byte_it_doesnt_know_breaks_the_stream(kind):
    """Shapes: a kind byte it doesn't know."""
    assert feed_all([frame(kind, b"{}")]) == [Broken(f"unknown kind {kind}")]


def test_a_frame_cut_short_at_every_byte_is_cut_short_at_the_end():
    """Shapes: a frame cut short at every byte, header and body, JSON and data."""
    stream = wire.encode({"type": "f", "data": 3}) + wire.encode_data(b"abc")
    first = len(wire.encode({"type": "f", "data": 3}))
    for at in range(1, len(stream)):
        if at == first:
            continue
        reader = Reader()
        items = reader.feed(stream[:at])
        assert reader.end() == Broken("cut short"), at
        assert items == ([] if at < first else [{"type": "f", "data": 3}])
    reader = Reader()
    reader.feed(stream[:first])
    assert reader.end() is None  # whole frames, the data still owed: the transfer's to resume
    assert reader.owed == 3


# ---------- a file's data


def test_file_data_without_its_message_breaks_the_stream():
    assert feed_all([wire.encode_data(b"x")]) == [Broken("file data without its message")]
    after_all = wire.encode({"type": "f", "data": 1}) + wire.encode_data(b"x")
    assert feed_all([after_all + wire.encode_data(b"y")])[-1] == Broken(
        "file data without its message"
    )


def test_more_file_data_than_its_message_named_breaks_the_stream():
    stream = wire.encode({"type": "f", "data": 2}) + wire.encode_data(b"xyz")
    assert feed_all([stream])[-1] == Broken("more file data than its message named")


def test_a_file_named_before_the_last_ones_data_is_in_breaks_the_stream():
    stream = wire.encode({"type": "f", "data": 2}) + wire.encode({"type": "g", "data": 1})
    assert feed_all([stream])[-1] == Broken("a file named before the last one's data was in")
    # a message naming no data is fine between a file's frames, and so is one naming 0 after it
    ok = wire.encode({"type": "f", "data": 2}) + wire.encode({"type": "p"})
    ok += wire.encode_data(b"ab") + wire.encode({"type": "g", "data": 0})
    assert feed_all([ok])[-1] == {"type": "g", "data": 0}


@pytest.mark.parametrize("size", [-1, 1.0, True, "3", None, [], 2**53 + 1])
def test_data_that_isnt_a_size_breaks_the_stream_and_isnt_written(size):
    """Shapes: `data` negative, a fraction, a bool, as text, `null`, a list, past exact integers."""
    body = json.dumps({"type": "f", "data": size}).encode()
    assert feed_all([json_frame(body)]) == [Broken("data not a size")]
    with pytest.raises(ValueError, match="data is a size from 0 to 9007199254740992"):
        wire.encode({"type": "f", "data": size})


def test_data_of_0_and_of_2_to_the_53_are_sizes():
    assert wire.MAX_FILE == 9007199254740992 == 2**53
    for size in (0, 2**53):
        reader = Reader()
        assert reader.feed(wire.encode({"type": "f", "data": size})) == [
            {"type": "f", "data": size}
        ]
        assert reader.owed == size


def test_a_file_of_no_data_named_while_another_is_owed_breaks_the_stream_too():
    stream = wire.encode({"type": "f", "data": 2}) + wire.encode({"type": "g", "data": 0})
    assert feed_all([stream])[-1] == Broken("a file named before the last one's data was in")


def test_a_file_is_written_as_its_message_and_frames_of_256_kib():
    content = bytes(MAX_DATA * 2 + 1)
    frames = wire.encode_file({"type": "f", "path": "p"}, content)
    assert [len(f) - wire.HEADER_BYTES for f in frames[1:]] == [MAX_DATA, MAX_DATA, 1]
    assert json.loads(frames[0][wire.HEADER_BYTES :]) == {
        "type": "f",
        "path": "p",
        "data": 2**18 * 2 + 1,
    }


# ---------- what isn't a message


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"\xff", "not UTF-8"),
        (b'{"type":"a","s":"\xc3"}', "not UTF-8"),
        (b'{"type":"a","s":"\xed\xa0\x80"}', "not UTF-8"),  # a surrogate encoded
        (b'{"type":"a","s":"\\ud800"}', "not UTF-8"),  # a lone surrogate escaped
        (b'{"type":"a","\\udc00":1}', "not UTF-8"),
        (b'\xef\xbb\xbf{"type":"a"}', "not JSON"),  # a BOM
        (b"{", "not JSON"),
        (b'{"type":"a"', "not JSON"),
        (b'{"type":"a"}x', "not JSON"),
        (b'{"type":"a","n":NaN}', "not JSON"),
        (b'{"type":"a","n":Infinity}', "not JSON"),
        (b'{"type":"a","n":1e400}', "not JSON"),
        (b'{"type":"a","n":' + b"1" * 5000 + b"}", "not JSON"),
        (b"{'type':'a'}", "not JSON"),
        (b" ", "not JSON"),
        (b'{"type":"a","x":' + b"[" * 100_000 + b"]" * 100_000 + b"}", "nested too deep"),
        (b'{"type":"a","x":' + b"[" * 100_000, "nested too deep"),  # deep and cut short
        (b'{"type":"a","type":"b"}', "a field twice"),
        (b'{"type":"a","o":{"k":1,"k":2}}', "a field twice"),
        (b"[]", "not an object"),
        (b'"hello"', "not an object"),
        (b"null", "not an object"),
        (b"1", "not an object"),
        (b"{}", "no type"),
        (b'{"Type":"hello"}', "no type"),
        (b'{"type":null}', "type not text"),
        (b'{"type":1}', "type not text"),
        (b'{"type":["hello"]}', "type not text"),
        (b'{"type":""}', "blank type"),
        (b'{"type":" \\t\\n"}', "blank type"),
    ],
)
def test_a_body_that_isnt_a_message_breaks_the_stream_saying_why(body, reason):
    """Shapes: JSON not UTF-8, with a BOM, not an object, nested deep; `type` missing or blank."""
    assert feed_all([json_frame(body)]) == [Broken(reason)]


def nested(levels: int, kind: str = "[") -> bytes:
    """A message whose objects and lists go `levels` deep, its own object counted."""
    inner = levels - 1
    if kind == "[":
        return b'{"type":"a","x":' + b"[" * inner + b"]" * inner + b"}"
    if kind == "{":
        return b'{"type":"a","x":' + b'{"k":' * inner + b"1" + b"}" * inner + b"}"
    mixed = b"".join(b'{"k":' if i % 2 else b"[" for i in range(inner))
    closing = b"".join(b"}" if i % 2 else b"]" for i in reversed(range(inner)))
    return b'{"type":"a","x":' + mixed + b"1" + closing + b"}"


@pytest.mark.parametrize("kind", ["[", "{", "mixed"])
def test_a_message_nested_32_deep_is_read_and_33_isnt(kind):
    """A fixed depth, 32 (the message's own object counted; none of ours goes past 4), checked by
    the reader before it parses."""
    assert wire.MAX_DEPTH == 32
    assert wire.depth(nested(32, kind).decode()) == 32
    assert isinstance(wire.load(nested(32, kind)), dict)
    assert wire.load(nested(33, kind)) == Broken("nested too deep")


def test_lists_and_objects_side_by_side_are_as_deep_as_one():
    wide = {"type": "a", "x": [[], {}, [[]], {"k": []}] * 100}
    assert wire.depth(json.dumps(wide)) == 4
    assert wire.read_all(wire.encode(wide)) == [wide]


def test_brackets_inside_strings_dont_count_as_nesting():
    text = json.dumps({"type": "a", "s": "[{" * 100 + '\\"[[', "t": "\\", "u": "]]}"})
    assert '\\\\\\"[[' in text  # a backslash, then a quote, both escaped
    assert wire.depth(text) == 1
    assert wire.load(text.encode())["s"].endswith('\\"[[')


def test_the_depth_is_the_same_on_a_thread_with_a_small_stack():
    """The limit is the reader's own, not Python's recursion's, so a thread with a small stack (the
    sync thread's loop could be one) reads and refuses alike."""
    import threading

    results = []

    def read():
        results.append([wire.load(nested(n, k)) for n in (32, 33, 5000) for k in ("[", "{")])

    old = threading.stack_size(64 * 1024)
    try:
        thread = threading.Thread(target=read)
        thread.start()
        thread.join()
    finally:
        threading.stack_size(old)
    (got,) = results
    assert [isinstance(r, dict) for r in got] == [True, True, False, False, False, False]


def test_what_cant_be_sent_isnt_written():
    for message in ({}, {"type": ""}, {"type": 1}, {"type": " "}):
        with pytest.raises(ValueError, match="a message needs a type"):
            wire.encode(message)
    with pytest.raises(ValueError):
        wire.encode({"type": "a", "n": float("nan")})
    with pytest.raises(ValueError):
        wire.encode({"type": "a", "s": "\ud800"})
    deep: dict = {"k": 1}
    for _ in range(31):
        deep = {"k": deep}
    with pytest.raises(ValueError, match="nested past 32"):
        wire.encode({"type": "a", "x": deep})
    assert wire.encode({"type": "a", "x": deep["k"]})


def test_text_is_written_as_utf_8_not_escaped():
    assert wire.encode({"type": "é", "s": "音"}) == b"\x00\x00\x00\x17\x01" + (
        '{"type":"é","s":"音"}'.encode()
    )


def test_a_broken_reader_keeps_nothing_of_what_follows():
    reader = Reader()
    reader.feed(wire.encode({"type": "p"})[:3])
    assert reader.pending == 3
    reader.feed(b"\x00\x00\x09" + b"x" * 100)
    assert reader.pending == 0
    reader.feed(b"y" * 1000)
    assert reader.pending == 0


@pytest.mark.parametrize(
    ("header", "reason"),
    [
        (frame(9, b"", 0), "unknown kind 9"),
        (frame(9, b"", 2**32 - 1), "unknown kind 9"),
        (frame(wire.JSON, b"", 0), "empty"),
        (frame(wire.DATA, b"", 2**32 - 1), "too long"),
    ],
)
def test_a_header_is_read_kind_first_then_length(header, reason):
    assert Reader().feed(header) == [Broken(reason)]


# ---------- the session's kinds


NONCE = bytes(range(32))
LOG = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
LOG2 = "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c"
FP = "ab" * 32
KEY = bytes(range(100, 132))
SIGNATURE = bytes(range(64))
EVERY_KIND = [
    wire.Hello((1,), 1, 0, why="sync"),
    wire.Hello((1, 2, 65535), 3, wire.MAX_TIME, nonce=NONCE),
    wire.Hello((2,), 1, 1765400000000, why="name", nonce=NONCE),
    wire.Name("Studio-PC"),
    wire.Name("é" * wire.MAX_NAME),
    wire.Proof("b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "0b6fd2a4", KEY, SIGNATURE),
    wire.Proof("c", "", KEY, SIGNATURE),
    wire.Welcome("b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d", "0b6fd2a4"),
    wire.Bye("new key"),
    wire.Ping(),
    wire.Clock(),
    wire.ClockReply(1765400000000),
    wire.Unknown("have"),
    wire.Unknown(""),
    wire.Records(have=("ab" * 32, "cd" * 32)),
    wire.Records(have=()),
    wire.Records(records=({"kind": "name", "x": [1]},)),
    wire.Records(have=("ab" * 32,), records=({"kind": "founding"}, {})),
    wire.Records(),
    wire.Records(have=("ab" * 32,), more=True),
    wire.Proof("c", "l", KEY, SIGNATURE, ({"kind": "introduction"},)),
    wire.Bye("not accepted", ({"kind": "removal"}, {"kind": "founding"})),
    wire.Have((wire.Held(LOG, 1205, FP), wire.Held(LOG2, 7, FP, 3)), got=12),
    wire.Have((wire.Held(LOG, 1205, FP, applied=1204), wire.Held(LOG2, 7, FP, 3, 0))),
    wire.Have(waiting=(wire.Waiting(LOG, 9, FP, 1024),), more=True),
    wire.Have(),
    wire.Entry({"format": 1, "log": LOG, "n": 1, "changes": [{"a": [1, 2.5, None]}]}),
    wire.Entry(None, LOG, 9, FP, wire.MAX_ENTRY, 300),
    wire.Entry(None, LOG, 1, FP, 1, 1),
]


@pytest.mark.parametrize("kind", EVERY_KIND, ids=lambda k: f"{k.type}")
def test_each_kind_is_written_and_read_back(kind):
    (message,) = feed_all([wire.encode(kind.to_wire())])
    assert wire.parse(message) == kind


def test_every_kind_has_a_round_trip_here():
    assert {k.type for k in EVERY_KIND} == set(wire.KINDS)


@pytest.mark.parametrize("kind", EVERY_KIND, ids=lambda k: f"{k.type}")
def test_fields_it_doesnt_know_are_ignored(kind):
    """Shapes: fields added, of any type, before and after the kind's own."""
    message = {"zz": [1, {"a": None}], **kind.to_wire(), "extra": "x", "nn": 1.5}
    assert wire.parse(message) == kind


@pytest.mark.parametrize("type_", ["HELLO", "Hello", "hello ", "offer", "x" * 10_000, "é"])
def test_a_type_no_kind_has_is_unrecognized_with_its_message(type_):
    """Shapes: `type` unknown, or a known one in another case or with a space."""
    message = {"type": type_, "versions": [1]}
    assert wire.parse(message) == wire.Unrecognized(type_, message)


REQUIRED = {
    "hello": ["versions", "log_format", "time"],
    "name": ["name"],
    "proof": ["computer", "library", "key", "signature"],
    "welcome": ["computer", "library"],
    "bye": ["reason"],
    "clock-reply": ["time"],
    "unknown": ["of"],
}


@pytest.mark.parametrize(
    ("kind", "field"), [(k, f) for k, fields in REQUIRED.items() for f in fields]
)
def test_a_field_missing_or_null_is_a_message_error(kind, field):
    """Shapes: fields missing or `null`."""
    (whole,) = [k.to_wire() for k in EVERY_KIND if k.type == kind][:1]
    del whole[field]
    with pytest.raises(MessageError, match=f"{kind}: no {field}"):
        wire.parse(whole)
    with pytest.raises(MessageError, match=f"{kind}: {field}"):
        wire.parse({**whole, field: None})


HEX32, HEX64 = "ab" * 32, "cd" * 64
WRONG = [
    ("hello", "versions", [[], "1", [1, "2"], [0], [True], [1.0], [65536], [1] * 65, {"1": 1}, 1]),
    ("hello", "log_format", ["1", 0, -1, 1.0, True, 65536]),
    ("hello", "time", ["0", -1, 0.5, True, wire.MAX_TIME + 1, "2026-12-11T15:00:00Z"]),
    ("hello", "why", ["", " ", 1, True, ["sync"], "w" * (wire.MAX_REASON + 1)]),
    ("hello", "nonce", ["", HEX32[:-2], HEX32 + "00", "zz" * 32, " " + HEX32[1:], 1, True]),
    ("name", "name", ["", "  ", 5, True, ["a"], "n" * (wire.MAX_NAME + 1)]),
    ("proof", "computer", ["", " ", 1, "c" * (wire.MAX_ID + 1)]),
    ("proof", "library", [1, True, "l" * (wire.MAX_ID + 1)]),
    ("proof", "key", [HEX32[:-1], HEX32 + "a", "g" * 64, "0x" + HEX32[2:], 1, bytes(32).hex()[:2]]),
    ("proof", "signature", [HEX64[:-2], HEX32, HEX64 + "00", "-" * 128]),
    ("welcome", "computer", ["", 7]),
    ("welcome", "library", ["", 7]),
    ("bye", "reason", ["", 0, False]),
    ("clock-reply", "time", ["1", -5, 1.5, False]),
    ("unknown", "of", [1, None]),
    ("records", "have", [None, "ab" * 32, [HEX32[:-2]], ["g" * 64], [1], {"a": 1}, [None]]),
    ("records", "records", [None, {}, [1], ["x"], [[]], [None], "records"]),
    ("records", "more", [None, "true", 1, 0, []]),
    ("proof", "records", [None, {}, [1], [[{}]]]),
    ("bye", "records", [None, "x", [True]]),
]


@pytest.mark.parametrize(
    ("kind", "field", "value"), [(k, f, v) for k, f, values in WRONG for v in values]
)
def test_a_field_of_another_type_or_out_of_range_is_a_message_error(kind, field, value):
    """Shapes: a number as text, a bool, a fraction, out of range, blank, too long, not hex."""
    whole = next(k.to_wire() for k in EVERY_KIND if k.type == kind)
    whole[field] = value
    with pytest.raises(MessageError, match=f"{kind}: "):
        wire.parse(whole)


def test_records_with_neither_have_nor_records_is_a_message_error():
    """A8.9: a `records` says what it holds, sends some, or both; with neither it says nothing."""
    with pytest.raises(MessageError, match="records: neither"):
        wire.parse({"type": "records"})
    assert wire.Records().to_wire() == {"type": "records", "records": []}


def test_a_proof_and_a_bye_carry_records_only_when_they_have_some():
    assert "records" not in wire.Proof("c", "", KEY, SIGNATURE).to_wire()
    assert "records" not in wire.Bye("done").to_wire()


def test_hex_is_read_in_either_case_and_written_in_lower_case():
    proof = wire.Proof.parse(
        {
            "type": "proof",
            "computer": "c",
            "library": "",
            "key": HEX32.upper(),
            "signature": HEX64.upper(),
        }
    )
    assert proof.key == bytes.fromhex(HEX32)
    assert proof.to_wire()["key"] == HEX32
    assert set(string.hexdigits) >= set(proof.to_wire()["signature"])


def test_a_name_bye_or_unknown_too_long_to_read_back_is_cut_to_what_reads():
    assert wire.parse(wire.Bye("r" * 500).to_wire()) == wire.Bye("r" * 200)
    assert wire.parse(wire.Unknown("t" * 500).to_wire()) == wire.Unknown("t" * 200)
    assert wire.parse(wire.Name("n" * 500).to_wire()) == wire.Name("n" * 255)


UNSAFE = ["\x00", "\n", "\t", "\x1b", "\x7f", "\x85", "\u061c", "\u200e", "\u200f"]
UNSAFE += ["\u202a", "\u202e", "\u2066", "\u2069"]
TEXT_FIELDS = [
    ("hello", "why"),
    ("name", "name"),
    ("proof", "computer"),
    ("proof", "library"),
    ("welcome", "computer"),
    ("welcome", "library"),
    ("bye", "reason"),
    ("unknown", "of"),
]


@pytest.mark.parametrize(("kind", "field"), TEXT_FIELDS)
@pytest.mark.parametrize("char", UNSAFE, ids=lambda c: f"U+{ord(c):04X}")
def test_text_holding_a_control_or_bidi_character_is_refused(kind, field, char):
    """Shapes: a name, id, reason or type holding a control character or a mark that reorders
    what is shown (a name that would read as another's)."""
    whole = next(k.to_wire() for k in EVERY_KIND if k.type == kind and field in k.to_wire())
    whole[field] = "Studio" + char + "PC"
    with pytest.raises(MessageError, match=f"{kind}: {field} holds a control or bidi character"):
        wire.parse(whole)


@pytest.mark.parametrize("char", UNSAFE, ids=lambda c: f"U+{ord(c):04X}")
def test_what_is_written_from_what_was_told_is_cleaned_so_it_reads_back(char):
    for kind in (wire.Name, wire.Bye, wire.Unknown):
        written = kind("a" + char + "b").to_wire()
        assert wire.parse(written) == kind("ab")
    assert wire.clean("x" * 300 + char, 200) == "x" * 200
    assert wire.clean("é — 音楽 ‘ok’", 200) == "é — 音楽 ‘ok’"  # what isn't a control stays


@pytest.mark.parametrize(
    ("kind", "field", "most"),
    [
        ("hello", "why", 200),
        ("name", "name", 255),
        ("proof", "computer", 100),
        ("proof", "library", 100),
        ("welcome", "computer", 100),
        ("welcome", "library", 100),
        ("bye", "reason", 200),
        ("unknown", "of", 200),
    ],
)
def test_each_text_fields_limit_is_read_and_one_past_it_isnt(kind, field, most):
    whole = next(k.to_wire() for k in EVERY_KIND if k.type == kind and field in k.to_wire())
    whole[field] = "é" * most
    assert getattr(wire.parse(whole), field) == "é" * most
    whole[field] = "é" * (most + 1)
    with pytest.raises(MessageError, match=f"{kind}: {field} not text of 1 to {most} characters"):
        wire.parse(whole)


def test_each_numbers_limits_are_read_and_one_past_them_isnt():
    hello = wire.Hello((1,), 1, 0, why="sync").to_wire()
    edges = [
        ("versions", list(range(1, 65)), [*range(1, 65), 1]),
        ("versions", [65535], [65536]),
        ("log_format", 65535, 65536),
        ("log_format", 1, 0),
        ("time", 253402300799999, 253402300800000),
        ("time", 0, -1),
    ]
    for field, good, bad in edges:
        assert wire.parse({**hello, field: good})
        with pytest.raises(MessageError):
            wire.parse({**hello, field: bad})
    assert wire.parse({"type": "clock-reply", "time": 253402300799999}).time == 253402300799999
    with pytest.raises(MessageError, match="clock-reply: time not a number from 0 to"):
        wire.parse({"type": "clock-reply", "time": 253402300800000})


@pytest.mark.parametrize("field", ["why", "nonce"])
def test_a_hellos_why_or_nonce_as_null_is_refused_not_taken_as_missing(field):
    """Shapes: `null` where a field may be left out: present, so it must be what it says."""
    with pytest.raises(MessageError, match=f"hello: {field} not"):
        wire.parse({**wire.Hello((1,), 1, 0).to_wire(), field: None})


# ---------- the log's kinds (A8.10)


def a_have(**fields):
    held = {"log": LOG, "n": 3, "fingerprint": FP}
    return {"type": "have", "logs": [held], **fields}


@pytest.mark.parametrize(
    ("message", "why"),
    [
        (a_have(logs="x"), "logs not a list"),
        (a_have(logs=[1]), "logs not a list of objects"),
        (a_have(logs=[{"log": LOG, "n": 1, "fingerprint": FP}] * 2), "twice"),
        (a_have(logs=[{"log": LOG.upper(), "n": 1, "fingerprint": FP}]), "log not a UUID"),
        (a_have(logs=[{"log": LOG, "n": -1, "fingerprint": FP}]), "n not a number"),
        (a_have(logs=[{"log": LOG, "n": "3", "fingerprint": FP}]), "n not a number"),
        (a_have(logs=[{"log": LOG, "n": wire.MAX_N + 1, "fingerprint": FP}]), "n not a number"),
        (a_have(logs=[{"log": LOG, "n": 3, "fingerprint": FP[:-2]}]), "fingerprint not 32 bytes"),
        (a_have(logs=[{"log": LOG, "n": 3, "fingerprint": FP, "first": 5}]), "first"),
        (a_have(logs=[{"log": LOG, "n": 3, "fingerprint": FP, "first": 0}]), "first"),
        (a_have(waiting=[{"log": LOG, "n": 0, "fingerprint": FP, "at": 0}]), "waiting"),
        (
            a_have(waiting=[{"log": LOG, "n": 1, "fingerprint": FP, "at": wire.MAX_ENTRY + 1}]),
            "waiting",
        ),
        (a_have(waiting=[{"log": LOG, "n": 1, "fingerprint": "x", "at": 0}]), "fingerprint"),
        (a_have(got=-1), "got"),
        (a_have(got="1"), "got"),
        (a_have(logs=[{"log": LOG, "n": 1, "fingerprint": FP, "applied": -1}]), "applied"),
        (a_have(logs=[{"log": LOG, "n": 1, "fingerprint": FP, "applied": "1"}]), "applied"),
        (
            a_have(logs=[{"log": LOG, "n": 1, "fingerprint": FP, "applied": wire.MAX_N + 1}]),
            "applied",
        ),
        (a_have(more=1), "more"),
        (
            a_have(logs=[{"log": LOG, "n": 1, "fingerprint": FP}] * (wire.MAX_HAVE_LOGS + 1)),
            "at most 4096",
        ),
        (a_have(waiting=[{"log": LOG, "n": 1, "fingerprint": FP, "at": 0}] * 65), "at most 64"),
        ({"type": "entry", "entry": []}, "entry not an object"),
        ({"type": "entry", "entry": {}, "data": 0}, "with data"),
        ({"type": "entry", "log": LOG, "n": 0, "fingerprint": FP, "size": 5, "data": 5}, "n not"),
        ({"type": "entry", "log": LOG, "n": 1, "fingerprint": FP, "size": 0, "data": 0}, "size"),
        (
            {
                "type": "entry",
                "log": LOG,
                "n": 1,
                "fingerprint": FP,
                "size": wire.MAX_ENTRY + 1,
                "data": 5,
            },
            "size",
        ),
        (
            {"type": "entry", "log": LOG, "n": 1, "fingerprint": FP, "size": 5, "at": 6, "data": 0},
            "at",
        ),
        (
            {"type": "entry", "log": LOG, "n": 1, "fingerprint": FP, "size": 5, "at": 1, "data": 5},
            "data not",
        ),
        ({"type": "entry", "log": LOG, "n": 1, "fingerprint": FP, "size": 5}, "data not"),
        ({"type": "entry", "log": "x", "n": 1, "fingerprint": FP, "size": 5, "data": 5}, "log not"),
        (
            {"type": "entry", "log": LOG, "n": 1, "fingerprint": 5, "size": 5, "data": 5},
            "fingerprint",
        ),
    ],
)
def test_a_have_or_an_entry_out_of_shape_or_past_its_limits_is_a_message_error(message, why):
    """Shapes (A8.10's messages): a log listed twice, an id in upper case, numbers out of range or
    as text (`applied` too), fingerprints cut short, `first` past one more than `n`, a list past
    its limit, an entry carried whole with data after it, a named one whose data isn't its size
    from `at`."""
    with pytest.raises(MessageError, match=why):
        wire.parse(message)


def test_a_have_and_an_entry_at_their_limits_read_and_fingerprints_in_upper_case_are_lowered():
    held = [
        {"log": f"{i:08x}-0000-4000-8000-{i:012x}", "n": i, "fingerprint": FP.upper()}
        for i in range(wire.MAX_HAVE_LOGS)
    ]
    have = wire.parse({"type": "have", "logs": held, "got": wire.MAX_FILE, "more": True})
    assert len(have.logs) == wire.MAX_HAVE_LOGS and have.logs[0] == wire.Held(held[0]["log"], 0, FP)
    assert have.got == wire.MAX_FILE and have.more
    waiting = [{"log": LOG, "n": 1, "fingerprint": FP, "at": wire.MAX_ENTRY}] * wire.MAX_WAITING
    assert len(wire.parse({"type": "have", "waiting": waiting}).waiting) == wire.MAX_WAITING
    first = wire.parse(a_have(logs=[{"log": LOG, "n": 3, "fingerprint": FP, "first": 4}]))
    assert first.logs[0].first == 4 and first.logs[0].applied is None  # an older copy's
    past = {"log": LOG, "n": 3, "fingerprint": FP, "applied": wire.MAX_N}  # its files lost
    assert wire.parse(a_have(logs=[past])).logs[0].applied == wire.MAX_N
    named = {
        "type": "entry",
        "log": LOG,
        "n": wire.MAX_N,
        "fingerprint": FP.upper(),
        "size": wire.MAX_ENTRY,
        "data": wire.MAX_ENTRY,
    }
    assert wire.parse(named) == wire.Entry(None, LOG, wire.MAX_N, FP, wire.MAX_ENTRY, 0)


@pytest.mark.parametrize(("logs", "waiting"), [(1, 0), (2, 0), (0, 1), (wire.MAX_HAVE_LOGS, 64)])
def test_a_have_counts_more_than_its_bytes_when_it_lists_anything(logs, waiting):
    """Review finding 9: a `have` that lists logs or waiting files counts in the window, by what it
    lists (the same on both sides), never less than its bytes at their longest; one that says only
    `got` counts nothing."""
    m = wire.MAX_N
    held = wire.Held(LOG, m, FP, m, m)
    wait = wire.Waiting(LOG, m, FP, wire.MAX_ENTRY)
    have = wire.Have((held,) * logs, (wait,) * waiting, wire.MAX_FILE, True)
    assert len(wire.encode(have.to_wire())) <= have.counted
    assert have.counted == wire.HAVE_BYTES + wire.HELD_BYTES * (logs + waiting)
    assert wire.Have(got=wire.MAX_FILE, more=True).counted == 0


def test_an_entry_named_is_its_message_then_its_data_frames():
    content = b"e" * (wire.MAX_DATA + 10)
    named = wire.Entry(None, LOG, 4, FP, len(content), 0)
    frames = wire.encode_file({k: v for k, v in named.to_wire().items() if k != "data"}, content)
    items = feed_all(frames)
    assert wire.parse(items[0]) == named
    assert b"".join(i.chunk for i in items[1:]) == content
