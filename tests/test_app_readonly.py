"""A music root whose `.musikata` can't be written is read-only (R1.5.2, R4.9): the app knows at
start (app.root_writable) and when a save is refused for want of its change history's entry;
every action that would change the root's files is disabled, saying "Music root is readonly",
through the bridges' notes the QML binds to (Library.writeNote, Ratings.rateNote,
Playlists.editNote, ChangeHistory.undoNote, Lyrics.editLater), whatever the history's setting;
what doesn't write into the root stays on.

Why: a change whose Undo can't be kept is a change the user can't take back. Disabling them in
one place, the bridge, keeps every view from deciding it again, and the tests read what the views
bind to, never a Popup (testing.md)."""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
import tree
from fakes import FakeClock, wav
from PySide6.QtCore import QUrl
from waits import WAIT

from musikata import app, preferences, smart
from musikata.history import READ_ONLY, ChangeHistory
from musikata.ratings import Ratings
from musikata_core import db, history, ratings, scanner, settings, tags
from musikata_core.tags import Failed, Job, Outcome

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import demo_library as demo  # noqa: E402

ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def music_of(tmp_path, history_on=True):
    """A root of an album of two WAVs, its settings turning the history off when asked."""
    music = tmp_path / "Music"
    for n, title in ((1, "Tidewater"), (2, "Undertow")):
        path = music / "Lumen Drift" / "Glass Harbor" / f"0{n}.wav"
        wav(path, n, title)
        tags.save(str(path), {"album": "Glass Harbor", "artist": "Lumen Drift", "track": n},
                  audio_hash=scanner.audio_hash)  # fmt: skip
    if not history_on:
        (music / ".musikata").mkdir()
        (music / ".musikata" / "settings.json").write_text(
            json.dumps({"format": 1, "tags": {"history": False}})
        )
    return music


def opened(music, tmp_path, qtbot):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(music), env, FakeClock(NOW), lambda: ThreadPoolExecutor(1))
    s.library.rescan()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT * 3)
    s.window.show()
    return s


def contents(paths):
    out = []
    for p in paths:
        with open(p, "rb") as f:
            out.append(f.read())
    return out


def shown(s, name):
    return tree.one(s.window.contentItem(), name)


@pytest.mark.slow
@pytest.mark.parametrize("history_on", [True, False])
def test_a_root_that_cant_keep_its_history_disables_what_would_change_its_files(
    tmp_path, qapp, qtbot, qtlog, monkeypatch, history_on
):
    """R1.5.2: known at start, whatever the history's setting (R13.3): the actions that would
    change the root's files wait, each saying "Music root is readonly", through the bridges'
    notes; playing, the queue and the equalizer stay on; Settings says the music is off too."""
    monkeypatch.setattr(app, "root_writable", lambda root: False)
    s = opened(music_of(tmp_path, history_on), tmp_path, qtbot)
    try:
        lib = s.library
        assert lib.property("readOnly") and lib.property("writeNote") == READ_ONLY
        assert READ_ONLY == "Music root is readonly"
        assert s.ratings.property("rateNote") == READ_ONLY  # ratings go into the files (R10.3)
        assert s.playlists.property("editNote") == READ_ONLY  # its playlists folder is under it
        assert s.changes.property("undoNote") == READ_ONLY
        assert s.lyrics.property("editLater") == READ_ONLY
        assert "changes to its music are off too" in s.prefs.property("locked")
        (album,) = [a for (a,) in s.index.read().execute("SELECT id FROM album")]
        lib.openAlbum(album)
        qtbot.waitUntil(lambda: lib.property("view") == "album", timeout=WAIT)
        for name in ("editAlbum", "albumArt"):
            assert shown(s, name).property("later") == READ_ONLY, name
        assert shown(s, "play").property("later") == ""  # playing stays on
        # a rating asked for says why and changes nothing
        song = s.index.read().execute("SELECT id FROM song ORDER BY path").fetchone()[0]
        s.ratings.rate([song], 4)
        assert s.changes.property("message")["text"] == READ_ONLY
        # a playlist made, or a smart one, says why too (its folder is under the root)
        s.playlists.create()
        assert s.changes.property("message")["text"] == READ_ONLY
        s.changes.dismiss()
        s.smart.openNew()
        assert s.changes.property("message")["text"] == READ_ONLY and not s.smart.property("opened")
        # an undo, which changes files as a save does, waits too
        s.changes.undo(f"20261128T120000000Z-{ME}.json")
        assert s.changes.property("message")["text"] == READ_ONLY
        assert not os.path.exists(history.folder_of(str(tmp_path / "Music")))
        lib.show("songs")  # its rows' stars, its menus and its selection bar bind to the notes
        qtbot.waitUntil(lambda: lib.property("songs").rowCount() == 2, timeout=WAIT)
        stars = tree.named(s.window.contentItem(), "rowStars", visible=True)
        assert stars and all(x.property("later") == READ_ONLY for x in stars)
        assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    finally:
        s.close()


@pytest.mark.slow
def test_a_save_refused_for_want_of_its_entry_says_why_and_makes_the_root_read_only(
    tmp_path, qapp, qtbot
):
    """R4.9, R1.5.2: a save whose entry can't be written changes no file; the message says why
    (R6.7), and from then on the root is read-only."""
    music = music_of(tmp_path)
    s = opened(music, tmp_path, qtbot)
    try:
        assert not s.library.property("readOnly") and s.prefs.property("locked") == ""
        os.makedirs(os.path.dirname(history.folder_of(str(music))), exist_ok=True)
        with open(history.folder_of(str(music)), "w") as f:
            f.write("a file where the history's folder should be")
        paths = sorted(str(p) for p in music.rglob("*.wav"))
        before = contents(paths)
        s.edit.editAlbum(
            s.index.read().execute("SELECT id FROM album").fetchone()[0],
            s.library.property("album").property("songs"),
        )
        qtbot.waitUntil(lambda: s.edit.property("count") == 2, timeout=WAIT)
        s.edit.setText("genres", "Ambient")
        with qtbot.waitSignal(s.library.writableChanged, timeout=WAIT):
            s.edit.save()
        assert s.changes.property("message")["text"] == history.UNKEPT
        assert s.library.property("writeNote") == READ_ONLY
        assert contents(paths) == before
        # Settings says so at once, its root's rows unchanged from now on (R1.5.2)
        assert "changes to its music are off too" in s.prefs.property("locked")
    finally:
        s.close()


def files_of(music):
    """Every file under the root but its .musikata, by path, with its bytes."""
    out = {}
    for folder, dirs, names in os.walk(music):
        dirs[:] = [d for d in dirs if d != ".musikata"]
        for n in names:
            path = os.path.join(folder, n)
            with open(path, "rb") as f:
                out[os.path.relpath(path, music)] = f.read()
    return out


@pytest.mark.slow
def test_every_save_into_a_read_only_root_is_refused_by_the_batch_with_the_history_off(
    tmp_path, qapp, qtbot, monkeypatch
):
    """R1.5.2, R4.9: the disabling in the views is the UI over a rule the batch keeps. With the
    history off (R13.3) and the root read-only, each bridge's own save, called directly, is
    refused with the message of an entry that can't be written, and no file under the root
    changes: Edit tags, Infer from path, Organize files, Album art, Move to trash, Ignore this
    folder, a genre's rename and merge."""
    music = tmp_path / "Music"
    album = music / "Lumen Drift" / "Glass Harbor"
    for n, title in ((1, "Tidewater"), (2, "Undertow")):
        path = album / f"0{n} - {title}.wav"
        wav(path, n)
        tags.save(str(path), {"album": "Glass Harbor", "artist": "Lumen Drift", "track": n,
                              "genres": ["Electronica" if n == 1 else "Electronic"]},
                  audio_hash=scanner.audio_hash)  # fmt: skip
    (music / ".musikata").mkdir()
    (music / ".musikata" / "settings.json").write_text(
        json.dumps({"format": 1, "tags": {"history": False}})
    )
    image = tmp_path / "front.jpg"
    image.write_bytes(demo.cover_jpeg(3, 600))
    monkeypatch.setattr(app, "root_writable", lambda root: False)
    s = opened(music, tmp_path, qtbot)
    h = s.changes

    def refused(act, wait=lambda: True):
        qtbot.waitUntil(wait, timeout=WAIT)
        h.dismiss()
        act()
        qtbot.waitUntil(lambda: h.property("message").get("text") == history.UNKEPT,
                        timeout=WAIT)  # fmt: skip

    try:
        before = files_of(music)
        (album_id,) = s.index.read().execute("SELECT id FROM album").fetchone()
        songs = s.library.property("album").property("songs")
        s.library.openAlbum(album_id)
        qtbot.waitUntil(lambda: songs.rowCount() == 2, timeout=WAIT)
        e = s.edit
        e.editAlbum(album_id, songs)
        qtbot.waitUntil(lambda: e.property("count") == 2 and not e.property("loading"),
                        timeout=WAIT)  # fmt: skip
        e.setText("genres", "Ambient")
        refused(e.save)
        e.revert()
        e.hide()
        i = s.infer
        i.openAlbum(album_id)
        refused(i.save, lambda: i.property("opened") and not i.property("loading")
                and i.property("saveLater") == "")  # fmt: skip
        i.close()
        o = s.organize
        o.openAlbum(album_id)
        refused(o.run, lambda: o.property("opened") and not o.property("loading"))
        o.close()
        a = s.art
        a.openAlbum(album_id)
        qtbot.waitUntil(lambda: not a.property("loading"), timeout=WAIT)
        a.chooseFiles([QUrl.fromLocalFile(str(image)).toString()])
        refused(a.save, lambda: a.property("canSave"))
        a.cancel()
        g = s.genres
        g.rename("Electronica")
        qtbot.waitUntil(lambda: g.property("footer") != "Reading the songs…", timeout=WAIT)
        g.setOption("name", "Ambient")
        refused(g.save)
        g.close()
        g.mergeInto("Electronica")
        qtbot.waitUntil(lambda: g.property("footer") != "Reading the songs…", timeout=WAIT)
        refused(g.save)
        g.close()
        r = s.removing
        r.askAlbum(album_id)
        refused(lambda: r.answer(True), lambda: bool(r.property("question").get("title")))
        refused(lambda: r.ignoreFolder("Lumen Drift"))
        assert files_of(music) == before
        assert not (music / "Lumen Drift" / ".musikataignore").exists()
    finally:
        s.close()


# ---------- the bridges, without a window ----------


@pytest.fixture
def root(tmp_path):
    """A root of two WAVs scanned into an index: (root, index, ids)."""
    music = tmp_path / "Music"
    batch = []
    for n in (1, 2):
        path = music / f"0{n}.wav"
        wav(path, n, f"Song {n}")
        t, info = tags.read(str(path))
        st = os.stat(path)
        batch.append(scanner.Read(scanner.Seen(f"0{n}.wav", st.st_size, st.st_mtime_ns), t, info,
                                  scanner.audio_hash(str(path), "wav")))  # fmt: skip
    index = db.Index(str(tmp_path / "musikata.db"))
    index.write(lambda c: scanner.write_batch(c, batch, {})).result()
    ids = [i for (i,) in index.read().execute("SELECT id FROM song ORDER BY path")]
    yield str(music), index, ids
    index.close()


def changes_of(music, index, tags_settings=None):
    return ChangeHistory(music, index, FakeClock(NOW), lambda: ME, ME, "Laptop",
                         tags_settings or settings.RootTags(), executor=ThreadPoolExecutor(1),
                         watching=False, message_ms=60_000)  # fmt: skip


def test_ratings_kept_beside_the_files_stay_on_and_go_into_the_index_only(root, qapp, qtbot):
    """R1.5.2: ratings kept beside the files (R10.3's setting off) don't change the root's
    files: rating stays on, kept in this computer's index only, with no entry, as none could be
    kept."""
    music, index, ids = root
    beside = settings.RootTags(write_ratings=False)
    h = changes_of(music, index, beside)
    w = ratings.Writing(music, index, _file_writer(), False, FakeClock(NOW))
    r = Ratings(music, index, w, h, FakeClock(NOW), executor=ThreadPoolExecutor(1),
                watching=False, read_only=lambda: True)  # fmt: skip
    try:
        assert r.property("rateNote") == ""
        with qtbot.waitSignal(h.messageChanged, timeout=WAIT):
            r.rate(ids, 4)
        assert h.property("message") == {"text": "2 songs rated 4 stars", "undo": ""}
        assert [x for (x,) in index.read().execute("SELECT rating FROM song")] == [4, 4]
        assert not os.path.exists(history.folder_of(music))
    finally:
        r.close()
        h.close()


def _file_writer():
    return lambda job: tags.save(job.path, job.changes, audio_hash=scanner.audio_hash)


def test_a_refused_save_tells_the_root_and_the_message_says_why(root, qapp):
    """R4.9: after_save of a refused outcome: the message is why, with no Undo, and the root is
    told it is read-only (`refused`, app.Library.set_read_only)."""
    music, index, _ = root
    h = changes_of(music, index)
    told = []
    h.refused = lambda: told.append(1)
    try:
        out = Outcome(failed=[Failed(Job("a.wav", {}), "wasn't changed")], refused=history.UNKEPT)
        h.after_save(out, "Saved 0 of 1 file")
        assert h.property("message") == {"text": history.UNKEPT, "undo": ""} and told == [1]
        h.after_save(Outcome(saved=["a"], entry="e.json"))
        assert told == [1] and h.property("messageUndoNote") == ""
        h.read_only = lambda: True
        assert h.property("messageUndoNote") == READ_ONLY
        h.offer("Added 1 song to Road Trip", lambda: None)  # a change's own Undo says for itself
        assert h.property("messageUndoNote") == ""
    finally:
        h.close()


def test_playlists_wait_only_while_their_folder_is_under_a_read_only_root(tmp_path):
    """R1.5.2: playlist edits change the root's files when its playlists folder is under it."""

    class Lib:
        read_only = True

    root = str(tmp_path / "Music")
    under, outside = Store(root, "Playlists"), Store(root, str(tmp_path / "Lists"))
    assert smart.edit_note(Lib(), under) == READ_ONLY
    assert smart.edit_note(Lib(), Store(root, "")) == READ_ONLY
    assert smart.edit_note(Lib(), outside) == ""
    Lib.read_only = False
    assert smart.edit_note(Lib(), under) == "" and smart.edit_note(None, under) == ""


class Store:
    def __init__(self, root, folder):
        self.root, self.folder = root, folder


def test_the_messages_of_a_refused_save_say_why():
    from musikata import history as history_app
    from musikata import removing
    from musikata_core import organize

    out = Outcome(failed=[Failed(Job("a.wav", {}), "wasn't changed")], refused=history.UNKEPT)
    assert history_app.saved_text(out) == history.UNKEPT
    assert removing.done_text(organize.Removal(), out) == history.UNKEPT


def test_the_settings_say_the_music_is_off_too():
    text = preferences.locked_text("~/usb", False, False)
    assert "can't be written, so its settings can't be changed" in text
    assert "changes to its music are off too, as no Undo could be kept" in text
    assert "plays and dismissals are kept on this computer only" in text
