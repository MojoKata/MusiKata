"""One MusiKata at a time (musikata.instance, R1.6), as running without a window needs it
(R20.8): the socket's name, the message both ways, a second start handed over to the running
MusiKata, which shows its window; and a whole run started at login, without its window, brought
back by starting it again."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest
from hypothesis import given
from hypothesis import strategies as st
from waits import PROCESS_S, WAIT

from musikata import instance

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_name_is_one_per_user_and_data_folder_and_short():
    a = instance.name_for("/home/ana/.musikata", "ana")
    assert a == instance.name_for("/home/ana/.musikata", "ana")
    assert a != instance.name_for("/home/ana/.musikata", "bob")
    assert a != instance.name_for("/media/usb/.musikata", "ana")
    assert a.startswith("musikata-") and len(a) == len("musikata-") + 16


def test_the_user_is_the_systems_or_the_home_when_it_has_none(monkeypatch):
    assert instance.user_name({}) != ""

    def none():
        raise OSError("no user")

    monkeypatch.setattr(instance.getpass, "getuser", none)
    assert instance.user_name({"HOME": "/home/ana"}) == "/home/ana"
    assert instance.user_name({"USERPROFILE": "C:\\Users\\Zoë"}) == "C:\\Users\\Zoë"


@given(st.lists(st.text(), max_size=5))
def test_a_message_holds_the_arguments_as_given(argv):
    data = instance.message(argv)
    assert data.endswith(b"\n") and data.count(b"\n") == 1
    assert instance.arguments(data.rstrip(b"\n")) == argv


@pytest.mark.parametrize(
    "data, argv",
    [
        (b"", []),
        (b"not json", []),
        (b"\xff\xfe", []),
        (b"[]", []),
        (b'{"argv": "--root"}', []),
        (b'{"argv": ["a", 1, null, "b"]}', ["a", "b"]),
        (b'{"other": 1}', []),
        (b'{"argv": ["--root", "/m"], "later": true}', ["--root", "/m"]),  # a later version's
    ],
)
def test_anything_else_reads_as_no_arguments(data, argv):
    assert instance.arguments(data) == argv


def test_a_second_start_hands_its_arguments_to_the_running_one(tmp_path, qtbot, qapp):
    name = instance.name_for(str(tmp_path), "test")
    assert not instance.hand_over(name, ["x"], 1000)  # none running
    server = instance.Server(name)
    assert server.listen()
    with qtbot.waitSignal(server.asked, timeout=WAIT) as got:
        assert instance.hand_over(name, ["--root", "/media/usb/Music", "Zoë's song.flac"])
    assert got.args == [["--root", "/media/usb/Music", "Zoë's song.flac"]]
    with qtbot.waitSignal(server.asked, timeout=WAIT) as got:
        assert instance.hand_over(name, [])
    assert got.args == [[]]
    server.close()
    assert not instance.hand_over(name, ["x"], 1000)


def test_a_message_cut_short_or_another_programs_still_shows_the_window(tmp_path, qtbot, qapp):
    from PySide6.QtNetwork import QLocalSocket

    name = instance.name_for(str(tmp_path), "test")
    server = instance.Server(name)
    assert server.listen()
    cases = [
        (b'{"argv": ["a"]}', ["a"]),
        (b"hello", []),
        (b'{"argv": ["b"]}\n{"argv": ["c"]}\n', ["b"]),
    ]
    for data, argv in cases:  # closed before its newline; not a message; two at once
        socket = QLocalSocket()
        socket.connectToServer(name)
        assert socket.waitForConnected(WAIT)
        with qtbot.waitSignal(server.asked, timeout=WAIT) as got:
            socket.write(data)
            socket.waitForBytesWritten(WAIT)
            socket.disconnectFromServer()
        assert got.args == [argv]
    server.close()


def test_a_socket_a_crashed_musikata_left_is_taken_over(tmp_path, qapp):
    """R1.6: listening where a crashed MusiKata's socket file is still there."""
    name = instance.name_for(str(tmp_path), "test")
    first = instance.Server(name)
    assert first.listen()
    second = instance.Server(name)  # as a run started while the first's file is there
    assert second.listen()
    second.close()
    first.close()


def test_a_name_that_cant_be_listened_on_says_so(qapp, caplog):
    server = instance.Server("/no/such/folder/musikata-socket")
    assert not server.listen() and "can't listen" in caplog.text


# ---------- a whole run ----------


def start(tmp_path, *args):
    """MusiKata run in a process of its own, over the test's home, its output in a file."""
    path = os.pathsep.join(
        p for p in (os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH")) if p
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=path, HOME=str(tmp_path),
               MUSIKATA_DATA=str(tmp_path / "data"),
               XDG_CONFIG_HOME=str(tmp_path / "config"))  # fmt: skip
    env.pop("APPIMAGE", None)
    out = tmp_path / f"run{len(list(tmp_path.glob('run*.log')))}.log"
    with open(out, "w") as log:
        run = subprocess.Popen([sys.executable, "-m", "musikata", *args], env=env, cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT)  # fmt: skip
    return run, out


def text_of(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def said(path, text):
    return text in text_of(path)


@pytest.mark.slow
def test_started_at_login_it_has_no_window_and_starting_it_again_brings_it(tmp_path):
    """R20.8, R1.6: with Keep running on, --background starts MusiKata to its icon (offscreen has
    no tray: so it says); started again, it hands over and exits, and the running one makes its
    window again."""
    music = tmp_path / "Music"
    music.mkdir()
    shared = tmp_path / "data" / "settings"  # settings.shared_path's, under MUSIKATA_DATA
    shared.mkdir(parents=True)
    (shared / "settings.json").write_text('{"format": 1, "sync": {"keep_running": true}}')
    first, first_log = start(tmp_path, "--background", "--root", str(music))
    try:
        deadline = time.monotonic() + PROCESS_S
        while not said(first_log, "the desktop has no tray") and time.monotonic() < deadline:
            assert first.poll() is None, text_of(first_log)
            time.sleep(0.1)  # polling the log of a process of its own (testing.md)
        assert said(first_log, "started at login: to the icon")
        assert said(first_log, "the music plays on")  # its window released before it showed
        assert not said(first_log, "the window opens again")
        second, second_log = start(tmp_path, "--root", str(music))
        assert second.wait(PROCESS_S) == 0, text_of(second_log)
        assert said(second_log, "MusiKata is running already")
        while not said(first_log, "the window opens again") and time.monotonic() < deadline:
            time.sleep(0.1)
        assert said(first_log, "MusiKata started again, with ['--root',")
        assert said(first_log, "the window opens again")
    finally:
        first.send_signal(signal.SIGTERM) if os.name != "nt" else first.terminate()
        first.wait(PROCESS_S)


@pytest.mark.slow
def test_started_at_login_with_keep_running_off_it_opens_its_window(tmp_path):
    """R20.8: the same login item, Keep running off: MusiKata opens its window, as any start."""
    music = tmp_path / "Music"
    music.mkdir()
    run, log = start(tmp_path, "--background", "--root", str(music))
    try:
        deadline = time.monotonic() + PROCESS_S
        while not said(log, "the desktop has no tray") and time.monotonic() < deadline:
            assert run.poll() is None, text_of(log)
            time.sleep(0.1)  # polling the log of a process of its own (testing.md)
        assert said(log, "started at login: to the window")
        assert not said(log, "the music plays on")
    finally:
        run.send_signal(signal.SIGTERM) if os.name != "nt" else run.terminate()
        run.wait(PROCESS_S)
