"""A root's id and finding its index (src/musikata_core/roots.py; A2.9, R1.5): where this computer
keeps indexes, a root found again at another path, a copy given its own, a root that can't be
written kept by its path, and indexes not opened for 180 days removed.

Why: the index is rebuilt from the files, but at 50,000 songs that is minutes; a drive that comes
back as F: instead of E:, or a copy made for a party, must find its own index and not another's."""

import json
import os
import shutil
from datetime import UTC, datetime, timedelta

import pytest
from fakes import FakeClock

from musikata_core import clock, roots


def test_where_each_platform_keeps_its_indexes_and_musikata_data_moves_them():
    env = {"HOME": "/h"}
    assert roots.roots_dir(env, "linux") == "/h/.local/share/musikata/roots"
    assert roots.roots_dir({**env, "XDG_DATA_HOME": "/x"}, "linux") == "/x/musikata/roots"
    assert roots.roots_dir(env, "darwin") == "/h/Library/Application Support/MusiKata/Roots"
    win = roots.roots_dir({"USERPROFILE": "/u", "LOCALAPPDATA": "/l"}, "win32")
    assert win == os.path.join("/l", "MusiKata", "Roots")
    assert roots.roots_dir({**env, "MUSIKATA_DATA": "/d"}, "linux") == "/d/roots"


def test_where_each_platform_keeps_its_caches_and_musikata_data_moves_them():
    env = {"HOME": "/h"}
    assert roots.caches_dir(env, "linux") == os.path.join("/h", ".cache", "musikata")
    assert roots.caches_dir({**env, "XDG_CACHE_HOME": "/x"}, "linux") == os.path.join(
        "/x", "musikata"
    )
    assert roots.caches_dir(env, "darwin") == os.path.join("/h", "Library", "Caches", "MusiKata")
    assert roots.caches_dir({"USERPROFILE": "/u"}, "win32") == os.path.join(
        "/u", "AppData", "Local", "MusiKata", "Cache"
    )
    assert roots.caches_dir({"LOCALAPPDATA": "/l"}, "win32") == os.path.join(
        "/l", "MusiKata", "Cache"
    )
    assert roots.caches_dir({**env, "MUSIKATA_DATA": "/d"}, "linux") == os.path.join("/d", "cache")


def test_where_each_platform_keeps_its_app_log_and_musikata_data_moves_it():
    """R14.3, R1.5's table."""
    env = {"HOME": "/h"}
    assert roots.logs_dir(env, "linux") == os.path.join("/h", ".local", "state", "musikata")
    assert roots.logs_dir({**env, "XDG_STATE_HOME": "/s"}, "linux") == os.path.join(
        "/s", "musikata"
    )
    assert roots.logs_dir(env, "darwin") == os.path.join("/h", "Library", "Logs", "MusiKata")
    assert roots.logs_dir({"USERPROFILE": "/u"}, "win32") == os.path.join(
        "/u", "AppData", "Local", "MusiKata", "Logs"
    )
    assert roots.logs_dir({"LOCALAPPDATA": "/l"}, "win32") == os.path.join("/l", "MusiKata", "Logs")
    assert roots.logs_dir({**env, "MUSIKATA_DATA": "/d"}, "linux") == os.path.join("/d", "logs")


def test_decide_a_root_seen_at_its_path_moved_or_copied():
    assert roots.decide(None, "/m", False) == "use"
    assert roots.decide("/m", "/m", True) == "use"
    assert roots.decide("/old", "/new", False) == "moved"
    assert roots.decide("/old", "/new", True) == "copy"


def _root(tmp_path, name="Music"):
    r = tmp_path / name
    (r / "Artist").mkdir(parents=True)
    return str(r)


def test_a_new_root_gets_an_id_in_root_json_and_an_index_named_by_it(tmp_path):
    root, base = _root(tmp_path), str(tmp_path / "roots")
    found = roots.find_index(root, base, FakeClock())
    data = json.loads((tmp_path / "Music" / ".musikata" / "root.json").read_text())
    assert data["format"] == 1 and found.key == data["id"] and found.writable
    assert found.folder == os.path.join(base, data["id"])
    with open(os.path.join(found.folder, "index.json")) as f:
        index = json.load(f)
    assert index["path"] == os.path.realpath(root)
    again = roots.find_index(root, base, FakeClock())
    assert again == found


def test_a_root_mounted_at_another_path_keeps_its_index(tmp_path):
    root, base = _root(tmp_path), str(tmp_path / "roots")
    first = roots.find_index(root, base, FakeClock())
    moved = str(tmp_path / "Mounted")
    os.rename(root, moved)
    second = roots.find_index(moved, base, FakeClock())
    assert second.key == first.key and second.folder == first.folder
    with open(os.path.join(second.folder, "index.json")) as f:
        index = json.load(f)
    assert index["path"] == os.path.realpath(moved)


def test_a_copy_keeps_its_id_and_gets_an_index_of_its_own_by_its_path(tmp_path):
    """A2.9: a copy found beside its original keeps the library id (it changes only by pairing,
    R20.11), and its index is its own, kept under the id and its path, found again at its next
    open; the original keeps its index (the review of S3, finding 4: a new id was written)."""
    root, base = _root(tmp_path), str(tmp_path / "roots")
    first = roots.find_index(root, base, FakeClock())
    copy = str(tmp_path / "Copy")
    shutil.copytree(root, copy)
    second = roots.find_index(copy, base, FakeClock())
    assert second.key != first.key and second.key == roots.copy_key(first.key, copy)
    assert roots.root_id(copy) == roots.root_id(root) == first.key and second.writable
    assert roots.find_index(copy, base, FakeClock()) == second
    assert roots.find_index(root, base, FakeClock()) == first
    index = json.loads((tmp_path / "roots" / second.key / "index.json").read_text())
    assert index["path"] == os.path.realpath(copy)
    assert roots.recorded(copy, base) == roots.Found(second.folder, second.key, False)


def test_root_json_keeps_fields_a_later_version_added_when_an_id_is_written(tmp_path):
    root = _root(tmp_path)
    meta = tmp_path / "Music" / ".musikata"
    meta.mkdir()
    (meta / "root.json").write_text(json.dumps({"format": 1, "added_later": [1]}))
    roots.find_index(root, str(tmp_path / "roots"), FakeClock())
    data = json.loads((meta / "root.json").read_text())
    assert data["added_later"] == [1] and data["id"]


@pytest.mark.skipif(
    os.geteuid() == 0 if hasattr(os, "geteuid") else True, reason="root writes anyway"
)
def test_a_root_that_cant_be_written_is_kept_under_a_hash_of_its_path(tmp_path):
    root = _root(tmp_path)
    os.chmod(root, 0o555)
    try:
        found = roots.find_index(root, str(tmp_path / "roots"), FakeClock())
    finally:
        os.chmod(root, 0o755)
    assert found.key == roots.path_key(root) and not found.writable
    assert not os.path.exists(os.path.join(root, ".musikata"))


def test_indexes_not_opened_for_180_days_are_removed_and_the_log_says_so(tmp_path, caplog):
    base, clock_ = str(tmp_path / "roots"), FakeClock()
    old = roots.find_index(_root(tmp_path, "Old"), base, clock_)
    clock_.advance(days=100)
    recent = roots.find_index(_root(tmp_path, "Recent"), base, clock_)
    clock_.advance(days=81)
    caplog.set_level("INFO")
    assert roots.remove_stale(base, clock_, keep=recent.key) == [old.key]
    assert not os.path.exists(old.folder) and os.path.exists(recent.folder)
    assert old.key in caplog.text
    assert roots.remove_stale(str(tmp_path / "none"), clock_) == []


def test_a_stale_roots_caches_go_with_its_index(tmp_path):
    """A2.9: the index and caches of a root not opened for 180 days; its cover thumbnails and
    mosaics are under its index's key in the caches (R1.5)."""
    base, caches, clock_ = str(tmp_path / "roots"), str(tmp_path / "cache"), FakeClock()
    old = roots.find_index(_root(tmp_path, "Old"), base, clock_)
    clock_.advance(days=181)
    recent = roots.find_index(_root(tmp_path, "Recent"), base, clock_)
    for key in (old.key, recent.key):
        os.makedirs(os.path.join(caches, key, "covers"))
        open(os.path.join(caches, key, "covers", "t-256.jpg"), "wb").close()
    assert roots.remove_stale(base, clock_, keep=recent.key, caches=caches) == [old.key]
    assert not os.path.exists(os.path.join(caches, old.key))
    assert os.path.exists(os.path.join(caches, recent.key, "covers", "t-256.jpg"))


def test_stale_is_strictly_past_180_days():
    now = datetime(2026, 11, 25, tzinfo=UTC)
    opened = {"a": now - timedelta(days=180), "b": now - timedelta(days=181)}
    assert roots.stale(opened, now) == ["b"]


def test_the_system_clock_is_utc_and_monotonic():
    c = clock.SystemClock()
    assert c.now().tzinfo is not None and c.monotonic() <= c.monotonic()


def test_a_root_that_isnt_there_finds_the_index_that_last_opened_it_touching_nothing(tmp_path):
    base, music = str(tmp_path / "roots"), tmp_path / "Music"
    music.mkdir()
    first = roots.find_index(str(music), base, FakeClock())
    later = FakeClock(datetime(2026, 11, 26, tzinfo=UTC))
    copy = tmp_path / "copy"
    copy.mkdir()
    other = roots.find_index(str(copy), base, later)  # another root, opened later
    shutil.rmtree(music)  # its drive unplugged (R2.10)
    found = roots.recorded(str(music), base)
    assert found == roots.Found(first.folder, first.key, False) and found.key != other.key
    assert not music.exists()  # nothing made where the root was
    assert roots.recorded(str(tmp_path / "Never"), base) is None
    assert roots.recorded(str(music), str(tmp_path / "no-roots")) is None


def test_of_two_indexes_that_opened_one_path_the_last_opened_is_found(tmp_path):
    base = tmp_path / "roots"
    for name, when in (("old", "2026-01-01T00:00:00+00:00"), ("new", "2026-06-01T00:00:00+00:00"),
                       ("odd", None)):  # fmt: skip
        (base / name).mkdir(parents=True)
        record = {"format": 1, "path": os.path.realpath(str(tmp_path / "Music"))}
        if when:
            record["opened"] = when
        (base / name / "index.json").write_text(json.dumps(record))
    assert roots.recorded(str(tmp_path / "Music"), str(base)).key == "new"


# ---------- an empty root taking the library id pairing gives it (R20.11, A2.9, A2.10)

NEW = "7a1c0e1e-1111-4a4a-8888-000000000000"


def opened(tmp_path):
    root, base, caches = tmp_path / "music", tmp_path / "roots", tmp_path / "cache"
    root.mkdir()
    found = roots.find_index(str(root), str(base), FakeClock())
    (base / found.key / "musikata.db").write_text("index")
    (caches / found.key).mkdir(parents=True)
    meta = root / ".musikata" / "root.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "later": 1}))
    return root, base, caches, found.key


def test_an_empty_root_takes_the_id_and_its_open_index_stays_for_the_sweep(tmp_path):
    """R20.11, A2.9: root.json takes the id, its other fields kept; the index and caches the app
    has open stay where they are (moved under it, the open index failed its next write: the
    review of S3, finding 12), and the root opened again under the new id gets one of its own."""
    root, base, caches, old = opened(tmp_path)
    assert roots.adopt(str(root), NEW, str(base), lambda: True)
    meta = json.loads((root / ".musikata" / "root.json").read_text())
    assert meta == {"format": 1, "id": NEW, "later": 1}  # its other fields kept
    assert (base / old / "musikata.db").read_text() == "index" and (caches / old).is_dir()
    again = roots.find_index(str(root), str(base), FakeClock())
    assert again.key == NEW and again.folder == str(base / NEW)
    assert not (base / NEW / "musikata.db").exists()  # a new index, made as the root opens


def test_a_root_json_of_a_later_version_isnt_rewritten(tmp_path):
    """A2.10: a later version's root.json may mean more than this one knows: refused."""
    root, base, caches, old = opened(tmp_path)
    meta = root / ".musikata" / "root.json"
    meta.write_text(json.dumps({"format": 2, "id": old, "future": {"x": 1}}))
    before = meta.read_text()
    assert not roots.adopt(str(root), NEW, str(base), lambda: True)
    assert meta.read_text() == before


def test_root_json_is_written_through_a_temporary_file_of_its_own_and_flushed(
    tmp_path, monkeypatch
):
    """A2.8 (the review of S3, finding 12): a fixed temporary name was followed if something was
    put there; the file wasn't flushed to the disk before it was moved over."""
    root, base, caches, old = opened(tmp_path)
    meta = root / ".musikata" / "root.json"
    trap = tmp_path / "elsewhere"
    (root / ".musikata" / "root.json.tmp").symlink_to(trap)  # the old fixed name
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd)))
    assert roots.adopt(str(root), NEW, str(base), lambda: True)
    assert json.loads(meta.read_text())["id"] == NEW and synced and not trap.exists()
    assert [n for n in os.listdir(root / ".musikata") if n.endswith(".tmp")] == ["root.json.tmp"]


def test_a_root_not_empty_at_that_moment_is_refused_and_nothing_written(tmp_path):
    root, base, caches, old = opened(tmp_path)
    before = (root / ".musikata" / "root.json").read_text()
    assert not roots.adopt(str(root), NEW, str(base), lambda: False)
    assert (root / ".musikata" / "root.json").read_text() == before
    assert (base / old).is_dir() and not (base / NEW).exists()


def test_a_root_holding_the_id_already_is_left_as_it_is(tmp_path):
    root, base, caches, old = opened(tmp_path)
    asked = []
    assert roots.adopt(str(root), old, str(base), lambda: asked.append(1) or True)
    assert asked == []


def test_a_library_another_root_here_holds_isnt_taken_and_nothing_written(tmp_path, caplog):
    """A2.9, R20.11: the empty root would be that library's second copy on this computer, whose
    index A2.9 keys by its path: refused, nothing written (the review of S3, finding 4)."""
    root, base, caches, old = opened(tmp_path)
    other = tmp_path / "other"
    (other / ".musikata").mkdir(parents=True)
    (other / ".musikata" / "root.json").write_text(json.dumps({"format": 1, "id": NEW}))
    assert roots.find_index(str(other), str(base), FakeClock()).key == NEW
    before = (root / ".musikata" / "root.json").read_text()
    asked = []
    caplog.set_level("INFO")
    assert roots.held_elsewhere(str(root), NEW, str(base)) == os.path.realpath(other)
    assert roots.held_elsewhere(str(other), NEW, str(base)) is None  # itself
    assert not roots.adopt(str(root), NEW, str(base), lambda: asked.append(1) or True)
    assert (root / ".musikata" / "root.json").read_text() == before and asked == []
    assert (base / old).is_dir() and "holds that library already" in caplog.text
    shutil.rmtree(other)  # that root gone: its index is a long-gone root's, left to the sweep
    assert roots.held_elsewhere(str(root), NEW, str(base)) is None


def test_a_root_json_that_cant_be_written_refuses_the_id(tmp_path, monkeypatch):
    root, base, caches, old = opened(tmp_path)
    monkeypatch.setattr(roots, "_write_json", lambda path, data, why: False)
    assert not roots.adopt(str(root), NEW, str(base), lambda: True)
    assert (base / old).is_dir()


def test_a_root_with_no_id_of_its_own_takes_one(tmp_path):
    root, base = tmp_path / "music", tmp_path / "roots"
    root.mkdir()
    (base / roots.path_key(str(root))).mkdir(parents=True)
    assert roots.adopt(str(root), NEW, str(base), lambda: True)
    assert roots.root_id(str(root)) == NEW and (base / roots.path_key(str(root))).is_dir()


def test_root_json_with_no_free_temporary_name_or_a_failed_move_is_left_as_it_was(
    tmp_path, monkeypatch
):
    root, base, caches, old = opened(tmp_path)
    meta = root / ".musikata" / "root.json"
    before = meta.read_text()
    monkeypatch.setattr(roots.secrets, "token_hex", lambda n: "same")
    (root / ".musikata" / ".root.json.same.tmp").write_text("taken")
    assert not roots.adopt(str(root), NEW, str(base), lambda: True)
    (root / ".musikata" / ".root.json.same.tmp").unlink()
    real = os.replace
    monkeypatch.setattr(
        os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "no"))
    )
    assert not roots.adopt(str(root), NEW, str(base), lambda: True)
    monkeypatch.setattr(os, "replace", real)
    assert meta.read_text() == before
    assert not [n for n in os.listdir(root / ".musikata") if n.endswith(".tmp")]
