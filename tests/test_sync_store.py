"""Sync's files (src/musikata_core/sync/store.py; A8.4, R20.2, A2.8, A2.10): this computer's key
file in every state a disk, a person or another program can leave it; the certificate's file that
TLS loads, gone once loaded; sync's JSON files read in their shapes and written whole; and the log's
files (A8.10): each entry kept as its bytes came, the marks beside them, an entry past a message's
waiting file, and what a disk or a sync tool leaves among them.

Why: the key is this computer's identity to every copy it is paired with. A key made again while a
good one is there unpairs it everywhere; a key file another user can read lets them be this
computer; a broken one never replaced stops sync for good (testing.md, "Shapes": `sync-key.pem` and
`sync.store`)."""

import json
import os
import ssl
import stat
import time

import pytest
from fakes import root_json

from musikata_core.sync import cluster, keys, store
from musikata_core.sync import log as logs
from musikata_core.sync.store import (
    BROKEN,
    KEY_FILE,
    MISSING,
    NEWER,
    OK,
    UNREADABLE,
    KeyStoreError,
    load_identity,
    load_key,
    parse_json,
    read_json,
    write_json,
)
from musikata_core.sync.wire import MAX_DEPTH

POSIX = pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
SEED = bytes(range(32))


@pytest.fixture
def bare():
    """A test of a folder that is no music folder (the key's): `rooted` makes nothing in it."""


@pytest.fixture(autouse=True)
def rooted(tmp_path, request):
    """The music folder of each test is there: sync writes nothing where it isn't."""
    if "bare" not in request.fixturenames:
        root_json(tmp_path)


def made():
    return keys.key_from_seed(SEED)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


# ---------- the key file


def test_a_missing_key_is_made_written_private_and_read_back_the_same(tmp_path):
    """R20.2: made on the first start, kept in the shared settings folder, readable by its user
    only; the next start reads the same key."""
    folder = tmp_path / "settings"
    found = load_key(str(folder), new_key=made)
    assert found == store.KeyFound(made(), made=True)
    path = folder / KEY_FILE
    assert keys.key_from_pem(path.read_bytes()) == made()
    if os.name == "posix":
        assert mode(path) == 0o600
    assert load_key(str(folder), new_key=keys.new_key) == store.KeyFound(made())
    assert sorted(p.name for p in folder.iterdir()) == [KEY_FILE]  # no temporary file left


def test_a_key_lost_while_the_settings_stay_is_made_again(tmp_path):
    """R20.2: a key lost is made again, a new one (the computer keeps its id, its settings')."""
    first = load_key(str(tmp_path)).key
    (tmp_path / KEY_FILE).unlink()
    again = load_key(str(tmp_path))
    assert again.made and again.key != first


@pytest.mark.parametrize(
    "content",
    [b"", b"-----BEGIN PRIVATE KEY-----\nMC4CAQAwBQYDK2Vw", b"not PEM at all", b"\x00\xff" * 40],
    ids=["empty", "cut short", "not PEM", "bytes"],
)
def test_a_key_file_that_isnt_a_key_is_set_aside_and_a_new_one_made(tmp_path, content):
    """What it holds isn't a key: the key is lost, so a new one is made; the old file is kept beside
    it, never written over."""
    (tmp_path / KEY_FILE).write_bytes(content)
    found = load_key(str(tmp_path), new_key=made)
    assert found == store.KeyFound(made(), made=True, mended="set aside as sync-key.pem.broken")
    assert (tmp_path / (KEY_FILE + ".broken")).read_bytes() == content
    assert keys.key_from_pem((tmp_path / KEY_FILE).read_bytes()) == made()


def test_another_kind_of_key_is_set_aside_too(tmp_path):
    """An RSA key's PEM (another program's) is no key of ours: set aside, a new one made."""
    rsa = (
        b"-----BEGIN PRIVATE KEY-----\n"
        + b"MIIBVQIBADANBgkqhkiG9w0BAQEFAASCAT8wggE7AgEAAkEA"
        + b"\n"
    )
    (tmp_path / KEY_FILE).write_bytes(rsa + b"-----END PRIVATE KEY-----\n")
    assert load_key(str(tmp_path), new_key=made).made


def test_a_key_with_crlf_a_bom_and_spaces_is_read_as_it_is(tmp_path):
    """keys' shapes: an editor's line ends and BOM leave the key as it is, and the file too."""
    data = b"\xef\xbb\xbf  " + keys.private_pem(made()).replace(b"\n", b"\r\n") + b"  "
    (tmp_path / KEY_FILE).write_bytes(data)
    os.chmod(tmp_path / KEY_FILE, 0o600)
    assert load_key(str(tmp_path), new_key=keys.new_key) == store.KeyFound(made())
    assert (tmp_path / KEY_FILE).read_bytes() == data


@POSIX
@pytest.mark.parametrize("perm", [0o644, 0o640, 0o604, 0o660, 0o606, 0o777])
def test_a_key_others_can_read_or_write_is_made_private_again_and_used(tmp_path, perm):
    path = tmp_path / KEY_FILE
    path.write_bytes(keys.private_pem(made()))
    os.chmod(path, perm)
    found = load_key(str(tmp_path), new_key=keys.new_key)
    assert found == store.KeyFound(made(), mended="made private again")
    assert mode(path) == 0o600


@POSIX
def test_a_key_its_user_alone_can_read_is_left_as_it_is(tmp_path):
    path = tmp_path / KEY_FILE
    path.write_bytes(keys.private_pem(made()))
    os.chmod(path, 0o400)
    assert load_key(str(tmp_path), new_key=keys.new_key) == store.KeyFound(made())
    assert mode(path) == 0o400


def test_on_windows_the_files_rights_are_the_profiles_and_not_looked_at(tmp_path):
    path = tmp_path / KEY_FILE
    path.write_bytes(keys.private_pem(made()))
    os.chmod(path, 0o644)
    assert load_key(str(tmp_path), posix=False) == store.KeyFound(made())


def test_a_folder_in_the_keys_place_stops_sync_and_is_left_alone(tmp_path):
    (tmp_path / KEY_FILE).mkdir()
    (tmp_path / KEY_FILE / "a file of theirs").write_text("x")
    with pytest.raises(KeyStoreError, match="a folder is where the key belongs"):
        load_key(str(tmp_path))
    assert (tmp_path / KEY_FILE / "a file of theirs").read_text() == "x"


@POSIX
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads anything")
@pytest.mark.usefixtures("bare")
def test_a_key_that_cant_be_read_stops_sync_and_is_never_made_again(tmp_path):
    path = tmp_path / KEY_FILE
    path.write_bytes(keys.private_pem(made()))
    os.chmod(path, 0o000)
    try:
        with pytest.raises(KeyStoreError, match="can't be read"):
            load_key(str(tmp_path))
        assert sorted(p.name for p in tmp_path.iterdir()) == [KEY_FILE]
    finally:
        os.chmod(path, 0o600)
    assert load_key(str(tmp_path)).key == made()


def test_a_key_that_cant_be_made_private_stops_sync(tmp_path, monkeypatch):
    """Not its user's file (another user's, on a share): it can't be made private, so it isn't
    used."""
    path = tmp_path / KEY_FILE
    path.write_bytes(keys.private_pem(made()))
    os.chmod(path, 0o644)

    def refuse(p, m):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(os, "chmod", refuse)
    with pytest.raises(KeyStoreError, match="can be read by others and can't be made private"):
        load_key(str(tmp_path), posix=True)


def test_a_folder_that_cant_be_written_stops_sync_when_the_key_is_missing(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(store.tempfile, "mkstemp", refuse)
    with pytest.raises(KeyStoreError, match="can't be written: Permission denied"):
        load_key(str(tmp_path))
    assert not (tmp_path / KEY_FILE).exists()


def test_a_broken_key_that_cant_be_set_aside_stops_sync(tmp_path, monkeypatch):
    (tmp_path / KEY_FILE).write_bytes(b"")

    def refuse(a, b):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(KeyStoreError, match="can't be set aside"):
        load_key(str(tmp_path))
    assert (tmp_path / KEY_FILE).read_bytes() == b""


def test_a_folder_that_cant_be_looked_in_stops_sync(tmp_path, monkeypatch):
    def refuse(p, *a, **k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "stat", refuse)
    with pytest.raises(KeyStoreError, match="can't be read: Permission denied"):
        load_key(str(tmp_path))


@pytest.mark.usefixtures("bare")
def test_a_crash_while_writing_the_key_leaves_no_file_behind(tmp_path, monkeypatch):
    def crash(fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", crash)
    with pytest.raises(KeyStoreError, match="No space left"):
        load_key(str(tmp_path))
    assert list(tmp_path.iterdir()) == []


@POSIX
def test_a_fifo_where_the_key_belongs_is_refused_without_waiting_on_it(tmp_path):
    os.mkfifo(tmp_path / KEY_FILE)
    with pytest.raises(KeyStoreError, match="isn't a file is where the key belongs"):
        load_key(str(tmp_path))
    assert stat.S_ISFIFO(os.stat(tmp_path / KEY_FILE).st_mode)


@POSIX
def test_a_fifo_put_there_after_the_look_is_never_waited_on(tmp_path, monkeypatch):
    """The file is looked at, then a FIFO takes its place before it is opened."""
    path = tmp_path / KEY_FILE
    path.write_bytes(keys.private_pem(made()))
    real = os.open

    def swap(p, flags, *a):
        if str(p) == str(path) and not flags & os.O_CREAT:
            os.unlink(path)
            os.mkfifo(path)
        return real(p, flags, *a)

    monkeypatch.setattr(os, "open", swap)
    with pytest.raises(KeyStoreError, match="isn't a file"):
        load_key(str(tmp_path))


@pytest.mark.usefixtures("bare")
def test_another_musikata_making_the_key_first_gives_both_one_key(tmp_path):
    """Two starting at once: the one whose key is linked in second reads the first's."""
    theirs = keys.key_from_seed(bytes([9]) * 32)

    def racing():
        (tmp_path / KEY_FILE).write_bytes(keys.private_pem(theirs))  # the other won meanwhile
        return made()

    assert load_key(str(tmp_path), new_key=racing) == store.KeyFound(theirs)
    assert keys.key_from_pem((tmp_path / KEY_FILE).read_bytes()) == theirs
    assert sorted(p.name for p in tmp_path.iterdir()) == [KEY_FILE]


def test_a_key_half_written_by_another_musikata_stops_this_start(tmp_path):
    def racing():
        (tmp_path / KEY_FILE).write_bytes(b"-----BEGIN PRIVATE KEY-----\n")
        return made()

    with pytest.raises(KeyStoreError, match="being written by another MusiKata"):
        load_key(str(tmp_path), new_key=racing)


@pytest.mark.usefixtures("bare")
def test_a_filesystem_without_links_gets_the_key_made_in_place(tmp_path, monkeypatch):
    def no_links(a, b):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(os, "link", no_links)
    assert load_key(str(tmp_path), new_key=made) == store.KeyFound(made(), made=True)
    assert keys.key_from_pem((tmp_path / KEY_FILE).read_bytes()) == made()
    assert sorted(p.name for p in tmp_path.iterdir()) == [KEY_FILE]
    if os.name == "posix":
        assert mode(tmp_path / KEY_FILE) == 0o600
    (tmp_path / KEY_FILE).unlink()
    theirs = keys.key_from_seed(bytes([9]) * 32)

    def racing():
        (tmp_path / KEY_FILE).write_bytes(keys.private_pem(theirs))
        return made()

    assert load_key(str(tmp_path), new_key=racing) == store.KeyFound(theirs)


@pytest.mark.usefixtures("bare")
def test_what_a_crash_left_beside_the_key_is_swept_after_a_minute(tmp_path):
    for name in (".sync-cert-abc.pem", ".sync-key-abc.tmp", ".sync-cert-new.pem", "notes.txt"):
        (tmp_path / name).write_text("x")
    old = time.time() - 120
    for name in (".sync-cert-abc.pem", ".sync-key-abc.tmp", "notes.txt"):
        os.utime(tmp_path / name, (old, old))
    load_key(str(tmp_path), new_key=made)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == [".sync-cert-new.pem", "notes.txt", KEY_FILE]  # a fresh one may be in use
    assert store.sweep(str(tmp_path / "none")) == []


# ---------- the certificate's file


@pytest.mark.usefixtures("bare")
def test_the_identity_loads_into_tls_and_its_file_is_gone_at_once(tmp_path, monkeypatch):
    """A8.4: the certificate and key loaded from a private file beside the key, deleted at once."""
    seen = []
    real = ssl.SSLContext.load_cert_chain

    def watch(self, certfile, *a, **k):
        seen.append((certfile, mode(certfile) if os.name == "posix" else None))
        return real(self, certfile, *a, **k)

    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", watch)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    load_identity(ctx, str(tmp_path), made())
    [(path, perm)] = seen
    assert os.path.dirname(path) == str(tmp_path)
    assert perm in (0o600, None)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.usefixtures("bare")
def test_an_identity_that_wont_load_leaves_no_file_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(keys, "certificate_pem", lambda key: b"not a certificate\n")
    with pytest.raises(ssl.SSLError):
        load_identity(ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER), str(tmp_path), made())
    assert list(tmp_path.iterdir()) == []


# ---------- sync's JSON files


def test_the_sync_folder_is_in_the_roots_musikata(tmp_path):
    assert store.sync_dir(str(tmp_path)) == os.path.join(str(tmp_path), ".musikata", "sync")


@pytest.mark.parametrize(
    "text, state",
    [
        ("", BROKEN),
        ('{"format": 1, "members": [', BROKEN),
        ("not JSON", BROKEN),
        ("[1, 2]", BROKEN),
        ('"text"', BROKEN),
        ("null", BROKEN),
        ('{"format": 1}', OK),
        ('﻿{"format": 1}', OK),
        ('{"a": 1}', OK),
        ('{"format": 2, "a": 1}', NEWER),
    ],
    ids=[
        "empty",
        "cut short",
        "not JSON",
        "a list",
        "text",
        "null",
        "ok",
        "BOM",
        "no format",
        "newer",
    ],
)
def test_a_sync_file_is_read_in_each_shape(text, state):
    found = parse_json(text, 1)
    assert found.state == state
    assert found.writable == (state == OK)
    assert (found.data is None) == (state == BROKEN)


@pytest.mark.parametrize("fmt", ['"1"', "true", "1.5", "null", "[]"])
def test_a_format_not_a_whole_number_is_read_as_this_versions(fmt):
    found = parse_json(f'{{"format": {fmt}, "a": 1}}', 1)
    assert found.state == OK and found.data is not None and found.data["a"] == 1
    assert found.problems == (
        () if fmt == "null" else (f"format isn't a number: {json.loads(fmt)!r}; read as 1",)
    )


def test_a_missing_file_reads_missing_and_may_be_written(tmp_path):
    found = read_json(str(tmp_path / "cluster.json"), 1)
    assert found == store.Read(None, MISSING) and found.writable


@POSIX
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads anything")
def test_a_file_that_cant_be_read_is_never_written_over(tmp_path):
    path = tmp_path / "cluster.json"
    path.write_text('{"format": 1}')
    os.chmod(path, 0)
    try:
        found = read_json(str(path), 1)
    finally:
        os.chmod(path, 0o600)
    assert found.state == UNREADABLE and not found.writable


def test_a_file_not_utf8_is_broken_and_never_written_over(tmp_path):
    """Latin-1 a person's editor saved: read as text it would lose its letters at the next
    write, so it is broken (A2.10) and left as it is."""
    path = tmp_path / "x.json"
    path.write_bytes(b'{"format": 1, "name": "Caf\xe9 PC"}')
    found = read_json(str(path), 1)
    assert found.state == BROKEN and not found.writable and "UTF-8" in found.detail


def _nested(levels: int, inner: str = "1") -> str:
    """A sync file whose object holds lists `levels` deep, its own object counted."""
    return '{"format": 1, "a": ' + "[" * (levels - 1) + inner + "]" * (levels - 1) + "}"


@pytest.mark.parametrize("text", ["[" * 100_000, '{"a":' * 100_000 + "1" + "}" * 100_000])
def test_a_file_nested_100_000_deep_is_broken(tmp_path, text):
    path = tmp_path / "x.json"
    path.write_text(text)
    assert read_json(str(path), 1).state == BROKEN


@pytest.mark.parametrize("levels", [1, 2, MAX_DEPTH - 1, MAX_DEPTH, MAX_DEPTH + 1, MAX_DEPTH + 2])
def test_a_file_nested_past_the_fixed_depth_is_broken_on_any_system(levels):
    """A fixed depth, not the parser's: a system whose parser goes deeper reads the same (CI's
    Python parsed 100,000 deep). Brackets inside a string don't count."""
    found = parse_json(_nested(levels), 1)
    assert found.state == (OK if levels <= MAX_DEPTH else BROKEN)
    assert parse_json(_nested(levels, '"' + "[" * 100 + '"'), 1).state == found.state


@POSIX
def test_a_link_planted_at_a_temporary_name_is_never_followed(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("precious\n")
    folder = tmp_path / ".musikata" / "sync"
    folder.mkdir(parents=True)
    os.symlink(victim, folder / "cluster.json.tmp")
    assert write_json(str(folder / "cluster.json"), {"a": 1}, 1)
    assert victim.read_text() == "precious\n"
    assert not (folder / "cluster.json").is_symlink()
    assert sorted(p.name for p in folder.iterdir()) == ["cluster.json", "cluster.json.tmp"]


@POSIX
def test_a_written_file_has_the_systems_usual_permissions(tmp_path):
    path = tmp_path / "x.json"
    assert write_json(str(path), {}, 1)
    umask = os.umask(0)
    os.umask(umask)
    assert mode(path) == 0o666 & ~umask


def test_a_file_is_written_whole_with_its_format_and_every_field_kept(tmp_path):
    """A2.8, A2.10: written whole, the fields a newer version added kept, the format this one's."""
    path = tmp_path / ".musikata" / "sync" / "cluster.json"
    data = {"format": 0, "members": [{"id": "a"}], "from_a_newer_one": {"x": [1, 2]}, "ü": "é"}
    assert write_json(str(path), data, 1)
    assert read_json(str(path), 1) == store.Read({**data, "format": 1}, OK)
    assert sorted(p.name for p in path.parent.iterdir()) == ["cluster.json"]
    assert "é" in path.read_text(encoding="utf-8")  # UTF-8, as A2.10 says, not escaped


@pytest.mark.usefixtures("bare")
def test_a_write_that_fails_leaves_the_old_file_and_no_temporary_one(tmp_path, monkeypatch):
    path = tmp_path / "cluster.json"
    path.write_text('{"format": 1, "old": true}')

    def crash(a, b):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", crash)
    assert not write_json(str(path), {"new": True}, 1)
    assert json.loads(path.read_text()) == {"format": 1, "old": True}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cluster.json"]


@pytest.mark.usefixtures("bare")
def test_a_write_into_a_folder_that_cant_be_made_says_no(tmp_path):
    (tmp_path / ".musikata").write_text("a file, not a folder")
    assert not write_json(str(tmp_path / ".musikata" / "sync" / "x.json"), {}, 1)


# ---------- cluster.json, the folders file and a new key (#177's S3)

LIB = "7a1c0e1e-1111-4a4a-8888-000000000000"
ME = "aaaaaaaa-0000-4000-8000-000000000000"
OTHER = "bbbbbbbb-0000-4000-8000-000000000000"
OTHER_KEY = keys.key_from_seed(bytes([9]) * 32)


def two_members():
    from musikata_core.sync import cluster

    founding = cluster.found(made(), LIB, ME, "Studio", 1_000)
    records = cluster.Records.start(founding)
    intro = cluster.introduce(made(), records.cluster, OTHER, OTHER_KEY.public, "Laptop", 2_000)
    return records.add([intro]).records


def test_cluster_json_is_written_whole_and_read_back_the_same(tmp_path):
    """A2.8, A8.9: the records, the notice's state, the delivery marks and the records kept aside
    are written whole, then read back as written."""
    from musikata_core.sync import cluster

    records = two_members()
    removal = records.removal(made(), keys.fingerprint(OTHER_KEY.public), 3_000)
    records = records.add([removal]).records
    left = cluster.Records.start(cluster.found(made(), LIB, ME, "Studio", 500))
    aside = (cluster.Aside(left, keys.fingerprint(made().public)),)
    kept = cluster.Kept(records, delivered=frozenset({removal.fingerprint}), aside=aside)
    assert store.load_cluster(str(tmp_path)).state == MISSING
    assert store.save_cluster(str(tmp_path), kept, MISSING) == ""
    back = store.load_cluster(str(tmp_path))
    assert back.state == OK and back.writable
    assert back.kept.records.fingerprints == records.fingerprints
    assert back.kept.delivered == {removal.fingerprint}
    assert [(a.key, a.records.fingerprints) for a in back.kept.aside] == [
        (aside[0].key, left.fingerprints)
    ]
    written = json.loads(_text(store.cluster_path(str(tmp_path))))
    assert written["format"] == 1 and written["library"] == LIB
    assert {m["computer"] for m in written["members"]} == {ME}


@pytest.mark.parametrize("text", ["", "{", "[]", '"x"', "null", '{"records": 4}', "\x00"])
def test_a_broken_cluster_json_holds_no_records_and_is_set_aside_before_a_write(tmp_path, text):
    """A broken file (cut short, not JSON, not an object, no records list) gives no records; a
    pairing's write sets it aside as cluster.json.broken, never deleting it."""
    path = store.cluster_path(str(tmp_path))
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    found = store.load_cluster(str(tmp_path))
    assert found.kept.records is None
    kept = store.cluster.Kept(two_members())
    assert store.save_cluster(str(tmp_path), kept, found.state) == ""
    if found.state == BROKEN:
        assert _text(path + ".broken") == text
    assert store.load_cluster(str(tmp_path)).kept.records.fingerprints == two_members().fingerprints


def test_a_newer_or_unreadable_cluster_json_is_never_written_over(tmp_path):
    path = store.cluster_path(str(tmp_path))
    os.makedirs(os.path.dirname(path))
    newer = {"format": 2, "records": [r.to_json() for r in two_members()]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(newer, f)
    found = store.load_cluster(str(tmp_path))
    assert found.state == NEWER and not found.writable
    assert found.kept.records is not None  # read all the same
    kept = store.cluster.Kept(two_members())
    assert "newer" in store.save_cluster(str(tmp_path), kept, NEWER)
    assert "can't be read" in store.save_cluster(str(tmp_path), kept, UNREADABLE)
    assert json.loads(_text(path))["format"] == 2


def test_a_broken_cluster_json_that_cant_be_set_aside_isnt_written(tmp_path, monkeypatch):
    path = store.cluster_path(str(tmp_path))
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write("{")

    def refuse(a, b):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", refuse)
    why = store.save_cluster(str(tmp_path), store.cluster.Kept(two_members()), BROKEN)
    assert "set aside" in why and _text(path) == "{"


def test_a_cluster_json_whose_write_fails_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "write_json", lambda path, data, fmt: False)
    why = store.save_cluster(str(tmp_path), store.cluster.Kept(two_members()), MISSING)
    assert "couldn't be written" in why


def test_a_records_dropped_from_cluster_json_are_said_in_the_log(tmp_path, caplog):
    records = [r.to_json() for r in two_members()]
    records[1] = {**records[1], "signature": "00" * 64}
    path = store.cluster_path(str(tmp_path))
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "records": records}, f)
    found = store.load_cluster(str(tmp_path))
    assert len(found.kept.records) == 1
    assert "a record dropped" in caplog.text


CID = "ab" * 32


def _text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize(
    "content, marks",
    [
        (None, {}),
        ("", {}),
        ("[]", {}),
        ('{"folders": 3}', {}),
        ('{"folders": {"x": "k"}}', {}),
        ('{"folders": {"' + CID.upper() + '": "key"}}', {CID: "key"}),
        ('{"folders": {"' + CID + '": ""}}', {}),
        ('{"folders": {"' + CID + '": 7}}', {}),
        ('{"format": 9, "folders": {"' + CID + '": "k"}}', {CID: "k"}),
    ],
)
def test_the_folders_file_in_its_shapes(tmp_path, content, marks):
    """A8.9: which folder this computer pairs each cluster in; missing, broken, of other types,
    newer (read), an id in capitals (read in lower case), an empty or non-text folder (passed
    by)."""
    if content is not None:
        (tmp_path / store.FOLDERS_FILE).write_text(content, encoding="utf-8")
    assert store.load_folders(str(tmp_path)) == marks


def test_the_folders_file_is_written_whole_keeping_what_it_doesnt_know(tmp_path):
    (tmp_path / store.FOLDERS_FILE).write_text('{"later": [1], "folders": {}}', encoding="utf-8")
    assert store.save_folders(str(tmp_path), {CID: "k1"})
    data = json.loads((tmp_path / store.FOLDERS_FILE).read_text(encoding="utf-8"))
    assert data == {"later": [1], "folders": {CID: "k1"}, "format": 1}
    assert store.load_folders(str(tmp_path)) == {CID: "k1"}


def test_a_broken_folders_file_is_set_aside_and_a_newer_one_never_written(tmp_path, monkeypatch):
    path = tmp_path / store.FOLDERS_FILE
    path.write_text("{", encoding="utf-8")
    assert store.save_folders(str(tmp_path), {CID: "k"})
    assert (tmp_path / (store.FOLDERS_FILE + ".broken")).read_text(encoding="utf-8") == "{"
    path.write_text('{"format": 2, "folders": {}}', encoding="utf-8")
    assert not store.save_folders(str(tmp_path), {CID: "k"})
    path.write_text("{", encoding="utf-8")

    def refuse(a, b):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", refuse)
    assert not store.save_folders(str(tmp_path), {CID: "k"})


def test_a_new_key_sets_the_old_one_aside_as_removed_and_never_deletes_it(tmp_path):
    """A8.4, A8.9: a computer its records put out makes a new key before it pairs again; the old
    key file is set aside under its fingerprint, still a key, never deleted."""
    old = load_key(str(tmp_path), new_key=made).key
    new_one = keys.key_from_seed(bytes([7]) * 32)
    found = store.renew_key(str(tmp_path), old, new_key=lambda: new_one)
    assert found.made and found.key.public == new_one.public
    aside = tmp_path / store.REMOVED_KEY.format(keys.fingerprint(old.public)[:16])
    assert keys.key_from_pem(aside.read_bytes()).public == old.public
    assert found.mended == f"set aside as {aside.name}"
    assert load_key(str(tmp_path)).key.public == new_one.public


def test_a_new_key_is_made_when_the_old_file_went_meanwhile(tmp_path):
    old = load_key(str(tmp_path), new_key=made).key
    os.unlink(tmp_path / KEY_FILE)
    found = store.renew_key(str(tmp_path), old)
    assert found.made and found.key.public != old.public


def test_a_key_that_cant_be_set_aside_stays_and_says_why(tmp_path, monkeypatch):
    old = load_key(str(tmp_path), new_key=made).key

    def refuse(a, b):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(KeyStoreError, match="set aside"):
        store.renew_key(str(tmp_path), old)
    monkeypatch.undo()
    assert load_key(str(tmp_path)).key.public == old.public


def test_a_key_renewed_first_by_another_musikata_is_used_and_the_old_one_kept(tmp_path):
    """The review of S3, finding 12: a second MusiKata, still holding the old key, renewed it
    again: the new key was set aside under the old one's name, and the old key lost."""
    old = load_key(str(tmp_path), new_key=made).key
    first = keys.key_from_seed(bytes([7]) * 32)
    store.renew_key(str(tmp_path), old, new_key=lambda: first)
    aside = tmp_path / store.REMOVED_KEY.format(keys.fingerprint(old.public)[:16])
    found = store.renew_key(str(tmp_path), old, new_key=lambda: keys.key_from_seed(bytes([8]) * 32))
    assert found.key.public == first.public and not found.made
    assert keys.key_from_pem(aside.read_bytes()).public == old.public
    assert load_key(str(tmp_path)).key.public == first.public


def test_a_new_key_that_cant_be_made_puts_the_old_one_back(tmp_path, monkeypatch):
    """renew_key's word: on KeyStoreError the old key file is where it was."""
    old = load_key(str(tmp_path), new_key=made).key
    real, reads = store._read_key_file, []

    def read(path):  # the old key read, then the file another MusiKata is said to be writing
        reads.append(path)
        if len(reads) > 1:
            raise KeyStoreError("is being written")
        return real(path)

    monkeypatch.setattr(store, "_create_key", lambda folder, path, key: False)
    monkeypatch.setattr(store, "_read_key_file", read)
    with pytest.raises(KeyStoreError):
        store.renew_key(str(tmp_path), old)
    monkeypatch.undo()
    assert load_key(str(tmp_path)).key.public == old.public
    assert not (tmp_path / store.REMOVED_KEY.format(keys.fingerprint(old.public)[:16])).exists()


def test_a_key_file_gone_as_it_is_set_aside_is_made_anew(tmp_path, monkeypatch):
    old = load_key(str(tmp_path), new_key=made).key
    real = os.replace

    def gone(a, b):  # the file went between its reading and its setting aside
        monkeypatch.setattr(os, "replace", real)
        os.unlink(a)
        raise FileNotFoundError(2, "gone")

    monkeypatch.setattr(os, "replace", gone)
    new_one = keys.key_from_seed(bytes([9]) * 32)
    found = store.renew_key(str(tmp_path), old, new_key=lambda: new_one)
    assert found.made and found.key.public == new_one.public


def test_a_file_put_back_is_its_bytes_or_gone(tmp_path, monkeypatch):
    """What a pairing that can't be kept writes back (A8.8): the bytes it found, or no file."""
    path = str(tmp_path / "f.json")
    assert store.read_bytes(path) is None and store.put_back(path, None)  # none, none
    assert store.put_back(path, b"{}") and store.read_bytes(path) == b"{}"
    assert store.put_back(path, None) and not os.path.exists(path)
    os.makedirs(path)  # a folder in its place can't be removed as a file
    assert not store.put_back(path, None)


@pytest.mark.usefixtures("bare")
def test_bytes_written_with_no_free_temporary_name_or_a_failed_move_leave_nothing(
    tmp_path, monkeypatch
):
    path = str(tmp_path / "f.json")
    monkeypatch.setattr(store.secrets, "token_hex", lambda n: "same")
    (tmp_path / ".f.json.same.tmp").write_text("taken")
    assert not store.write_bytes(path, b"x") and not os.path.exists(path)
    (tmp_path / ".f.json.same.tmp").unlink()

    def refuse(a, b):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(os, "replace", refuse)
    assert not store.write_bytes(path, b"x")
    assert sorted(os.listdir(tmp_path)) == []


def test_a_cluster_json_holding_no_usable_records_is_set_aside_before_a_write(tmp_path):
    """The review of S3, finding 12: a cluster.json whose founding no longer checks (bit rot, a
    hand edit) read as OK with no records, and a pairing wrote over it; it is set aside first."""
    records = [r.to_json() for r in two_members()]
    records[0] = {**records[0], "signature": "00" * 64}  # the founding
    path = store.cluster_path(str(tmp_path))
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "records": records}, f)
    found = store.load_cluster(str(tmp_path))
    assert found.kept.records is None and found.state == store.BROKEN and found.writable
    fresh = cluster.Kept(two_members())
    assert store.save_cluster(str(tmp_path), fresh, found.state) == ""
    assert json.loads(_text(path + store.BROKEN_SUFFIX))["records"] == records


# ---------- the log's files (A8.10)


def log_entries(identity, count, computer="00000009-0000-4000-8000-000000000009", kind="tags"):
    from musikata_core.sync import log as logs

    copy = logs.Log(identity)
    made_ = []
    for n in range(1, count + 1):
        e = copy.make(computer, 1765465200000 + n, kind, f"entry {n}", [{"path": f"{n}.flac"}])
        copy.add(e, 1765465200000)
        made_.append(e)
    return made_


LOG_A = "0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f"
LOG_B = "5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c"
NOW_MS = 1765465200000


def test_entries_are_kept_as_their_bytes_one_file_each_and_read_back(tmp_path):
    from musikata_core.sync import log as logs

    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 3)
    assert all(files.keep(e) for e in made_)
    path = tmp_path / ".musikata" / "sync" / "log" / LOG_A / "2.json"
    assert path.read_bytes() == made_[1].data
    assert files.size(LOG_A, 2) == len(made_[1].data) and files.read(LOG_A, 2) == made_[1].data
    assert files.read(LOG_A, 2, 3, 5) == made_[1].data[3:8]
    assert files.size(LOG_A, 9) is None and files.read(LOG_A, 9) is None
    files.drop(logs.Chain(LOG_A, 2, made_[1].fingerprint))
    assert sorted(os.listdir(path.parent)) == ["3.json", "marks.json"]


def test_waiting_files_are_written_where_they_stop_and_listed_to_resume(tmp_path):
    files = store.LogFiles(str(tmp_path))
    fp = "ab" * 32
    assert files.write_waiting(LOG_A, 7, fp, 0, b"abc")
    assert files.write_waiting(LOG_A, 7, fp, 3, b"def")
    assert files.write_waiting(LOG_A, 7, fp, 1, b"B")  # the same bytes again from another copy
    assert not files.write_waiting(LOG_A, 7, fp, 9, b"x")  # past what it holds: starts again
    (tmp_path / ".musikata" / "sync" / "log" / "not-a-log").mkdir()
    (tmp_path / ".musikata" / "sync" / "log" / LOG_A / "7.waiting").write_bytes(b"?")
    assert files.waiting() == [store.wire.Waiting(LOG_A, 7, fp, 6)]
    assert files.finish_waiting(LOG_A, 7, fp) == b"aBcdef"
    files.drop_waiting(LOG_A, 7, fp)
    assert files.waiting() == [] and files.finish_waiting(LOG_A, 7, fp) is None
    files.drop_waiting(LOG_A, 7, fp)  # gone already: nothing to do
    (tmp_path / ".musikata" / "sync" / "log" / LOG_B).write_text("a file where a log's folder goes")
    assert not files.write_waiting(LOG_B, 1, fp, 0, b"x")


def test_a_log_is_loaded_with_its_marks_its_base_and_what_was_applied(tmp_path):
    from musikata_core.sync import log as logs

    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 4)
    loaded = logs.Log(LOG_B)
    for i, e in enumerate(made_):
        files.keep(e)
        loaded.add(e, NOW_MS + i * 2 * 86_400_000)
    loaded.chains[LOG_A].ahead.add(4)
    loaded.drop(LOG_A, 1)
    assert files.drop(loaded.chains[LOG_A])
    found = store.load_log(str(tmp_path), LOG_B, {LOG_A: 3}, NOW_MS + 10**9)
    c = found.log.chains[LOG_A]
    assert (c.base, c.base_fp, c.fps) == (
        1,
        made_[0].fingerprint,
        [e.fingerprint for e in made_[1:]],
    )
    assert c.stored == loaded.chains[LOG_A].stored and c.ahead == {4}
    assert found.log.applied == {LOG_A: 3} and found.problems == () and found.forks == ()
    assert found.log.own == LOG_B


def test_entries_stored_with_no_mark_are_marked_stored_when_read(tmp_path):
    files = store.LogFiles(str(tmp_path))
    for e in log_entries(LOG_A, 2):
        files.keep(e)
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.chains[LOG_A].stored == [[1, 2, NOW_MS, NOW_MS]]


@pytest.mark.parametrize(
    ("shape", "write", "problem"),
    [
        ("empty", lambda d: b"", "2.json: empty"),
        ("cut short by a sync tool", lambda d: d[:-7], "2.json: not an entry"),
        ("not JSON", lambda d: b"\x00\x01garbage", "2.json: not an entry"),
        ("not canonical", lambda d: json.dumps(json.loads(d), indent=2).encode(), "not canonical"),
    ],
)
def test_a_broken_entry_file_and_those_after_it_come_again(tmp_path, shape, write, problem):
    """Shapes: an entry's file empty, cut short by a sync tool, not JSON (or not canonical)."""
    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 3)
    for e in made_:
        files.keep(e)
    path = tmp_path / ".musikata" / "sync" / "log" / LOG_A / "2.json"
    path.write_bytes(write(made_[1].data))
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.highest(LOG_A) == 1
    assert any(problem in p for p in found.problems)
    assert any("3 isn't next" in p for p in found.problems)


def test_an_entry_file_whose_name_isnt_its_n_or_its_folder_its_log_is_passed_by(tmp_path):
    """Shapes: an entry's file whose name isn't its `n`."""
    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 3)
    folder = tmp_path / ".musikata" / "sync" / "log" / LOG_A
    files.keep(made_[0])
    (folder / "2.json").write_bytes(made_[2].data)
    other = tmp_path / ".musikata" / "sync" / "log" / LOG_B
    other.mkdir()
    (other / "1.json").write_bytes(made_[0].data)
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.highest(LOG_A) == 1 and found.log.highest(LOG_B) == 0
    assert sum("not its name" in p for p in found.problems) == 2


@pytest.mark.parametrize(
    "name",
    [
        "2 (Desktop's conflicted copy 2026-12-11).json",  # Dropbox
        "2.sync-conflict-20261211-153000-ABCDEFG.json",  # Syncthing
        "2-Desktop.json",  # OneDrive
    ],
)
def test_a_sync_tools_conflicted_copy_is_no_entry_and_another_entry_in_it_is_a_fork(tmp_path, name):
    """Shapes: a sync tool's "conflicted copy" of an entry's file."""
    from musikata_core.sync import log as logs

    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 2)
    for e in made_:
        files.keep(e)
    theirs = log_entries(LOG_A, 2, kind="trash")[1]
    folder = tmp_path / ".musikata" / "sync" / "log" / LOG_A
    (folder / name).write_bytes(theirs.data)
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.highest(LOG_A) == 2
    assert found.forks == (logs.Fork(LOG_A, 2, "00000009-0000-4000-8000-000000000009"),)
    assert found.log.forks[LOG_A] == found.forks[0]
    (folder / name).write_bytes(made_[1].data)  # the same entry: no fork
    assert store.load_log(str(tmp_path), LOG_B, {}, NOW_MS).forks == ()
    (folder / name).write_bytes(log_entries(LOG_B, 1)[0].data)  # another log's: passed by
    assert store.load_log(str(tmp_path), LOG_B, {}, NOW_MS).forks == ()


def test_what_isnt_the_logs_beside_it_is_passed_by(tmp_path):
    """Shapes: a folder that isn't a log's, and files that aren't the log's."""
    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 1)
    files.keep(made_[0])
    root = tmp_path / ".musikata" / "sync" / "log"
    folder = root / LOG_A
    for name in (
        ".DS_Store",
        "desktop.ini",
        ".1.json.0a1b2c.tmp",
        "Thumbs.db",
        f"1.{'ab' * 32}.waiting",
    ):
        (folder / name).write_bytes(b"\x00junk")
    (folder / "01.json").write_bytes(made_[0].data)  # not a name the log writes: a copy
    (folder / "2.json").mkdir()  # can't be read as a file
    (root / LOG_A.upper()).mkdir()
    (root / "notes.txt").write_text("x")
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.highest(LOG_A) == 1 and list(found.log.chains) == [LOG_A]
    assert {p.split(":")[0] for p in found.problems} == {
        LOG_A.upper(),
        "notes.txt",
        f"{LOG_A}/01.json",
        f"{LOG_A}/2.json",
    }
    assert store.load_log(str(tmp_path / "none"), LOG_B, {}, NOW_MS).log.chains == {}


@pytest.mark.parametrize(
    ("marks", "problem"),
    [
        ({"base": {"n": "1", "fingerprint": "ab" * 32}}, "base"),
        ({"base": {"n": 1, "fingerprint": "xy"}}, "base"),
        ({"base": 3}, "base"),
        ({"stored": [[1, 2, 3]]}, "run of stores"),
        ({"stored": [[2, 1, 0, 0]]}, "run of stores"),
        ({"stored": [[1, 1, -5, 0]]}, "run of stores"),
        ({"stored": ["x"]}, "run of stores"),
    ],
)
def test_marks_in_another_shape_are_dropped_and_said(tmp_path, marks, problem):
    """Shapes: the marks beside a log (its base, when stored, ahead) missing, of another type."""
    files = store.LogFiles(str(tmp_path))
    for e in log_entries(LOG_A, 2):
        files.keep(e)
    store.write_json(os.path.join(files.folder, LOG_A, "marks.json"), marks, 1)
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.highest(LOG_A) == 2 and found.log.chains[LOG_A].base == 0
    assert any(problem in p for p in found.problems)


def test_marks_of_odd_types_and_a_broken_file_hold_nothing(tmp_path):
    from musikata_core.sync import log as logs

    assert logs.Marks.from_json({"stored": "x", "ahead": "y"}) == (logs.Marks(), [])
    assert logs.Marks.from_json({"ahead": [3, "4", -1, True]})[0].ahead == {3}
    files = store.LogFiles(str(tmp_path))
    for e in log_entries(LOG_A, 2):
        files.keep(e)
    (tmp_path / ".musikata" / "sync" / "log" / LOG_A / "marks.json").write_text("{")
    found = store.load_log(str(tmp_path), LOG_B, {}, NOW_MS)
    assert found.log.highest(LOG_A) == 2 and found.log.chains[LOG_A].ahead == set()


def test_a_newer_formats_entries_are_read_held_and_those_dropped_but_left_passed_by(tmp_path):
    """Shapes: entries of a newer `format` in the files (held, unapplied), and an entry dropped
    whose file a crash left (passed by: it is before the base)."""
    from musikata_core.sync import log as logs

    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, 2)
    newer = {"format": 2, "log": LOG_A, "n": 3, "prev": made_[1].fingerprint, "kind": "tags"}
    third = logs.read(logs.canonical(newer))
    for e in [*made_, third]:
        files.keep(e)
    held = logs.Log(LOG_B)
    for e in made_:
        held.add(e, NOW_MS)
    assert files.save_marks(held.chains[LOG_A])  # no base yet
    written = json.loads((tmp_path / ".musikata/sync/log" / LOG_A / "marks.json").read_text())
    assert "base" not in written
    held.drop(LOG_A, 1)
    assert files.save_marks(held.chains[LOG_A])
    found = store.load_log(str(tmp_path), LOG_B, {LOG_A: 2}, NOW_MS)
    assert found.log.highest(LOG_A) == 3 and found.log.chains[LOG_A].base == 1
    assert found.log.newer() == {LOG_A: 3} and found.problems == ()


def _own_log(tmp_path, count=6):
    """This copy's own log (LOG_A) of `count` entries, kept as files."""
    files = store.LogFiles(str(tmp_path))
    made_ = log_entries(LOG_A, count)
    for e in made_:
        assert files.keep(e)
    return files, made_


@pytest.mark.parametrize("marks", ["missing", "cut short", "older than the files"])
def test_marks_lost_or_older_than_the_files_take_the_base_from_the_lowest_file(tmp_path, marks):
    """Review finding 2: marks.json missing, cut short or saved before a drop (the files of 1 to 3
    gone) held nothing of the log, and the own log's next entry was 1, written over 4.json. The
    base is the lowest file's `prev` when this copy applied everything before it."""
    files, made_ = _own_log(tmp_path)
    path = os.path.join(files.folder, LOG_A, store.MARKS_FILE)
    assert files.save_marks(logs_chain(made_, 0))  # marks with no base
    for n in (1, 2, 3):
        os.unlink(files.path(LOG_A, n))
    if marks == "missing":
        os.unlink(path)
    elif marks == "cut short":
        with open(path, "r+b") as f:
            f.truncate(10)
    found = store.load_log(str(tmp_path), LOG_A, {LOG_A: 6}, NOW_MS)
    c = found.log.chains[LOG_A]
    assert (c.base, c.base_fp, c.highest) == (3, made_[2].fingerprint, 6)
    assert found.cut == 0 and any("held from 4" in p for p in found.problems)
    nxt = found.log.make("00000009-0000-4000-8000-000000000009", NOW_MS, "tags", "next", [])
    assert (nxt.n, nxt.prev) == (7, made_[5].fingerprint)
    other = store.load_log(str(tmp_path), LOG_B, {LOG_A: 2}, NOW_MS)  # 3 never applied here
    assert LOG_A not in other.log.chains and other.cut == 0


def logs_chain(made_, upto):
    """A chain of `made_` dropped up to `upto`: what the marks of a drop name."""
    from musikata_core.sync import log as logs

    held = logs.Log(LOG_B)
    for e in made_:
        held.add(e, NOW_MS)
    if upto:
        held.drop(LOG_A, upto)
    return held.chains[LOG_A]


def test_a_drop_saves_the_marks_before_it_removes_a_file(tmp_path, monkeypatch):
    """Review finding 2: a crash between removing a dropped entry's file and saving the marks left
    marks older than the files. The marks go first; none removed when they can't be saved."""
    files, made_ = _own_log(tmp_path)
    marks = os.path.join(files.folder, LOG_A, store.MARKS_FILE)
    os.mkdir(marks)  # can't be written over
    assert not files.drop(logs_chain(made_, 3))
    assert sorted(os.listdir(os.path.dirname(marks))) == [
        *(f"{n}.json" for n in range(1, 7)),
        "marks.json",
    ]
    os.rmdir(marks)
    seen = []
    real = store.put_back

    def remove(path, body):
        with open(marks, encoding="utf-8") as f:
            seen.append(json.load(f)["base"]["n"])
        return real(path, body)

    monkeypatch.setattr(store, "put_back", remove)
    folder = os.path.join(files.folder, LOG_A)
    with open(os.path.join(folder, f"2.{'ab' * 32}.waiting"), "wb") as f:
        f.write(b"x")
    assert files.drop(logs_chain(made_, 3))
    assert seen == [3, 3, 3, 3]  # the marks named the base before each file went
    assert sorted(os.listdir(folder)) == ["4.json", "5.json", "6.json", "marks.json"]
    found = store.load_log(str(tmp_path), LOG_B, {LOG_A: 6}, NOW_MS)
    assert found.log.chains[LOG_A].base == 3 and found.problems == ()


@pytest.mark.parametrize("lost", ["a middle entry broken", "the latest lost"])
def test_the_own_log_cut_makes_nothing_until_the_others_send_the_rest(tmp_path, lost):
    """Review finding 3: after an entry of the own log was lost or broken, the next local change
    took its number and wrote over entries never sent; the own log forked. Now the cut is said, the
    log makes nothing, and once another copy sends what was lost it goes on."""
    from musikata_core.sync import log as logs

    files, made_ = _own_log(tmp_path)
    if lost == "a middle entry broken":
        with open(files.path(LOG_A, 3), "r+b") as f:
            f.truncate(20)
    else:
        os.unlink(files.path(LOG_A, 6))
    before = {n: files.read(LOG_A, n) for n in (4, 5)}  # never sent: never written over
    found = store.load_log(str(tmp_path), LOG_A, {LOG_A: 6}, NOW_MS)
    assert found.cut == 6 and found.log.own_cut()
    assert any("its own log held to" in p for p in found.problems)
    with pytest.raises(logs.OwnLogCut):
        found.log.make("00000009-0000-4000-8000-000000000009", NOW_MS, "tags", "next", [])
    for e in made_[found.log.highest(LOG_A) :]:  # the others send the rest
        assert found.log.check(e) == logs.NEW and files.keep(e)
        found.log.add(e, NOW_MS)
    assert not found.log.own_cut()
    assert {n: files.read(LOG_A, n) for n in before} == before
    assert [files.read(LOG_A, n) for n in (3, 6)] == [made_[2].data, made_[5].data]
    nxt = found.log.make("00000009-0000-4000-8000-000000000009", NOW_MS, "tags", "next", [])
    assert (nxt.n, nxt.prev) == (7, made_[5].fingerprint)
    none = store.load_log(str(tmp_path / "empty"), LOG_A, {LOG_A: 6}, NOW_MS)
    assert none.cut == 6  # never begun again at 1


def test_an_entry_file_is_written_once_and_never_over_another_entry(tmp_path, monkeypatch):
    """Review finding 3: `keep` wrote over a file holding another entry of that number. The same
    bytes are left as they are; another entry of that log and number is refused, kept as found; a
    file that isn't that entry (cut short, or another entry misnamed) is replaced."""
    files, made_ = _own_log(tmp_path, 2)
    writes = []
    real = store.write_bytes
    monkeypatch.setattr(store, "write_bytes", lambda p, b: (writes.append(p), real(p, b))[1])
    assert files.keep(made_[1]) and writes == []
    theirs = log_entries(LOG_A, 2, kind="trash")[1]
    assert not files.keep(theirs) and files.read(LOG_A, 2) == made_[1].data
    with open(files.path(LOG_A, 2), "r+b") as f:
        f.truncate(9)
    assert files.keep(made_[1]) and files.read(LOG_A, 2) == made_[1].data
    with open(files.path(LOG_A, 2), "wb") as f:
        f.write(made_[0].data)
    assert files.keep(made_[1]) and files.read(LOG_A, 2) == made_[1].data


def test_a_file_written_has_its_folder_flushed_after_the_rename(tmp_path, monkeypatch):
    """Review finding 3: `write_bytes` flushed the file but not its folder, so a power cut could
    lose the rename (an entry, or the marks). A folder that can't be flushed is left as it is."""
    flushed = []
    real = os.fsync

    def fsync(fd):
        flushed.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        return real(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    assert store.write_bytes(str(tmp_path / "a" / "x.json"), b"{}")
    assert flushed == [False, True]

    def refuse(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(22, "not on this filesystem")
        return real(fd)

    monkeypatch.setattr(os, "fsync", refuse)
    assert store.write_bytes(str(tmp_path / "a" / "x.json"), b"[]")
    assert (tmp_path / "a" / "x.json").read_bytes() == b"[]"


@pytest.mark.parametrize(
    ("ahead_s", "later_s", "marked"),
    [(10 * 60, 0, True), (10 * 60, 8 * 60, True), (4 * 60, 0, False), (10 * 60, -3600, True)],
)
def test_an_ahead_mark_lost_by_a_crash_is_made_again_when_read(tmp_path, ahead_s, later_s, marked):
    """Review finding 11: an entry marked ahead when stored lost its mark when the copy crashed
    before saving the marks. It is marked again when read, its `time` against when its file was
    written (or now, when that is later: a clock set back meanwhile)."""
    from musikata_core.sync import log as logs

    files = store.LogFiles(str(tmp_path))
    stored_s = NOW_MS // 1000
    e = logs.make(
        LOG_A,
        1,
        logs.NONE,
        "00000009-0000-4000-8000-000000000009",
        (stored_s + ahead_s) * 1000,
        {},
        "tags",
        "x",
        [],
    )
    assert files.keep(e)
    os.utime(files.path(LOG_A, 1), (stored_s, stored_s))
    found = store.load_log(str(tmp_path), LOG_B, {}, (stored_s + max(later_s, 0)) * 1000)
    assert (found.log.chains[LOG_A].ahead == {1}) == marked
    held = logs.Log(LOG_B)
    held.add(e, stored_s * 1000)
    held.chains[LOG_A].ahead.clear()  # the marks say it isn't: they are kept as they say
    assert files.save_marks(held.chains[LOG_A])
    assert store.load_log(str(tmp_path), LOG_B, {}, NOW_MS).log.chains[LOG_A].ahead == set()


def test_waiting_files_of_entries_held_or_dropped_are_removed_when_read(tmp_path):
    """Review finding 8: nothing but its own stream finishing removed a waiting file, so one a
    crash left between keeping its entry and removing it, or another branch's, stayed and was said
    in every `have`. Those of entries held or dropped go when the log is read; the rest stay."""
    files, made_ = _own_log(tmp_path, 4)
    assert files.drop(logs_chain(made_, 1))
    folder = os.path.join(files.folder, LOG_A)
    names = [f"{n}.{'ab' * 32}.waiting" for n in (1, 3, 5, 7)]  # dropped, held, next, past it
    for name in names:
        with open(os.path.join(folder, name), "wb") as f:
            f.write(b"part")
    store.load_log(str(tmp_path), LOG_B, {LOG_A: 4}, NOW_MS)
    assert [(w.n, w.at) for w in files.waiting()] == [(5, 4), (7, 4)]


def test_a_waiting_file_past_what_an_entry_may_be_is_never_said(tmp_path):
    """Review finding 8: a waiting file past 64 MiB (or numbered past what an entry may be) went
    into `have`, which every other copy refused as malformed. It is passed by."""
    files = store.LogFiles(str(tmp_path))
    folder = os.path.join(files.folder, LOG_A)
    os.makedirs(folder)
    with open(os.path.join(folder, f"7.{'ab' * 32}.waiting"), "wb") as f:
        f.truncate(store.wire.MAX_ENTRY + 1)
    with open(os.path.join(folder, f"9999999999999999.{'ab' * 32}.waiting"), "wb") as f:
        f.write(b"x")
    with open(os.path.join(folder, f"8.{'ab' * 32}.waiting"), "wb") as f:
        f.truncate(store.wire.MAX_ENTRY)
    assert files.waiting() == [store.wire.Waiting(LOG_A, 8, "ab" * 32, store.wire.MAX_ENTRY)]


# ---------- a music folder that isn't there (R2.10, R20.16)


def test_nothing_is_written_where_the_music_folder_isnt(tmp_path, caplog):
    """A drive gone while sync runs leaves its mount point, empty: each of sync's files was made
    there, `.musikata` and all, hidden once the drive came back and taken for a folder's if it
    didn't."""
    root = tmp_path / "mount"
    root.mkdir()
    files = store.LogFiles(str(root))
    log_ = logs.Log("0b6fd2a4-7c1e-4f3b-9e8d-2a1c5b7d9e0f")
    entry = log_.make("5d1e9a7c-3b2f-4e6d-8a1c-7f9e2b4d6a8c", 0, logs.SETTINGS, "One",
                      [{"setting": "a.b", "value": 1}])  # fmt: skip
    path = os.path.join(store.sync_dir(str(root)), "record.json")
    assert not store.write_json(path, {}, 1) and not files.keep(entry)
    assert not files.write_waiting(log_.own, 1, "a" * 64, 0, b"x")
    assert not files.save_marks(log_.chain(log_.own))
    assert os.listdir(root) == [] and "its music folder isn't there" in caplog.text
    root_json(root)  # the drive back
    assert store.write_json(path, {}, 1) and files.keep(entry)
    assert store.write_json(str(tmp_path / "settings" / "key.json"), {}, 1)  # no music folder's
