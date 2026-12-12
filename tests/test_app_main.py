"""Starting MusiKata (src/musikata/app.py, __main__.py): the command line, the root's index where
A2.9 puts it, the window loaded over it, and a whole run: `python -m musikata --tour`."""

import os
import platform
import re
import shutil
import subprocess
import sys
import weakref
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import FakeClock
from PySide6.QtCore import QObject, QUrl
from shiboken6 import Shiboken
from waits import WAIT

from musikata import app, media, scaling
from musikata_core import __version__, roots, settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_qml_cache_is_one_for_the_run_outside_each_tests_home(tmp_path):
    """testing.md: every test has a home of its own, but Qt's compiled QML is kept across the run
    (conftest's QML_DISK_CACHE_PATH), so each app shell doesn't compile every QML file again."""
    cache = os.environ["QML_DISK_CACHE_PATH"]
    assert os.path.isabs(cache) and not cache.startswith(str(tmp_path))
    assert os.environ["XDG_CACHE_HOME"].startswith(str(tmp_path))


def test_the_root_is_given_for_the_run_or_none_for_the_configured_one(tmp_path):
    env = {"HOME": str(tmp_path)}
    assert app.options([], env) == app.Options(None)
    got = app.options(["--root", str(tmp_path / "x" / ".." / "Songs"), "--tour", "out",
                       "--tour-only", "L03-songs"], env)  # fmt: skip
    assert got == app.Options(str(tmp_path / "Songs"), "out", "L03-songs")
    got = app.options(["--play", str(tmp_path / "a" / ".." / "x.mp3")], env)
    assert got.play == str(tmp_path / "x.mp3") and got.tour is None
    got = app.options(["--fingerprint", str(tmp_path / "a" / ".." / "tone.flac")], env)
    assert got.fingerprint == str(tmp_path / "tone.flac") and got.play is None
    assert app.home_of({"USERPROFILE": "C:\\Users\\ana"}) == "C:\\Users\\ana"
    assert app.home_of({}) == os.path.expanduser("~")


def test_the_run_opens_root_given_else_the_configured_one_else_asks_for_one():
    """R2.1, R2.1.2; --play with neither plays from its file's folder, so a build's start test
    never waits on a first start."""
    assert app.root_for(app.Options("/usb"), "/m") == ("/usb", True)
    assert app.root_for(app.Options(None), "/m") == ("/m", False)
    assert app.root_for(app.Options(None, play="/t/demo.mp3"), "/m") == ("/m", False)
    assert app.root_for(app.Options(None, play="/t/demo.mp3"), None) == ("/t", True)
    assert app.root_for(app.Options(None), None) == (None, False)


def test_the_index_is_made_under_the_data_folder_and_found_again(tmp_path):
    env = {"MUSIKATA_DATA": str(tmp_path / "data")}
    (tmp_path / "Music").mkdir()
    first = app.open_index(str(tmp_path / "Music"), env, FakeClock())
    first.close()
    again = app.open_index(str(tmp_path / "Music"), env, FakeClock())
    assert again.path == first.path and again.path.startswith(str(tmp_path / "data" / "roots"))
    assert os.path.basename(again.path) == "musikata.db"
    again.close()


def test_the_covers_are_cached_under_the_roots_key_beside_the_other_roots(tmp_path):
    env = {"MUSIKATA_DATA": str(tmp_path / "data")}
    (tmp_path / "Music").mkdir()
    index = app.open_index(str(tmp_path / "Music"), env, FakeClock())
    key = os.path.basename(os.path.dirname(index.path))
    assert app.cache_of(index, env) == str(tmp_path / "data" / "cache" / key / "covers")
    index.close()


def test_a_window_that_doesnt_load_says_so_and_deletes_what_it_made(tmp_path, monkeypatch, qtbot):
    """What was made for it is closed and deleted, none left for a collection (A1.3): the play
    counts' watch (a socket notifier), the Library, the Player."""
    made = []
    for name in ("Library", "Player", "PlayCounts"):
        kind = getattr(app, name)
        monkeypatch.setattr(
            app, name, lambda *a, kind=kind, **k: made.append(kind(*a, **k)) or made[-1]
        )
    monkeypatch.setattr(app, "QML", str(tmp_path / "Missing.qml"))
    with pytest.raises(RuntimeError, match="didn't load"):
        app.load(str(tmp_path), {"MUSIKATA_DATA": str(tmp_path / "d")}, FakeClock())
    assert len(made) == 3 and not any(Shiboken.isValid(o) for o in made)


def test_a_window_without_its_optional_parts_closes_the_rest_in_order_and_deletes_them():
    """A1.3: a window made without the system's controls, the change history, the panels and
    the rest closes what it has, playback first and the index last, and deletes each QObject."""
    said = []

    class Part(QObject):
        def __init__(self, name):
            super().__init__()
            self.name = name

        def close(self):
            said.append(self.name)

    class Index:
        def close(self):
            said.append("index")

    player, counts, library = Part("player"), Part("counts"), Part("library")
    app.close_bridges(player, counts, library, Index())
    assert said == ["player", "counts", "library", "index"]
    assert not any(Shiboken.isValid(o) for o in (player, counts, library))


# what a run of MusiKata in a process of its own may take before the test fails: a hang's limit,
# never reached by a run that works. A tour of a few screens takes seconds alone and, beside three
# busy workers on CI's four cores, has been past 120 s whole, so it has ten minutes.
RUN, TOUR = 120, 600


def run(*args, budget=RUN, **more):
    path = os.pathsep.join(
        p for p in (os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH")) if p
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=path, **more)
    return subprocess.run([sys.executable, "-m", "musikata", *args], env=env, cwd=ROOT,
                          capture_output=True, text=True, timeout=budget)  # fmt: skip


def test_the_version():
    r = run("--version")
    assert r.returncode == 0 and r.stdout.strip() == f"MusiKata {__version__}"


@pytest.mark.slow
def test_a_whole_run_scans_the_root_and_tours_it(tmp_path):
    (tmp_path / "Music").mkdir()
    (tmp_path / "Music" / "Undertow.flac").write_bytes(b"not audio")
    # two screens: a run start to end is what is checked here; every screen is the tour's own
    # tests' (test_app_tour.py) and the `tour` job's
    r = run("--root", str(tmp_path / "Music"), "--tour", str(tmp_path / "tour"),
            "--tour-only", "L03-songs,N20-now-playing-cymatic-controls", budget=TOUR)  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    assert "added=1" in r.stderr and "the tour: 2 screens, 0 texts past their boxes" in r.stdout
    assert (tmp_path / "tour" / "L03-songs.png").exists()
    # the App log (R14): in MUSIKATA_DATA's logs (own_home's), the run's start and stop with the
    # version and platform, the scan with the file it couldn't read, each line as R14.5 says,
    # and the same lines on stderr
    with open(
        os.path.join(os.environ["MUSIKATA_DATA"], "logs", "musikata.log"), encoding="utf-8"
    ) as f:
        lines = f.read().splitlines()
    said = [line.split(" ", 3)[3] for line in lines]
    assert said[0].startswith(
        f"musikata.app: MusiKata {__version__} started on {platform.platform()}"
    )
    assert said[-1] == f"musikata.app: MusiKata {__version__} stopped, exit status 0"
    assert any(
        s.startswith(f"musikata_core.scanner: couldn't read {tmp_path / 'Music'}") for s in said
    )
    assert all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} (INFO|WARN|ERROR) ", line)
               for line in lines if not line.startswith((" ", "Traceback")))  # fmt: skip
    assert lines[0] in r.stderr and lines[-1] in r.stderr


@pytest.mark.slow
def test_a_whole_first_run_with_nothing_configured_asks_for_the_root(tmp_path):
    """No --root and no settings (own_home's empty home): the first start's window (X01), its
    Settings (S04), and its last step, pairing (X10)."""
    r = run("--tour", str(tmp_path / "tour"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "the tour: 6 screens, 0 texts past their boxes" in r.stdout
    assert (tmp_path / "tour" / "X01-first-run.png").exists()
    assert (tmp_path / "tour" / "S04-settings-first-start.png").exists()  # its Settings (R13.1)
    for x10 in ("", "-words", "-waiting", "-paired"):  # R20.10
        assert (tmp_path / "tour" / f"X10-first-run-pair{x10}.png").exists()


@pytest.mark.slow
def test_the_tour_has_qt_quick_draw_on_the_gui_thread_whatever_render_loop_is_asked_for(tmp_path):
    """The tour's grabWindow, made with the GIL held, waits for the frame it asks for; drawn on a
    render thread, a Qt Quick item made in Python wants the GIL there, and the two wait forever
    (src/musikata/windows.py). So the tour has the basic render loop draw on the GUI thread. The
    threaded one, asked for here, says each step of its thread ("RT - ") in these log lines."""
    r = run("--tour", str(tmp_path / "tour"), QSG_RENDER_LOOP="threaded",
            QT_LOGGING_RULES="qt.scenegraph.renderloop.debug=true")  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RT - " not in r.stderr


def test_play_ends_with_0_only_when_the_song_played_to_its_end_and_the_scan_went_well():
    ok = object()  # a scan's Result
    assert app.outcome("ended", "", ok) == (0, "played to its end")
    assert app.outcome("ended", "", None) == (0, "played to its end")
    assert app.outcome("failed", "there is no sound device", ok) == (
        1,
        "couldn't play: there is no sound device",
    )
    assert app.outcome("stopped", "", ok) == (1, "closed before the song ended")
    assert app.outcome("", "", ok) == (1, "closed before the song ended")
    assert app.outcome("ended", "", OSError("gone")) == (1, "the scan failed: OSError: gone")


def test_play_with_no_sound_device_ends_with_3_when_the_file_decoded_to_its_end():
    nothing = "there is no sound device"
    assert app.outcome("failed", nothing, None, 3.04) == (
        3,
        "decoded to its end (3.0 s); there is no sound device to play it on",
    )
    assert app.outcome("failed", nothing, None) == (1, f"couldn't play: {nothing}")
    assert app.outcome("failed", nothing, OSError("gone"), 3.0)[0] == 1


def test_a_root_that_isnt_there_opens_the_index_that_last_opened_it_making_nothing(tmp_path):
    env = {"MUSIKATA_DATA": str(tmp_path / "data")}
    music = tmp_path / "Music"
    music.mkdir()
    first = app.open_index(str(music), env, FakeClock())
    first.close()
    shutil.rmtree(music)  # unplugged (R2.10)
    again = app.open_index(str(music), env, FakeClock())
    assert again.path == first.path and not music.exists()
    again.close()
    never = app.open_index(str(tmp_path / "Never"), env, FakeClock())
    assert os.path.basename(os.path.dirname(never.path)).startswith("path-")
    assert not (tmp_path / "Never").exists()
    never.close()


# ---------- a run: the first start, and a root chosen (R2.1, R2.10) ----------


def session(tmp_path, given=False, controls=media.start):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.Session(env, FakeClock(), given, lambda: ThreadPoolExecutor(1), controls=controls)
    return s, env


def recording(events):
    """A start of the system's media controls that says when each window's start and close."""

    def start(player, window, art):
        controls, n = media.MediaControls(player, None, art, window), len(events)
        close = controls.close
        controls.close = lambda: (events.append(("closed", n)), close())
        events.append(("started", n))
        return controls

    return start


@pytest.mark.slow
def test_at_start_roots_not_opened_for_180_days_go_off_the_gui_thread_but_the_one_opened(
    tmp_path, qtbot, caplog
):
    """A2.9: the index and caches of every root not opened for 180 days are removed at start, on
    a thread of their own, and the App log names each; the root being opened keeps its own, though
    it isn't there and so isn't opened anew (R2.10)."""
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    base, caches, clock = roots.roots_dir(env), roots.caches_dir(env), FakeClock()
    music, old, recent = tmp_path / "Music", tmp_path / "Old", tmp_path / "Recent"
    for folder in (music, old, recent):
        folder.mkdir()
    long_ago = {f: roots.find_index(str(f), base, clock) for f in (music, old)}
    clock.advance(days=181)
    kept = roots.find_index(str(recent), base, clock)
    for found in (*long_ago.values(), kept):
        os.makedirs(os.path.join(caches, found.key, "covers"))
    shutil.rmtree(music)  # its drive unplugged: opened from the index that last opened it
    caplog.set_level("INFO")
    s = app.Session(env, clock, False, lambda: ThreadPoolExecutor(1), controls=media.start)
    s.start(str(music))
    gone = long_ago[old]
    qtbot.waitUntil(lambda: not os.path.exists(gone.folder), timeout=WAIT)
    s.close()
    assert not os.path.exists(os.path.join(caches, gone.key))
    for found in (long_ago[music], kept):
        assert os.path.exists(found.folder) and os.path.exists(os.path.join(caches, found.key))
    said = [r for r in caplog.records if "not opened for 180 days" in r.getMessage()]
    assert len(said) == 1 and str(old) in said[0].getMessage() and gone.key in said[0].getMessage()
    assert said[0].threadName == "cleanup"


def test_the_first_start_asks_and_the_folder_chosen_becomes_the_configured_root(tmp_path, qtbot):
    s, env = session(tmp_path)
    s.start(None)
    assert s.library is None and s.first is not None and s.window is s.first.window
    s.window.setGeometry(40, 50, 1100, 700)
    s.window.show()
    music = tmp_path / "Tunes"
    music.mkdir()
    first = s.first.first
    first.choose(QUrl.fromLocalFile(str(music)).toString())
    qtbot.waitUntil(lambda: first.property("step") == "pair", timeout=WAIT)  # the last step
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        first.notNow()
    assert s.first is None and s.library is not None
    assert s.library.property("root") == os.path.join("~", "Tunes")
    assert s.window.title() == "MusiKata"  # the configured root: the title doesn't name it
    assert (s.window.width(), s.window.height()) == (1100, 700) and s.window.isVisible()
    path = settings.shared_path(env)
    assert settings.load(path, str(tmp_path)).root == str(music)
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    s.close()


def test_settings_changed_on_the_first_start_are_the_main_windows_once_a_folder_is_chosen(
    tmp_path, qtbot
):
    """R13.1: what is set in the first start's Settings is kept in the shared settings at once,
    and the main window opened after a folder is chosen has it: the theme and Text size shown,
    and the rest in the file, written with the root chosen (nothing lost to that write)."""
    s, env = session(tmp_path)
    s.start(None)
    prefs = s.first.prefs
    prefs.open()
    for key, value in (("appearance.theme", "light"), ("appearance.text_size", 125),
                       ("playback.replaygain", "track"), ("online.allowed", True),
                       ("appearance.tint", False)):  # fmt: skip
        prefs.set(key, value)
    assert prefs.property("message") == ""
    path = settings.shared_path(env)
    qtbot.waitUntil(lambda: settings.load(path, str(tmp_path)).online.allowed, timeout=WAIT)
    s.window.show()
    music = tmp_path / "Tunes"
    music.mkdir()
    prefs.set("appearance.reduce_motion", "off")  # written as the root is chosen
    first = s.first.first
    first.choose(str(music))
    qtbot.waitUntil(lambda: first.property("step") == "pair", timeout=WAIT)  # the last step
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        first.notNow()
    shell = s.shell
    assert not shell.prefs.property("dark") and shell.zoom.text_size == 125
    assert scaling.scale_of(shell.window) == 1.25
    kept = settings.load(path, str(tmp_path))
    assert kept.root == str(music) and kept.appearance.theme == "light"
    assert kept.playback.replaygain == "track" and kept.online.allowed
    assert not kept.appearance.tint and kept.appearance.reduce_motion == "off"
    assert shell.prefs.state.shared["playback"]["replaygain"] == "track"
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    s.close()


def test_choose_another_folder_opens_it_in_the_windows_place_and_keeps_it(tmp_path, qtbot):
    events = []
    s, env = session(tmp_path, controls=recording(events))
    gone = tmp_path / "Music"
    s.start(str(gone))
    assert s.library.property("available") is False
    other = tmp_path / "Other"
    other.mkdir()
    old = s.shell
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        s.library.chooseRoot(str(other))
    assert s.shell is not old and s.library.property("root") == os.path.join("~", "Other")
    assert settings.load(settings.shared_path(env), str(tmp_path)).root == str(other)
    # the system's controls let go before the new window's take them (MPRIS has one name)
    assert events[:3] == [("started", 0), ("closed", 0), ("started", 2)]
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    s.close()


def test_a_root_given_for_the_run_is_named_in_the_title_and_never_kept(tmp_path, qtbot):
    s, env = session(tmp_path, given=True)
    usb = tmp_path / "usb"
    usb.mkdir()
    s.start(str(usb))
    assert s.window.title() == f"MusiKata — {os.path.join('~', 'usb')}"
    other = tmp_path / "Other"
    other.mkdir()
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        s.library.chooseRoot(str(other))
    assert s.window.title() == f"MusiKata — {os.path.join('~', 'Other')}"
    assert not os.path.exists(settings.shared_path(env))
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    s.close()


def test_a_closed_windows_objects_are_deleted_at_its_close_and_gone_without_a_collection(
    tmp_path, qtbot
):
    """A1.3: a window's bridges are deleted as it closes, on the GUI thread, whatever still refers
    to them, and nothing keeps them in a cycle, so no garbage collection, which another thread may
    start, ever frees them: after Choose another folder… (R2.10), and at the run's close."""
    collected = []
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    pool = lambda: ThreadPoolExecutor(1)  # noqa: E731
    s = app.Session(env, FakeClock(), True, pool, collect=lambda: collected.append(2))
    for name in ("usb", "Other"):
        (tmp_path / name).mkdir()
    s.start(str(tmp_path / "usb"))
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    old = s.shell
    held = [old.library, old.player, old.counts, old.controls]  # what a stray reference keeps
    gone = [weakref.ref(o) for o in (old.library, old.player, old.counts, old.controls)]
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        s.library.chooseRoot(str(tmp_path / "Other"))
    assert not any(Shiboken.isValid(o) for o in held)
    assert len(collected) == 1  # a whole collection asked for, for what else made cycles
    del old, held
    assert [r() for r in gone] == [None] * 4
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    shell = s.shell
    kept = (shell.library, shell.player, shell.counts, shell.controls, shell.waveforms, shell.now,
            shell.tints)  # fmt: skip
    gone = [weakref.ref(o) for o in kept]
    del kept
    s.close()
    assert not Shiboken.isValid(shell.library) and len(collected) == 2
    s.shell = None
    del shell
    assert [r() for r in gone] == [None] * 7


def test_the_first_starts_window_that_doesnt_load_says_so(tmp_path, monkeypatch, qapp):
    monkeypatch.setattr(app, "FIRST_QML", str(tmp_path / "Missing.qml"))
    with pytest.raises(RuntimeError, match="didn't load"):
        app.first_start({"HOME": str(tmp_path)})


def test_a_session_not_started_has_no_window(tmp_path):
    s, _ = session(tmp_path)
    with pytest.raises(AssertionError, match="hasn't started"):
        s.window  # noqa: B018
    s.close()


def test_fingerprint_says_whether_the_fpcalc_found_fingerprinted_the_file():
    """A7.3: a build's test (scripts/test-appimage.sh, test-windows.sh, test-macos.sh) runs
    --fingerprint, which runs the fpcalc beside the packages, without a window."""
    from musikata_core.online import fingerprint

    said = []
    good = b'{"duration": 20.0, "fingerprint": "AQADtEmUaEkS"}'

    def run(args, timeout, cancel):
        return fingerprint.Ran(0, good)

    assert app.fingerprint_check("/t/tone.flac", "/app/fpcalc", run, said.append) == 0
    assert said == ["tone.flac: fingerprinted by /app/fpcalc, 20 s, 12 characters"]
    assert app.fingerprint_check("/t/tone.flac", None, run, said.append) == 1
    assert said[-1] == f"tone.flac: not fingerprinted: {fingerprint.MISSING}"
    assert app.main(["--fingerprint", "/no/such/tone.flac"]) == 1  # no window: never a Qt app


def test_keys_check_says_whether_sync_keys_work_with_what_the_build_carries(monkeypatch):
    """A8.3, A8.4: a build's test (scripts/test-appimage.sh, test-windows.sh, test-macos.sh) runs
    --keys-check, which makes a key, signs and checks, reads its certificate back and loads both
    into TLS, and makes a Zeroconf on loopback, without a window: PyNaCl's compiled binding,
    cffi's backend, OpenSSL and python-zeroconf as pure Python, frozen."""
    import ssl

    from musikata_core.sync import keys

    said = []
    assert app.keys_check(said.append) == 0
    assert said[-1].startswith("keys: signed and checked with PyNaCl 1.")
    assert (
        f"the certificate loaded by {ssl.OPENSSL_VERSION}, mDNS by python-zeroconf 0." in said[-1]
    )
    assert app.options(["--keys-check"], {}).keys_check
    assert not app.options([], {}).keys_check
    assert app.main(["--keys-check"]) == 0  # no window: never a Qt app
    monkeypatch.setattr(keys, "verify", lambda *a: True)
    assert app.keys_check(said.append) == 1
    assert said[-1] == "keys: failed: ValueError: a signature didn't check as it should"
    monkeypatch.setattr(keys, "certificate_pem", lambda key: b"not a certificate")
    monkeypatch.setattr(keys, "verify", lambda public, kind, message, sig: message != b"-")
    assert app.keys_check(said.append) == 1
    assert said[-1].startswith("keys: failed: SSLError: ")
    monkeypatch.undo()
    monkeypatch.setattr(app, "_compiled", lambda folder: True)  # a Cython build's modules
    assert app.keys_check(said.append) == 1
    assert (
        said[-1] == "keys: failed: ValueError: python-zeroconf isn't the pure Python it is built as"
    )
