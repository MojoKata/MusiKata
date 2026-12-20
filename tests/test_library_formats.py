"""The formats of the files other computers and versions read (A2.10): each example in A2.10 is
valid under its schema in src/musikata_core/schemas/, every schema has an example, and a field a
schema doesn't name is allowed, since every MusiKata keeps the fields it doesn't know.

Why: these files outlive the code that wrote them. Two computers sharing a root can run different
versions, and a release's state snapshot is read by every later one, so the formats are written
down once, as schemas, and the architecture's examples are held to them."""

import json
import os
import re

import jsonschema
import pytest
from fakes import root_json

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCHEMAS = os.path.join(ROOT, "src", "musikata_core", "schemas")


@pytest.fixture(autouse=True)
def rooted(tmp_path):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    root_json(tmp_path)


def _examples():
    """{schema file: the example JSON} from A2.10 and A2.11 (sync's files beside a batch, split
    from it): each ```json block after a line naming its schema."""
    folder = os.path.join(ROOT, "docs", "architecture", "A2-library-and-scanning")
    with open(os.path.join(folder, "A2.10-formats.md")) as f:
        text = f.read()
    with open(os.path.join(folder, "A2.11-sync-batch-files.md")) as f:
        text += "\n" + f.read()
    part = text[text.index("A2.10. **The formats.**") :]
    found = {}
    names = list(re.finditer(r"\(`([\w-]+\.v\d+\.schema\.json)`\)", part))
    for i, m in enumerate(names):
        end = names[i + 1].start() if i + 1 < len(names) else len(part)
        block = re.search(r"```json\n(.*?)\n```", part[m.end() : end], re.S)
        if block:
            found[m.group(1)] = json.loads(block.group(1))
    return found


def _schema(name):
    with open(os.path.join(SCHEMAS, name)) as f:
        return json.load(f)


EXAMPLES = _examples()
NAMES = sorted(n for n in os.listdir(SCHEMAS) if n.endswith(".schema.json"))


def test_every_schema_has_an_example_in_a2_10_and_every_example_a_schema():
    assert sorted(EXAMPLES) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_each_schema_is_a_valid_json_schema_of_format_1(name):
    schema = _schema(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["properties"]["format"] == {"const": 1}
    assert "format" in schema["required"]


@pytest.mark.parametrize("name", NAMES)
def test_a2_10s_example_is_valid_under_its_schema(name):
    jsonschema.validate(EXAMPLES[name], _schema(name), format_checker=None)


def _added(doc, schema):
    """doc with a field no schema names added to each object the schema gives properties to."""
    if isinstance(doc, list):
        return [_added(v, schema.get("items", {})) for v in doc]
    if not isinstance(doc, dict):
        return doc
    options = schema.get("oneOf") or [schema]
    shape = next((o for o in options if "properties" in o and _fits(doc, o)), options[0])
    if "properties" not in shape:
        return doc
    out = {k: _added(v, shape["properties"].get(k, {})) for k, v in doc.items()}
    out["added_by_a_later_version"] = {"any": ["shape"]}
    return out


def _fits(doc, shape):
    kind = shape["properties"].get("kind", {}).get("const")
    return kind is None or doc.get("kind") == kind


@pytest.mark.parametrize("name", NAMES)
def test_a_field_no_schema_names_is_allowed_at_every_level(name):
    """An older MusiKata meets fields a newer one added, and keeps them (A2.10)."""
    schema = _schema(name)
    jsonschema.validate(_added(EXAMPLES[name], schema), schema)


def test_a_newer_format_is_not_this_versions():
    doc = dict(EXAMPLES["root.v1.schema.json"], format=2)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, _schema("root.v1.schema.json"))


def test_a_history_entry_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A3.5: what every save's batch records (history.Recording) is A2.10's format, and A2.10's
    example reads back as the entry it shows."""
    from datetime import UTC, datetime

    from musikata_core import history
    from musikata_core.tags import AudioInfo, Picture, Tags, Written

    class Clock:
        def now(self):
            return datetime(2026, 11, 25, 20, 45, 12, tzinfo=UTC)

    schema = _schema("history-entry.v1.schema.json")
    rec = history.Recording(str(tmp_path), lambda: "b2c4", Clock())
    before = Tags(year=None, genres=("Electronica",), has_cover=True)
    after = Tags(year=2019, genres=("Electronic",), has_cover=True)
    info = AudioInfo("flac", 1.0, 900, 44100, 2)
    old, new = Picture(3, "image/jpeg", b"\xff\xd8old"), Picture(3, "image/jpeg", b"\xff\xd8new")
    path = str(tmp_path / "Lumen Drift" / "04 Signal Fires.flac")
    rec.saved(Written(path, after, info, "3f" * 32, 1, 1, before, ("year", "genres", "cover"),
                      old, new))  # fmt: skip
    name = rec.keep("edit-tags", "Year and Genre on 1 song")
    with open(os.path.join(history.folder_of(str(tmp_path)), name), encoding="utf-8") as f:
        written = json.load(f)
    jsonschema.validate(written, schema)
    assert written["files"][0]["fields"] == {"year": None, "genre": ["Electronica"]}
    example = EXAMPLES["history-entry.v1.schema.json"]
    entry = history.parse(history.name_for(Clock().now(), "b2c4"), json.dumps(example))
    assert isinstance(entry, history.Entry) and not entry.problems
    assert history.document(entry) == example


def test_ignored_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A2.8, R2.8: what Ignore writes (rootfiles.save_ignored, from attention.dismissal_of) is
    A2.10's format, and A2.10's example reads back as the dismissals it shows."""
    from musikata_core import attention, rootfiles

    path = str(tmp_path / "ignored.json")
    made = [
        attention.dismissal_of(entry, "2026-11-26T21:00:00Z")
        for entry in (
            attention.Entry("unreadable", "_Incoming/broken.mp3", modified=1795600000.5),
            attention.Entry("album-in-one-file", "Mara Okafor/Live.mp3", hash="0c" * 32,
                            modified=1795600000.0),
            attention.Entry("cover-small", "Lumen Drift/Glass Harbor", modified=1795600001.0),
            attention.Entry("names-artist", "Lumen Drift"),
        )
    ]  # fmt: skip
    rootfiles.save_ignored(path, made)
    with open(path, encoding="utf-8") as f:
        written = json.load(f)
    jsonschema.validate(written, _schema("ignored.v1.schema.json"))
    assert {e["kind"] for e in written["entries"]} == {
        "unreadable", "album-in-one-file", "cover-small", "names-artist"
    }  # fmt: skip
    example = EXAMPLES["ignored.v1.schema.json"]
    read = rootfiles.parse_ignored(json.dumps(example))
    assert not read.problems and rootfiles.ignored_document(read.entries, read) == example


def test_cluster_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read():
    """A8.9: what `cluster.to_file` writes is A2.10's format, and A2.10's example reads back as the
    cluster it shows, every record checking and its members worked out again from them."""
    from musikata_core.sync import cluster

    schema = _schema("sync-cluster.v1.schema.json")
    example = EXAMPLES["sync-cluster.v1.schema.json"]
    kept = cluster.from_file(example)
    assert kept.records is not None and not kept.problems
    assert len(kept.records) == len(example["records"])
    assert cluster.to_file(kept) == example
    jsonschema.validate(cluster.to_file(kept), schema)
    assert [m.name for m in kept.records.work_out().members] == ["Desktop", "Studio laptop"]


def test_sync_folders_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.9: what `store.save_folders` writes is A2.10's format, and A2.10's example reads back as
    the folders it names."""
    from musikata_core.sync import store

    example = EXAMPLES["sync-folders.v1.schema.json"]
    (tmp_path / store.FOLDERS_FILE).write_text(json.dumps(example), encoding="utf-8")
    assert store.load_folders(str(tmp_path)) == example["folders"]
    assert store.save_folders(str(tmp_path), example["folders"])
    written = json.loads((tmp_path / store.FOLDERS_FILE).read_text(encoding="utf-8"))
    assert written == example
    jsonschema.validate(written, _schema("sync-folders.v1.schema.json"))


def test_a_sync_log_entry_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read():
    """A8.10: an entry `log.make` writes, of each kind, is A2.10's format, and A2.10's example
    (A8.10's) reads as an entry, its canonical bytes the same whichever layout it was shown in."""
    from musikata_core.sync import cluster, keys
    from musikata_core.sync import log as logs

    schema = _schema("sync-entry.v1.schema.json")
    example = EXAMPLES["sync-entry.v1.schema.json"]
    entry = logs.read(logs.canonical(example))
    assert entry.n == 1205 and json.loads(entry.data) == example
    key = keys.key_from_seed(bytes(32))
    record = cluster.found(key, example["log"], example["computer"], "Desktop", 0).to_json()
    for kind in sorted(logs.KINDS):
        fields = {"name": "Desktop"} if kind in logs.PLACING else {}
        if kind in logs.CLUSTER_KINDS:
            fields["record"] = record | {"kind": kind}
        made = logs.make(
            example["log"],
            3,
            "ab" * 32,
            example["computer"],
            0,
            {},
            kind,
            "",
            [{"path": "a.flac", "hash": "cd" * 32}],
            **fields,
        )
        jsonschema.validate(json.loads(made.data), schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**example, "kind": "move"}, schema)  # placing a file, no name


def test_a_logs_marks_as_musikata_writes_them_are_held_to_their_schema_and_a2_10s_are_read(
    tmp_path,
):
    """A8.10: what `store.LogFiles.save_marks` writes is A2.10's format, and A2.10's example reads
    as the marks it shows."""
    from musikata_core.sync import log as logs
    from musikata_core.sync import store

    example = EXAMPLES["sync-log-marks.v1.schema.json"]
    marks, problems = logs.Marks.from_json(example)
    assert not problems and marks.base == 1180 and marks.ahead == {1205}
    chain = logs.Chain("0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f", marks.base, marks.base_fp)
    chain.stored, chain.ahead = [list(r) for r in marks.stored], set(marks.ahead)
    assert store.LogFiles(str(tmp_path)).save_marks(chain)
    path = tmp_path / ".musikata" / "sync" / "log" / chain.identity / "marks.json"
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written == example
    jsonschema.validate(written, _schema("sync-log-marks.v1.schema.json"))


def test_listings_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.11: A2.10's example reads back as its listing, is written back the same, is what the
    merge works out from the two saves it names, and what `store.save_listings` writes is held to
    the schema."""
    from musikata_core.sync import listings, merge, store
    from musikata_core.sync import log as logs

    schema = _schema("sync-listings.v1.schema.json")
    example = EXAMPLES["sync-listings.v1.schema.json"]
    kept = listings.from_file(example)
    assert not kept.problems and listings.to_file(kept.listings) == example
    (x,) = kept.listings
    songs = {s[0]: merge.File(s[0][-1] * 64, 1, s[1], {"year": 2018}) for s in x.songs}
    saves = [
        logs.make(row.entries[0][0], row.entries[0][1], "0" * 63 + "1", row.computers[0],
                  row.time, {}, "tags", "Year on 2 songs",
                  [{"path": p, "hash": f.hash, "fields": {"year": row.value}}
                   for p, f in songs.items()])
        for row in x.rows
    ]  # fmt: skip
    found = listings.worked_out(merge.land(merge.Library(songs), saves).conflicts)
    assert found == [x]
    root = str(tmp_path)
    assert store.save_listings(root, store.load_listings(root), found) == ""
    with open(store.listings_path(root), encoding="utf-8") as f:
        written = json.load(f)
    assert written == example
    jsonschema.validate(written, schema)
    gone = logs.make(saves[0].log, 9, "0" * 63 + "1", x.rows[0].computers[0], 0, {}, "missing", "",
                     [{"path": "a.flac", "hash": "b" * 64}])  # fmt: skip
    one_row = [*listings.missing([gone], (), {"a.flac": {("a.flac", "b" * 64)}}),
               *listings.alone([("c.flac", "d" * 64)], x.rows[0].computers[0])]  # fmt: skip
    doc = listings.to_file(one_row)
    jsonschema.validate(doc, schema)
    doc["listings"][0]["field"] = "year"  # any other kind has two or more
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, schema)


def test_record_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.12: A2.10's example reads back as a record whose file is the example, and what
    `store.save_record` writes is held to the schema."""
    from musikata_core.sync import record, store

    schema = _schema("sync-record.v1.schema.json")
    example = EXAMPLES["sync-record.v1.schema.json"]
    found = record.from_file(example)
    assert found.problems == () and found.record.to_file() == example
    root = str(tmp_path)
    assert store.save_record(root, found.record, store.MISSING) == ""
    with open(store.record_path(root), encoding="utf-8") as f:
        written = json.load(f)
    assert written == example
    jsonschema.validate(written, schema)
    rule = {"path": "Playlists/Top.m3u8", "size": 9, "sha256": "ab" * 32, "rule": {"rating": 4}}
    jsonschema.validate(written | {"songs": [rule], "compare": True, "shared": {}}, schema)


def test_batch_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.13: A2.10's example reads back as a batch whose file is the example, and what the folder
    writes is held to the schema."""
    from musikata_core.sync import apply

    schema = _schema("sync-batch.v1.schema.json")
    example = EXAMPLES["sync-batch.v1.schema.json"]
    batch = apply.batch_of(example)
    doc = apply.batch_doc(batch.steps, batch.computer, batch.started)
    assert doc == example
    folder = apply.Folder(str(tmp_path), read=lambda p: None, trash=bool, write_tags=print,
                          waiting=lambda s: None)  # fmt: skip
    assert folder.save_batch(doc)
    with open(folder.batch_path, encoding="utf-8") as f:
        jsonschema.validate(json.load(f), schema)
    values = [
        ("list", "Lists/Mix.m3u8", [["a/b.flac", None]]),
        ("rule", "Best.m3u8", {"rating": 4}),
    ]
    jsonschema.validate(apply.batch_doc(batch.steps, batch.computer, 0, values), schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc | {"values": [["setting", "a.b", 1]]}, schema)


def test_trashed_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.14: A2.10's example reads back as where the trash put each file (once those files are
    there), and what `apply.save_binned` writes is held to the schema."""
    from musikata_core.sync import apply

    schema = _schema("sync-trashed.v1.schema.json")
    example = json.loads(json.dumps(EXAMPLES["sync-trashed.v1.schema.json"]))
    root = str(tmp_path / "Music")
    root_json(root)
    for f in example["files"]:  # the trash's places, here
        f["trash"] = str(tmp_path / "Trash" / os.path.basename(f["trash"]))
        os.makedirs(os.path.dirname(f["trash"]), exist_ok=True)
        open(f["trash"], "wb").close()
    assert apply.save_binned(root, [apply.Binned(**f) for f in example["files"]])
    with open(apply.binned_path(root), encoding="utf-8") as fh:
        written = json.load(fh)
    assert written == example
    jsonschema.validate(written, schema)
    assert [b.to_json() for b in apply.load_binned(root)] == example["files"]


def test_aside_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.17: A2.10's example reads back as the changes set aside whose file is the example, and
    what `store.save_aside` writes is held to the schema."""
    from musikata_core.sync import aside, store

    schema = _schema("sync-aside.v1.schema.json")
    example = EXAMPLES["sync-aside.v1.schema.json"]
    kept = aside.from_file(example)
    assert kept.problems == () and aside.to_file(kept) == example
    root = str(tmp_path)
    assert store.save_aside(root, store.load_aside(root), kept) == ""
    with open(store.aside_path(root), encoding="utf-8") as f:
        written = json.load(f)
    assert written == example
    jsonschema.validate(written, schema)


def test_claim_json_as_musikata_writes_it_is_held_to_its_schema_and_a2_10s_is_read(tmp_path):
    """A8.18: A2.10's example reads back as a claim whose file is the example, and what taking
    the claim writes is held to the schema."""
    from musikata_core.sync import claim

    schema = _schema("sync-claim.v1.schema.json")
    example = EXAMPLES["sync-claim.v1.schema.json"]
    found = claim.claim_of(example)
    assert found is not None and found.to_file() == example
    root = str(tmp_path)
    own = claim.take(root, found.computer)
    with open(claim.claim_path(root), encoding="utf-8") as f:
        written = json.load(f)
    assert written == example | {"id": own}
    jsonschema.validate(written, schema)


def test_a_sharers_saves_as_musikata_writes_them_are_held_to_their_schema_and_a2_10s_is_read(
    tmp_path,
):
    """A8.18: A2.10's example reads back as a sharer's saves whose file is the example, and what
    a save writes is held to the schema."""
    from musikata_core.sync import claim

    schema = _schema("sync-shared.v1.schema.json")
    example = EXAMPLES["sync-shared.v1.schema.json"]
    me = example["computer"]
    saves = claim.saves_of(example, me)
    assert saves.problems == () and saves.to_file() == example
    root = str(tmp_path)
    move = {"from": "a.flac", "to": "b.flac", "hash": "ab" * 32}
    assert claim.save(root, me, "move", 1_765_532_467_300, "Moved 1 file", [move], "Laptop")
    with open(claim.shared_path(root, me), encoding="utf-8") as f:
        jsonschema.validate(json.load(f), schema)
