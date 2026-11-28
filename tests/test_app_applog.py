"""The App log (src/musikata/applog.py; R14): where it is written and how it turns over at 2 MB,
each line's time and level, the debug lines only when asked, what is logged and what never is, and
⋮ › Show app log.

Why: the log is what a user sends when something went wrong, and what a developer reads to find
out what did; it must hold what MusiKata did to the files and why, every error with its path, and
nothing of the music's tags or the user beyond the paths, and it must never grow past its two
files."""

import faulthandler
import io
import json
import logging
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import FakeClock, wav

from musikata import app, applog
from musikata.ratings import file_writer
from musikata_core import art, db, history, playlists, roots, scanner, settings
from musikata_core.tags import Batch, Job

WAIT = 10_000
ME = "b2c4e6a8-1d3f-4a5b-8c7d-9e0f1a2b3c4d"
# R14.5's line: the local time to the millisecond, the level, the logger, the message
LINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} (DEBUG|INFO|WARN|ERROR) \S+: ")


@pytest.fixture
def own_logger():
    """A logger of the test's own, so `start` never changes the root logger pytest captures."""
    logger = logging.getLogger("applog-test")
    logger.propagate = False
    yield logger
    logger.propagate = True


# ---------- the line (R14.5) ----------


def test_each_level_is_written_as_info_warn_or_error_and_debug_below():
    assert [applog.level_word(n) for n in (5, 10, 20, 25, 30, 35, 40, 50, 60)] == [
        "DEBUG", "DEBUG", "INFO", "INFO", "WARN", "WARN", "ERROR", "ERROR", "ERROR",
    ]  # fmt: skip


def test_a_line_starts_with_the_local_time_to_the_millisecond_and_its_level():
    record = logging.LogRecord(
        "musikata.app", logging.WARNING, __file__, 1, "%s left", ("a",), None
    )
    record.created, record.msecs = 1_795_000_000.0, 7.9
    line = applog.LineFormatter().format(record)
    local = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created))
    assert line == f"{local}.007 WARN musikata.app: a left"
    try:
        raise ValueError("why")
    except ValueError:
        record = logging.LogRecord("x", logging.CRITICAL, __file__, 1, "failed", (), sys.exc_info())
    first, *rest = applog.LineFormatter().format(record).split("\n")
    assert LINE.match(first) and first.endswith("ERROR x: failed")
    assert rest[0] == "Traceback (most recent call last):" and rest[-1] == "ValueError: why"


def test_debug_lines_only_with_musikata_debug_set_to_other_than_0():
    assert not applog.debug_on({}) and not applog.debug_on({"MUSIKATA_DEBUG": ""})
    assert not applog.debug_on({"MUSIKATA_DEBUG": "0"})
    assert applog.debug_on({"MUSIKATA_DEBUG": "1"}) and applog.debug_on({"MUSIKATA_DEBUG": "yes"})


# ---------- the files (R14.3) ----------


def test_the_file_is_in_r1_5s_log_folder_and_musikata_data_moves_it():
    assert applog.file_of({"HOME": "/h"}, "linux") == os.path.join(
        "/h", ".local", "state", "musikata", "musikata.log"
    )
    assert applog.file_of({"LOCALAPPDATA": "/l"}, "win32") == os.path.join(
        "/l", "MusiKata", "Logs", "musikata.log"
    )
    assert applog.file_of({"HOME": "/h"}, "darwin") == os.path.join(
        "/h", "Library", "Logs", "MusiKata", "musikata.log"
    )
    assert applog.file_of({"MUSIKATA_DATA": "/d"}) == os.path.join("/d", "logs", "musikata.log")


def test_the_lines_go_to_the_file_made_with_its_folder_and_to_stderr(tmp_path, own_logger):
    env = {"MUSIKATA_DATA": str(tmp_path / "data")}
    err = io.StringIO()
    started = applog.start(env, own_logger, err)
    try:
        assert started.file == str(tmp_path / "data" / "logs" / "musikata.log")
        own_logger.info("scanned %s", "/m")
        own_logger.debug("not without MUSIKATA_DEBUG")
        own_logger.warning("a warning")
    finally:
        applog.stop(started, own_logger)
    with open(started.file, encoding="utf-8") as f:
        written = f.read()
    assert written == err.getvalue()
    lines = written.splitlines()
    assert len(lines) == 2 and all(LINE.match(line) for line in lines)
    assert lines[0].endswith(" INFO applog-test: scanned /m")
    assert lines[1].endswith(" WARN applog-test: a warning")
    assert not set(started.handlers) & set(own_logger.handlers)  # stop took them off


def test_musikata_debug_adds_the_debug_lines_to_the_same_file(tmp_path, own_logger):
    env = {"MUSIKATA_DATA": str(tmp_path), "MUSIKATA_DEBUG": "1"}
    started = applog.start(env, own_logger, io.StringIO())
    try:
        own_logger.debug("a seek landed past %d", 4)
    finally:
        applog.stop(started, own_logger)
    with open(started.file, encoding="utf-8") as f:
        assert f.read().split(" ", 2)[2] == "DEBUG applog-test: a seek landed past 4\n"


def test_at_2_mb_the_file_becomes_musikata_log_1_over_the_one_there(tmp_path, own_logger):
    started = applog.start({"MUSIKATA_DATA": str(tmp_path)}, own_logger, io.StringIO())
    folder = os.path.dirname(started.file)
    own_logger.removeHandler(started.handlers[0])  # stderr's: 5 MB of it says nothing here
    try:
        for n in range(50):  # 50 lines of 100 kB: 5 MB, two turns and a half
            own_logger.info("line %02d %s", n, "x" * 100_000)
    finally:
        applog.stop(started, own_logger)
    assert sorted(os.listdir(folder)) == ["musikata.log", "musikata.log.1"]
    sizes = [os.path.getsize(os.path.join(folder, n)) for n in ("musikata.log", "musikata.log.1")]
    assert all(0 < s <= applog.MAX_BYTES for s in sizes)

    def numbers(name):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return [int(m) for m in re.findall(r"line (\d\d)", f.read())]

    newer, older = numbers("musikata.log"), numbers("musikata.log.1")
    assert newer[-1] == 49 and older[-1] + 1 == newer[0]  # the first replaced the second
    assert older == list(range(older[0], newer[0])) and older[0] > 0  # the oldest gone


def test_a_folder_that_cant_be_written_leaves_the_log_on_stderr_and_says_so(tmp_path, own_logger):
    (tmp_path / "data").write_text("a file where the folder would be")
    err = io.StringIO()
    started = applog.start({"MUSIKATA_DATA": str(tmp_path / "data")}, own_logger, err)
    try:
        own_logger.info("still logged")
    finally:
        applog.stop(started, own_logger)
    assert started.file is None and len(started.handlers) == 1
    first, second = err.getvalue().splitlines()
    assert LINE.match(first) and " WARN musikata.applog: the app log can't be written in " in first
    assert "it is on stderr only" in first and second.endswith(" INFO applog-test: still logged")


# ---------- what is logged (R14.1) ----------


def test_the_run_starts_and_stops_with_the_version_and_the_platform():
    assert (
        applog.started_text("1.0.0", "Linux-6.8-x86_64", "3.14.0", "6.10.1")
        == "MusiKata 1.0.0 started on Linux-6.8-x86_64 (Python 3.14.0, Qt 6.10.1)"
    )
    assert applog.stopped_text("1.0.0", 3) == "MusiKata 1.0.0 stopped, exit status 3"


def test_an_exception_nothing_caught_is_logged_with_its_traceback(caplog, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    applog.catch_uncaught()
    try:
        raise KeyError("in a slot")
    except KeyError:
        sys.excepthook(*sys.exc_info())

    def fails():
        raise OSError("in a thread")

    t = threading.Thread(target=fails, name="cleanup")
    t.start()
    t.join()
    applog.uncaught(SystemExit, None, None, "worker")  # a thread's, without its value
    errors = [r for r in caplog.records if r.name == "musikata.applog"]
    assert [r.getMessage() for r in errors] == [
        "an uncaught KeyError", "an uncaught OSError in the thread cleanup",
        "an uncaught SystemExit in the thread worker",
    ]  # fmt: skip
    assert all(r.levelno == logging.ERROR for r in errors)
    assert [bool(r.exc_info) for r in errors] == [True, True, False]


def test_a_crash_prints_every_threads_stack_where_there_is_a_stderr(tmp_path):
    was = faulthandler.is_enabled()
    try:
        with open(tmp_path / "stderr", "w", encoding="utf-8") as f:
            assert applog.crash_stacks(f) and faulthandler.is_enabled()
        assert not applog.crash_stacks(io.StringIO())  # no file under it
    finally:
        faulthandler.enable(sys.stderr) if was else faulthandler.disable()


def test_scans_files_written_and_why_errors_and_the_indexs_own_files_are_logged(tmp_path, caplog):
    """R14.1, each kind a line: the index made, the root's id and where it was opened, a scan with
    its counts and time and each file it couldn't read with its path and the reader's message, a
    save's files and its entry in the change history with what the save was, a playlist and the
    shared settings written and why, and a write that failed with its path and why."""
    caplog.set_level(logging.INFO)
    root = tmp_path / "Music"
    wav(root / "A" / "01.wav", 1, title="One")
    (root / "A" / "02.flac").write_bytes(b"not audio")
    found = roots.find_index(str(root), str(tmp_path / "roots"), FakeClock())
    index = db.Index(os.path.join(found.folder, "musikata.db"))
    try:
        clock = FakeClock()
        scanner.scan(str(root), index, ThreadPoolExecutor(1), clock=clock)
        song = str(root / "A" / "01.wav")
        jobs = [Job(song, {"title": "Two"}), Job(str(root / "A" / "gone.wav"), {"title": "x"})]
        record = history.Recording(str(root), lambda: ME, clock)
        Batch(jobs, art.writer(file_writer(settings.RootTags())), record=record).run()
        store = playlists.Store(str(root), index, "Playlists")
        store.create([1], "Road Trip")
        shared = settings.shared_path({"MUSIKATA_DATA": str(tmp_path / "data")})
        settings.set_playback(shared, str(tmp_path), "Laptop", shuffle=True)
    finally:
        index.close()
    said = [r.getMessage() for r in caplog.records]

    def line(start):
        return next((m for m in said if m.startswith(start)), None)

    musikata = root / ".musikata"
    assert line(f"wrote {musikata / 'root.json'}: the root's id")
    assert line(f"wrote {os.path.join(found.folder, 'index.json')}: where the root was opened")
    assert line(f"wrote {os.path.join(found.folder, 'musikata.db')}: the library's index, made")
    assert line(f"couldn't read {root / 'A' / '02.flac'}: ")
    scanned = line(f"scanned {root} in 0.0 s: Result(added=2, ")
    assert scanned and "unreadable=1" in scanned
    assert said.index("edit-tags: saving 2 files") < said.index(
        f"wrote the tags of {song}: title"
    ) < said.index("edit-tags: saved 1 of 2 files, 1 failed")  # fmt: skip
    assert line(f"didn't write the tags of {root / 'A' / 'gone.wav'} (reading): ")
    kept = line(f"wrote {musikata / 'history'}{os.sep}")
    assert kept and "the change history's entry of a save (edit-tags, 1 files)" in kept
    assert line(f"wrote {root / 'Playlists' / 'Road Trip.m3u8'}: a new playlist of 1 songs")
    assert line(f"wrote {shared}: shuffle True")


def test_settings_refused_are_logged_with_the_default_used(tmp_path, caplog):
    """R14.1, R13.9: the shared settings' and the root's own, and the root's path patterns R3.2
    can't use, each named with its file."""
    caplog.set_level(logging.WARNING)
    shared = tmp_path / "settings.json"
    shared.write_text(json.dumps({"format": 1, "playback": {"repeat": "twice"}}))
    settings.load(str(shared), str(tmp_path))
    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    own = root / ".musikata" / "settings.json"
    own.write_text(json.dumps({"tags": {"id3_version": 3}, "playlists": {"folder": "/abs"},
                               "lyrics": {"save": "cloud"}}))  # fmt: skip
    settings.root_tags(str(root))
    settings.root_playlists(str(root))
    settings.root_lyrics(str(root))
    assert app.refuse_patterns(str(root), ["{artist}/{album", "{artist}/{title}"]) == [
        "{artist}/{album"
    ]
    said = "\n".join(r.getMessage() for r in caplog.records)
    for problem in (f"{shared}: playback.repeat isn't off, all or one: 'twice'; off",
                    f"{own}: tags.id3_version isn't 2.3 or 2.4: 3; 2.4",
                    f"{own}: playlists.folder isn't a folder under the music root",
                    f"{own}: lyrics.save isn't lrc, tags or both: 'cloud'; lrc",
                    f"{own}: patterns.user '{{artist}}/{{album' can't be used"):  # fmt: skip
        assert problem in said, problem


# ---------- what never is (R14.2) ----------

# tag values no log line may hold: each set by a save, read by a scan, or kept in the history
SECRETS = ("Quokkaquill", "Zebrafinch Moss", "Velvetmoth", "Glimmerfen", "Thistledown Ode",
           "Marrowlight", "Ninefold Lantern")  # fmt: skip


def test_the_log_holds_no_tag_value_only_the_files_paths(tmp_path, caplog):
    """R14.2: a scan of songs tagged, a save of every kind of field with its lyrics beside it as
    .lrc and in the tags, a write that fails, the change history's entry read back broken, at
    DEBUG: the songs' paths are in the log, and none of their tags' values."""
    caplog.set_level(logging.DEBUG)
    root = tmp_path / "Music"
    song, other = str(root / "A" / "01.wav"), str(root / "A" / "02.wav")
    wav(song, 1, title=SECRETS[0])
    wav(other, 2, title=SECRETS[1])
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        clock = FakeClock()
        scanner.scan(str(root), index, ThreadPoolExecutor(1), clock=clock)
        changes = {"title": SECRETS[2], "artist": SECRETS[3], "album": SECRETS[4],
                   "genres": [SECRETS[5]], "comment": SECRETS[6], "lyrics": SECRETS[6]}  # fmt: skip
        lrc = os.path.join(root, "A", "01.lrc")
        jobs = [Job(song, changes), Job(lrc, {"image": f"[00:01.00]{SECRETS[6]}\n".encode()}),
                Job(str(root / "A" / "gone.wav"), changes)]  # fmt: skip
        record = history.Recording(str(root), lambda: ME, clock)
        out = Batch(jobs, art.writer(file_writer(settings.RootTags()), lambda p: True),
                    record=record, description=f"Edit tags: {SECRETS[4]}").run()  # fmt: skip
        assert len(out.saved) == 2 and len(out.failed) == 1
        folder = history.folder_of(str(root))
        with open(os.path.join(folder, out.entry), encoding="utf-8") as f:
            entry = json.load(f)
        entry["files"][0]["fields"]["track"] = SECRETS[0]  # broken: a track that isn't a number
        entry["files"][0]["new"] = SECRETS[1]  # broken: not a group
        entry["files"].append(SECRETS[2])  # broken: a file that isn't an object
        broken = history.name_for(clock.now().replace(year=2027), ME)
        with open(os.path.join(folder, broken), "w", encoding="utf-8") as f:
            json.dump(entry, f)
        assert history.read(folder, broken).problems
        scanner.scan(str(root), index, ThreadPoolExecutor(1), clock=clock)  # reads the saved one
    finally:
        index.close()
    text = caplog.text
    assert song in text and lrc in text and str(root / "A" / "gone.wav") in text
    assert "fields: track isn't a value it can hold" in text
    assert [s for s in SECRETS if s.lower() in text.lower()] == []


# ---------- Show app log (R14.4) ----------


def test_show_app_log_asks_each_platforms_file_manager_to_select_the_file():
    log = os.path.join("L", "musikata.log")
    assert applog.show_command(log, "win32", bool) == ["explorer", f"/select,{log}"]
    assert applog.show_command(log, "darwin", bool) == ["open", "-R", log]
    linux = applog.show_command("/s/musikata/musikata.log", "linux", lambda n: n == "dbus-send")
    assert linux[:2] == ["dbus-send", "--session"]
    assert "org.freedesktop.FileManager1.ShowItems" in linux
    assert "array:string:file:///s/musikata/musikata.log" in linux
    assert applog.show_command("/s/musikata.log", "linux", lambda n: None) is None


def test_show_app_log_selects_the_file_or_else_opens_its_folder(tmp_path, qtbot):
    file = tmp_path / "logs" / "musikata.log"
    runs, opened = [], []
    answers = []

    def run(command):
        runs.append(command)
        return answers.pop(0)

    shown = applog.AppLog(str(file), command=lambda p: ["show", p], run=run,
                          open_folder=opened.append)  # fmt: skip
    try:
        shown.show()  # no file yet: its folder
        qtbot.waitUntil(lambda: opened == [str(file.parent)], timeout=WAIT)
        assert runs == []
        file.parent.mkdir()
        file.write_text("a line\n")
        answers[:] = [True, False]
        shown.show()  # shown selected
        qtbot.waitUntil(lambda: len(runs) == 1, timeout=WAIT)
        shown.show()  # the file manager didn't answer: its folder
        qtbot.waitUntil(lambda: len(opened) == 2, timeout=WAIT)
        assert runs == [["show", str(file)]] * 2 and opened == [str(file.parent)] * 2
        assert shown.file == str(file)
    finally:
        shown.close()
    shown.show()  # closed: nothing
    assert len(runs) == 2


def test_show_app_log_without_a_command_opens_the_folder_and_a_fault_is_logged(
    tmp_path, qtbot, caplog
):
    file = tmp_path / "musikata.log"
    file.write_text("")
    opened = []
    shown = applog.AppLog(str(file), command=lambda p: None, open_folder=opened.append)
    try:
        shown.show()
        qtbot.waitUntil(lambda: opened == [str(tmp_path)], timeout=WAIT)
    finally:
        shown.close()
    broken = applog.AppLog(str(file), command=lambda p: 1 / 0, open_folder=opened.append)
    try:
        broken.show()
        qtbot.waitUntil(lambda: "showing the app log failed" in caplog.text, timeout=WAIT)
    finally:
        broken.close()


def test_the_more_menu_offers_show_app_log_after_the_sleep_timer():
    """R6.6: read from the source, as a menu (a Popup) isn't touched from Python (testing.md)."""
    with open(os.path.join(os.path.dirname(app.QML), "ViewHeader.qml"), encoding="utf-8") as f:
        header = f.read()
    menu = header[header.index('objectName: "moreMenu"') :]
    assert 0 < menu.index('"sleepItem"') < menu.index('"showAppLog"')
    item = menu[menu.index('"showAppLog"') :]
    assert 'qsTr("Show app log")' in item and "header.appLog.show()" in item
    with open(app.QML, encoding="utf-8") as f:
        assert "appLog: win.appLog" in f.read()


@pytest.mark.slow
def test_the_window_gives_the_menu_the_app_log_of_its_data_folder(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    shell = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1))
    try:
        assert shell.app_log.file == str(tmp_path / "data" / "logs" / "musikata.log")
        header = next(i for i in _items(shell.window.contentItem()) if i.objectName() == "header")
        assert header.property("appLog") is shell.app_log
    finally:
        shell.close()


def _items(item):
    yield item
    for child in item.childItems():
        yield from _items(child)
