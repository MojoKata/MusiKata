"""The index (src/musikata_core/db.py; A2.1, A1.3): its migrations, one writer thread whose jobs
are each one transaction, and a reading connection per thread.

Why: an index left half-migrated, or a write that fails halfway and keeps its first half, would
make the index say something the files don't (A1.4); and an index a newer MusiKata made must be
rebuilt, not written by an older one."""

import sqlite3
import threading
import weakref

import pytest

from musikata_core import db


def test_a_new_index_is_migrated_to_the_last_version(tmp_path):
    index = db.Index(str(tmp_path / "musikata.db"))
    c = index.read()
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    cols = {r[1] for r in c.execute("PRAGMA table_info(song)")}
    assert set(db.FIELDS) <= cols and {"path", "audio_hash", "error"} <= cols
    index.close()


def test_an_index_a_newer_musikata_made_is_refused(tmp_path):
    path = str(tmp_path / "musikata.db")
    c = sqlite3.connect(path)
    c.execute(f"PRAGMA user_version = {len(db.MIGRATIONS) + 1}")
    c.close()
    with pytest.raises(db.NewerIndexError):
        db.Index(path)


def test_a_failed_migration_leaves_the_index_as_it_was(tmp_path, monkeypatch):
    def broken(c):
        c.execute("CREATE TABLE half (x)")
        raise RuntimeError("halfway")

    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS, broken])
    c = db.connect(str(tmp_path / "musikata.db"))
    with pytest.raises(RuntimeError):
        db.migrate(c)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) - 1
    assert not c.execute("SELECT name FROM sqlite_master WHERE name = 'half'").fetchall()


def test_a_migration_does_what_it_did_when_it_was_released(tmp_path, monkeypatch):
    """A migration is SQL of its own, so a field added to today's code later (a migration of its
    own) changes nothing an older migration makes."""
    monkeypatch.setattr(db, "FIELDS", (*db.FIELDS, "bpm"))
    c = db.connect(str(tmp_path / "musikata.db"))
    db.MIGRATIONS[0](c)
    cols = [r[1] for r in c.execute("PRAGMA table_info(song)")]
    assert "bpm" not in cols and cols[11:] == list(db.FIELDS[:-1])
    c.close()


def test_a_write_is_one_transaction_kept_whole_or_not_at_all(tmp_path):
    index = db.Index(str(tmp_path / "musikata.db"))

    def add(c, path):
        c.execute("INSERT INTO song (path, size, mtime_ns) VALUES (?, 1, 1)", (path,))

    def add_then_fail(c):
        add(c, "b.mp3")
        raise ValueError("no")

    index.write(lambda c: add(c, "a.mp3")).result()
    with pytest.raises(ValueError):
        index.write(add_then_fail).result()
    assert [r[0] for r in index.read().execute("SELECT path FROM song")] == ["a.mp3"]
    index.close()


def test_a_failed_write_and_what_it_holds_go_once_let_go_without_a_collection(tmp_path):
    """A1.3: the writer's frame, which a failed job's traceback holds, lets go of the job's
    future, which would otherwise keep itself, and what the job and its callbacks refer to (a
    window's Library), in a cycle that only a garbage collection, on any thread, would free."""
    index = db.Index(str(tmp_path / "musikata.db"))
    held = threading.Event()  # what a job refers to

    def fail(c, held=held):
        raise ValueError("no")

    done = index.write(fail)
    done.add_done_callback(lambda f, held=held: None)
    assert isinstance(done.exception(), ValueError)
    index.close()
    gone = weakref.ref(held)
    del held, done, fail
    assert gone() is None


def test_each_thread_reads_through_a_connection_of_its_own(tmp_path):
    index = db.Index(str(tmp_path / "musikata.db"))
    mine = index.read()
    theirs = []
    t = threading.Thread(target=lambda: theirs.append(index.read()))
    t.start()
    t.join()
    assert mine is index.read() and theirs[0] is not mine
    index.close()


def test_closing_the_index_closes_every_threads_reading_connection(tmp_path):
    """QML's image threads read covers through the index (covers.py) and outlive no index: each
    one's connection is closed with it, not left open until the thread ends."""
    index = db.Index(str(tmp_path / "musikata.db"))
    opened, go_on = [], threading.Event()

    def reader():
        opened.append(index.read())
        go_on.wait()

    threads = [threading.Thread(target=reader, daemon=True) for _ in range(3)]
    for t in threads:
        t.start()
    try:
        while len(opened) < 3:
            threading.Event().wait(0.001)
        opened.append(index.read())
        index.close()
        for c in opened:
            with pytest.raises(sqlite3.ProgrammingError):
                c.execute("SELECT 1")
    finally:
        go_on.set()
        for t in threads:
            t.join()


def test_a_thread_that_ends_lets_go_of_its_reading_connection(tmp_path):
    index = db.Index(str(tmp_path / "musikata.db"))
    opened = []
    for _ in range(3):
        t = threading.Thread(target=lambda: opened.append(index.read()))
        t.start()
        t.join()
    for c in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")
    index.close()


def test_an_index_of_slice_2_gains_albums_and_artists_and_its_songs_are_read_again(tmp_path):
    """Version 2 (R2.5, R2.13): albums and artists are worked out from the tags by the scan, so
    the migration marks every song changed and the next scan reads them all."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    db.MIGRATIONS[0](c)
    c.execute("PRAGMA user_version = 1")
    c.execute("INSERT INTO song (path, size, mtime_ns, album) VALUES ('a.flac', 10, 5, 'X')")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT path, size, mtime_ns, album_id FROM song").fetchall() == [
        ("a.flac", 10, -1, None)
    ]
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"album", "artist"} <= tables
    c.close()


def test_an_index_of_slice_4_gains_the_change_history_and_reads_nothing_again(tmp_path):
    """Version 6 (A2.1's change and change_file, R4.9): filled from the root's history folder
    (history.refresh), so no song is read again; an entry gone takes its files with it."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    for step in db.MIGRATIONS[:5]:
        step(c)
    c.execute("PRAGMA user_version = 5")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 10, 5)")
    db.MIGRATIONS[5](c)  # version 6 alone: a later one may read the songs again (version 8)
    assert c.execute("SELECT mtime_ns FROM song").fetchall() == [(5,)]
    c.execute(
        "INSERT INTO change (name, time, computer, action, description) VALUES"
        " ('n.json', '2026-11-25T20:45:12+00:00', 'b2c4', 'edit-tags', '')"
    )
    c.execute("INSERT INTO change_file VALUES (1, 0, 'a.flac', NULL, 'title', NULL)")
    c.execute("DELETE FROM change")
    assert c.execute("SELECT COUNT(*) FROM change_file").fetchone()[0] == 0
    c.close()


def test_an_index_of_slice_5_gains_needs_attentions_columns_and_its_songs_are_read_again(tmp_path):
    """Version 8 (A2.6, R2.8): the names' keys and the covers' sizes are worked out from the files
    by the scan, so every song is read again; the dismissals come from ignored.json."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    for step in db.MIGRATIONS[:7]:
        step(c)
    c.execute("PRAGMA user_version = 7")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 10, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT mtime_ns, artist_nk, cover_key, cue FROM song").fetchall() == [
        (-1, None, None, None)
    ]
    columns = {r[1] for r in c.execute("PRAGMA table_info(album)")}
    assert {"differs", "cover_width", "folder_image_width"} <= columns
    assert c.execute("SELECT COUNT(*) FROM ignored").fetchone() == (0,)
    c.close()


def test_an_index_of_slice_6_gains_the_copies_key_and_its_songs_are_read_again(tmp_path):
    """Version 9 (A2.6, R2.12): the normalised pair of artist and title is worked out from the
    tags by the scan, so every song is read again; it is indexed with the length."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    for step in db.MIGRATIONS[:8]:
        step(c)
    c.execute("PRAGMA user_version = 8")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 10, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT mtime_ns, copy_key FROM song").fetchall() == [(-1, None)]
    plan = c.execute(
        "EXPLAIN QUERY PLAN SELECT id FROM song WHERE copy_key = 'x' ORDER BY length"
    ).fetchall()
    assert any("song_copy_key" in str(row) for row in plan)
    c.close()


def test_an_index_of_slice_6_4_gains_the_text_encodings_and_its_songs_are_read_again(tmp_path):
    """Version 10 (A2.6, A3.6, R4.10): the fields held as Latin-1 and the encoding that reads them
    better are worked out as each file is read, so every song is read again; the songs flagged
    are found through an index of their own."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    for step in db.MIGRATIONS[:9]:
        step(c)
    c.execute("PRAGMA user_version = 9")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.mp3', 10, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT mtime_ns, latin1, encoding FROM song").fetchall() == [(-1, None, None)]
    plan = c.execute(
        "EXPLAIN QUERY PLAN SELECT id FROM song WHERE encoding IS NOT NULL ORDER BY path"
    ).fetchall()
    assert any("song_encoding" in str(row) for row in plan)
    c.close()


def test_an_index_of_slice_6_gains_tags_match_path_and_its_songs_are_read_again(tmp_path):
    """Version 11 (R3.9, A2.6, A2.7): each song's path-match state and how it differs, each
    folder's worst state beneath it, and the user's own patterns; the states are worked out from
    the tags and paths, so every song is read again, and Needs attention's group is found
    through an index of its own."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    for step in db.MIGRATIONS[:10]:
        step(c)
    c.execute("PRAGMA user_version = 10")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.mp3', 10, 5)")
    c.execute("INSERT INTO folder (path, name, name_key, fold) VALUES ('', '', '', '')")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT mtime_ns, path_state, path_diff FROM song").fetchall() == [
        (-1, None, None)
    ]
    assert c.execute("SELECT path_state, path_fix FROM folder").fetchall() == [(None, 0)]
    assert c.execute("SELECT * FROM user_pattern").fetchall() == []
    plan = c.execute(
        "EXPLAIN QUERY PLAN SELECT id FROM song WHERE path_diff IS NOT NULL ORDER BY folder"
    ).fetchall()
    assert any("song_path_diff" in str(row) for row in plan)
    c.close()


@pytest.mark.slow
def test_an_index_of_slice_7_1_gains_the_playlists_and_reads_nothing_again(tmp_path):
    """Version 12 (R8, A2.1): the playlist and playlist_entry tables, filled by the next scan, so
    no song is read again; an entry is found by its playlist in order, and by the path it
    resolves to (a song's, R8.7), each through an index of its own; a playlist's entries go with
    it."""
    path = str(tmp_path / "musikata.db")
    c = db.connect(path)
    for step in db.MIGRATIONS[:11]:
        step(c)
    c.execute("PRAGMA user_version = 11")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.mp3', 10, 5)")
    db.MIGRATIONS[11](c)  # version 12 alone: a later one reads the songs again (version 15)
    assert c.execute("SELECT mtime_ns FROM song").fetchall() == [(5,)]
    c.execute(
        "INSERT INTO playlist (path, name, name_key, kind, size, mtime_ns, encoding)"
        " VALUES ('Playlists/A.m3u8', 'A', 'a', 'm3u8', 1, 1, 'utf-8')"
    )
    c.execute(
        "INSERT INTO playlist_entry (playlist_id, position, written, path) VALUES (1, 0,"
        " '../a.mp3', 'a.mp3')"
    )
    for sql, index in (
        ("SELECT id FROM playlist_entry WHERE playlist_id = 1 ORDER BY position",
         "playlist_entry_order"),
        ("SELECT id FROM playlist_entry WHERE path = 'a.mp3'", "playlist_entry_path"),
        ("SELECT id FROM playlist ORDER BY name_key, path", "playlist_order"),
    ):  # fmt: skip
        plan = c.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
        assert any(index in str(row) for row in plan), (sql, plan)
    c.execute("DELETE FROM playlist")
    assert c.execute("SELECT COUNT(*) FROM playlist_entry").fetchone() == (0,)
    c.close()


def test_an_index_of_slice_7_3_gains_when_each_song_was_added_from_its_files_time(tmp_path):
    """Version 13 (R8.9, A2.1): `song.added`, a song there already given its file's modification
    time, the nearest the index knows; one whose time isn't known yet (to be read again) gets its
    file's when it is read (scanner.write_batch), so no song is read again for it; a smart
    playlist's "added in the last N days" found through its index."""
    from musikata_core import scanner
    from musikata_core.tags import AudioInfo, Tags

    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:12]:
        step(c)
    c.execute("PRAGMA user_version = 12")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 1, 1700000000000000000)")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('b.flac', 1, -1)")
    db.MIGRATIONS[12](c)  # version 13 alone: a later one reads the songs again (version 15)
    assert c.execute("SELECT path, mtime_ns, added FROM song ORDER BY path").fetchall() == [
        ("a.flac", 1700000000000000000, 1_700_000_000.0), ("b.flac", -1, None)
    ]  # fmt: skip
    for step in db.MIGRATIONS[14:]:  # the song table as write_batch writes it
        step(c)
    info = AudioInfo("flac", 1.0, 900, 44100, 2)
    read = scanner.Read(scanner.Seen("b.flac", 1, 1_600_000_000 * 10**9), Tags(), info, "h")
    c.execute("BEGIN")
    scanner.write_batch(c, [read], {}, added=1_800_000_000.0)
    c.execute("COMMIT")
    assert c.execute("SELECT added FROM song WHERE path = 'b.flac'").fetchone() == (1.6e9,)
    plan = c.execute("EXPLAIN QUERY PLAN SELECT id FROM song WHERE added >= 5").fetchall()
    assert any("song_added" in str(row) for row in plan), plan
    c.close()


def test_an_index_of_slice_8_2_gains_each_songs_bit_depth_and_its_songs_are_read_again(tmp_path):
    """Version 15 (R11.4.1): `song.bits`, the bit depth Now Playing's chips show, filled as each
    song is read again by the next scan; a lossy song's is null."""
    from musikata_core import scanner
    from musikata_core.tags import AudioInfo, Tags

    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:14]:
        step(c)
    c.execute("PRAGMA user_version = 14")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 1, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT mtime_ns, bits FROM song").fetchall() == [(-1, None)]
    c.execute("BEGIN")
    lossless, lossy = (
        AudioInfo("flac", 1.0, 900, 44100, 2, 24),
        AudioInfo("mp3", 1.0, 320, 44100, 2),
    )
    scanner.write_batch(c, [
        scanner.Read(scanner.Seen("a.flac", 1, 7), Tags(), lossless, "h"),
        scanner.Read(scanner.Seen("b.mp3", 1, 7), Tags(), lossy, "i"),
    ], {})  # fmt: skip
    c.execute("COMMIT")
    assert c.execute("SELECT path, bits FROM song ORDER BY path").fetchall() == [
        ("a.flac", 24), ("b.mp3", None)
    ]  # fmt: skip
    c.close()


@pytest.mark.slow
def test_an_index_of_slice_8_gains_whether_each_folder_groups_albums_and_is_read_again(tmp_path):
    """Version 16 (R3.9): `folder.grouping`, whether each folder groups albums, NULL until the
    next scan works it out; R3.9's states are worked out again as every song is read again."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:15]:
        step(c)
    c.execute("PRAGMA user_version = 15")
    c.execute("INSERT INTO song (path, size, mtime_ns, path_state) VALUES ('a.flac', 1, 5, 1)")
    c.execute("INSERT INTO folder (path, name, name_key, fold) VALUES ('', '', '', '')")
    assert db.migrate(c) == len(db.MIGRATIONS) >= 22
    assert c.execute("SELECT mtime_ns, path_state FROM song").fetchall() == [(-1, 1)]
    assert c.execute("SELECT grouping FROM folder").fetchall() == [(None,)]
    c.close()


@pytest.mark.slow
def test_an_index_of_slice_9_gains_r2_13s_articles_and_no_key_changes(tmp_path):
    """Version 17 (R2.13, R13.3): the articles the sort keys skip, The, A and An until the root's
    settings say others (albums.set_articles); nothing is read again."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:16]:
        step(c)
    c.execute("PRAGMA user_version = 16")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 1, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS) >= 22
    assert c.execute("SELECT text FROM article ORDER BY position").fetchall() == [
        ("The",), ("A",), ("An",)]  # fmt: skip
    assert c.execute("SELECT mtime_ns FROM song").fetchall() == [(5,)]
    c.close()


def test_an_index_of_slice_9_gains_the_lookup_cache_and_nothing_is_read_again(tmp_path):
    """Version 18 (A2.1's lookup, A7.7): the lookup cache, empty; nothing is read again."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:17]:
        step(c)
    c.execute("PRAGMA user_version = 17")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 1, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS) >= 22
    assert c.execute("SELECT count(*) FROM lookup").fetchone() == (0,)
    columns = [r[1] for r in c.execute("PRAGMA table_info(lookup)")]
    assert columns == ["request", "fetched", "body", "file", "size"]
    assert c.execute("SELECT mtime_ns FROM song").fetchall() == [(5,)]
    c.close()


@pytest.mark.slow
def test_an_index_of_slice_10_gains_why_a_file_couldnt_be_read_and_nothing_is_read_again(
    tmp_path,
):
    """Version 19 (R2.8): a failed read's cause in words beside its exact error, empty until
    the next scan, which reads every file that failed again (R2.3)."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:18]:
        step(c)
    c.execute("PRAGMA user_version = 18")
    c.execute("INSERT INTO song (path, size, mtime_ns, error) VALUES ('a.flac', 1, 5, 'denied')")
    assert db.migrate(c) == len(db.MIGRATIONS) >= 22
    assert c.execute("SELECT mtime_ns, error, error_cause FROM song").fetchall() == [
        (5, "denied", None)
    ]
    c.close()


def test_an_index_of_slice_10_gains_the_kind_each_files_first_bytes_say_and_nothing_is_read_again(
    tmp_path,
):
    """Version 20 (R2.3, R2.8's Wrong extension): the kind each song's first bytes say, NULL for
    every song the index had, which is looked at once in the background (scanner.check_heads)
    through the partial index of those not looked at; nothing is read again."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:19]:
        step(c)
    c.execute("PRAGMA user_version = 19")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 1, 5)")
    assert db.migrate(c) == len(db.MIGRATIONS) >= 22
    assert c.execute("SELECT mtime_ns, head_kind FROM song").fetchall() == [(5, None)]
    plan = " ".join(
        str(r)
        for r in c.execute(
            "EXPLAIN QUERY PLAN SELECT id, path FROM song WHERE head_kind IS NULL ORDER BY id"
        )
    )
    assert "song_unchecked" in plan
    c.close()


def test_an_index_of_sync_gains_every_files_hash_and_each_songs_fingerprint_reading_nothing_again(
    tmp_path,
):
    """Version 21 (R20.15, A8.12): each song's non-sound fingerprint, NULL for every song the
    index had, worked out by the next scan (scanner.fingerprint) through the partial index of
    those lacking one that read; and the files that aren't songs, none until the next scan hashes
    them; nothing is read again."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:20]:
        step(c)
    c.execute("PRAGMA user_version = 20")
    c.execute("INSERT INTO song (path, size, mtime_ns) VALUES ('a.flac', 1, 5)")
    db.MIGRATIONS[20](c)
    c.execute("PRAGMA user_version = 21")
    assert c.execute("SELECT mtime_ns, nonsound FROM song").fetchall() == [(5, None)]
    assert c.execute("SELECT count(*) FROM file").fetchone() == (0,)
    columns = [r[1] for r in c.execute("PRAGMA table_info(file)")]
    assert columns == ["path", "size", "mtime_ns", "sha256"]
    plan = " ".join(
        str(r)
        for r in c.execute(
            "EXPLAIN QUERY PLAN SELECT path, kind FROM song WHERE nonsound IS NULL"
            " AND error IS NULL"
        )
    )
    assert "song_unfingerprinted" in plan
    c.execute("INSERT INTO file (path, size, mtime_ns) VALUES ('cover.jpg', 1, 5)")
    with pytest.raises(sqlite3.IntegrityError):  # one row a path
        c.execute("INSERT INTO file (path, size, mtime_ns) VALUES ('cover.jpg', 2, 6)")
    c.close()


def test_an_index_of_sync_keeps_its_scans_reads_and_works_each_fingerprint_out_again(tmp_path):
    """Version 22 (A8.12, decisions 1 and 2 of Dec 12): sync's scan's reads kept (`sync_read`,
    one row a path, none at first), and every song's fingerprint, worked out before it left
    MusiKata's fields out, NULL for the next scan to work out again."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:21]:
        step(c)
    c.execute("PRAGMA user_version = 21")
    c.execute("INSERT INTO song (path, size, mtime_ns, nonsound) VALUES ('a.flac', 1, 5, 'x')")
    assert db.migrate(c) == len(db.MIGRATIONS) >= 22
    assert c.execute("SELECT mtime_ns, nonsound FROM song").fetchall() == [(5, None)]
    assert c.execute("SELECT count(*) FROM sync_read").fetchone() == (0,)
    columns = [r[1] for r in c.execute("PRAGMA table_info(sync_read)")]
    assert columns == ["path", "size", "mtime_ns", "row"]
    c.execute("INSERT INTO sync_read VALUES ('a.flac', 1, 5, '{}')")
    with pytest.raises(sqlite3.IntegrityError):  # one row a path
        c.execute("INSERT INTO sync_read VALUES ('a.flac', 2, 6, '{}')")
    c.close()


def test_an_index_keeps_a_received_batchs_senders_reading_its_received_entries_again(tmp_path):
    """Version 23 (R20.16, A8.19): `change.senders`, NULL for every entry the index had; its
    received entries taken out, so the history folder's are read again with their senders, and
    no other entry is."""
    c = db.connect(str(tmp_path / "musikata.db"))
    for step in db.MIGRATIONS[:22]:
        step(c)
    c.execute("PRAGMA user_version = 22")
    for name, action in (("a", "edit-tags"), ("b", "received"), ("c", "found")):
        c.execute(
            "INSERT INTO change (name, time, computer, action, description)"
            " VALUES (?, '2026-12-01T00:00:00+00:00', 'me', ?, '')",
            (name, action),
        )
    c.execute("INSERT INTO change_file (change_id, position, path, fields)"
              " SELECT id, 0, 'x.flac', '' FROM change WHERE name = 'b'")  # fmt: skip
    assert db.migrate(c) == len(db.MIGRATIONS) >= 23
    assert c.execute("SELECT name, senders FROM change ORDER BY name").fetchall() == [
        ("a", None), ("c", None)]  # fmt: skip
    assert c.execute("SELECT count(*) FROM change_file").fetchone() == (0,)
    c.close()
