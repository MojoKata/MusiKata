"""Running without a window (musikata.tray, R20.8, R1.8, A8.19): when the icon shows, its menu and
tooltip, a click on it, closing with Keep running on or off, Open; Tray.qml loading over the
bridge; and a session's window released and made again, and the switches followed from Settings
(app.beside)."""

from __future__ import annotations

import base64
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, fill
from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaDevices
from PySide6.QtQml import QQmlComponent, QQmlEngine
from shiboken6 import Shiboken
from test_app_player import NULL, Tone
from waits import WAIT

from musikata import app, login, player, tray, windows
from musikata.tray import OPEN, PAUSE, PLAY, QUIT, RELEASE, Running, Tray
from musikata_core import settings


@pytest.fixture
def null_output(qapp):
    """The null sink, as the engine's output (test_app_player's)."""
    for device in QMediaDevices.audioOutputs():
        if bytes(device.id().data()) == NULL:
            return lambda: device
    pytest.skip("no null output (musikata_null): tier 1's container starts one")


# ---------- the plain functions ----------


def test_the_icon_shows_while_keep_running_is_on_and_only_then():
    """R20.8, R1.8: window open or not, the switch alone says."""
    assert tray.shown(True) and not tray.shown(False)


@pytest.mark.parametrize(
    "background, keep, windowless",
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
def test_started_at_login_it_opens_to_the_icon_with_keep_running_on_else_to_the_window(
    background, keep, windowless
):
    """R20.8: one login item, --background; MusiKata decides as it starts."""
    assert tray.at_login(background, keep) is windowless


def test_closing_releases_the_window_with_keep_running_on_and_quits_with_it_off():
    assert tray.on_close(True) == RELEASE and tray.on_close(False) == QUIT


@pytest.mark.parametrize(
    "playing, syncing, paused, texts",
    [
        (False, False, False, ["Open", "Play", "Quit"]),
        (True, False, False, ["Open", "Pause", "Quit"]),
        (False, False, True, ["Open", "Play", "Quit"]),
        (True, True, False, ["Open", "Pause", "Pause sync", "Quit"]),
        (False, True, True, ["Open", "Play", "Resume", "Quit"]),
    ],
)
def test_the_menu_is_open_play_or_pause_pause_sync_or_resume_and_quit(
    playing, syncing, paused, texts
):
    """R20.8: Pause sync hidden until sync runs; Play / Pause one item, a word."""
    got = tray.items(playing, syncing, paused)
    assert [i["key"] for i in got] == [OPEN, PLAY, PAUSE, QUIT]
    assert [i["text"] for i in got if i["visible"]] == texts
    assert all(len(i["text"].split()) <= 2 for i in got)  # a word or two


def test_the_tooltip_is_the_song_playing_else_musikata_and_what_it_says_of_itself():
    assert tray.tooltip("") == "MusiKata"
    assert tray.tooltip("~/Music") == "MusiKata · ~/Music"
    assert tray.song_text("Signal Fires", "Lumen Drift") == "Signal Fires · Lumen Drift"
    assert tray.song_text("Signal Fires", "") == "Signal Fires"
    assert tray.song_text("", "") == ""
    assert tray.tooltip("~/Music", "Signal Fires · Lumen Drift") == "Signal Fires · Lumen Drift"


@pytest.mark.parametrize(
    "reason, platform, opens",
    [
        (tray.TRIGGER, "linux", True),
        (tray.DOUBLE_CLICK, "linux", True),
        (tray.TRIGGER, "win32", True),
        (1, "win32", False),  # the context menu's click
        (4, "linux", False),  # the middle button
        (0, "linux", False),
        (tray.TRIGGER, "darwin", False),  # the menu bar icon's click opens its menu
        (tray.DOUBLE_CLICK, "darwin", False),
    ],
)
def test_a_click_on_the_icon_opens_the_window_but_on_macos(reason, platform, opens):
    assert tray.opens_on(reason, platform) is opens


def test_the_icon_is_a_square_png_drawn_at_the_size_asked(qapp):
    image = QImage.fromData(tray.icon_png(32))
    assert (image.width(), image.height()) == (32, 32)
    assert image.pixelColor(16, 1).alpha() == 255 and image.pixelColor(0, 0).alpha() < 255


# ---------- the bridge ----------


def test_the_bridge_says_what_shows_and_hands_on_the_menus_choices(qapp):
    t = Tray(platform="linux")
    seen = []
    t.opened.connect(lambda: seen.append("open"))
    t.quitAsked.connect(lambda: seen.append("quit"))
    t.playAsked.connect(lambda: seen.append("play"))
    t.pauseAsked.connect(lambda: seen.append("pause"))
    changes = []
    t.changed.connect(lambda: changes.append(1))
    assert not t.property("shownNow") and t.property("tip") == "MusiKata"
    t.set_keep_running(True)
    t.set_keep_running(True)  # no change, no signal
    assert t.property("shownNow") and len(changes) == 1
    t.set_state("~/Music")
    assert t.property("tip") == "MusiKata · ~/Music"
    t.set_keep_running(False)
    assert not t.property("shownNow")
    assert [i["text"] for i in t.property("menu") if i["visible"]] == ["Open", "Play", "Quit"]
    t.set_song("Signal Fires · Lumen Drift")
    t.set_song("Signal Fires · Lumen Drift")
    assert t.property("tip") == "Signal Fires · Lumen Drift"
    assert [i["text"] for i in t.property("menu") if i["visible"]] == ["Open", "Pause", "Quit"]
    t.set_song("")
    assert t.property("tip") == "MusiKata · ~/Music"
    t.act(OPEN)
    t.act(PLAY)
    t.act(PAUSE)  # hidden, and nothing to pause until sync runs
    t.act("nothing")
    t.act(QUIT)
    t.activated(tray.TRIGGER)
    t.activated(1)
    assert seen == ["open", "play", "quit", "open"]
    assert t.property("icon").startswith("data:image/png;base64,")
    t.setProperty("available", True)
    assert t.property("available")


def test_on_macos_a_click_on_the_menu_bar_icon_leaves_the_menu_to_open(qapp):
    t = Tray(platform="darwin")
    seen = []
    t.opened.connect(lambda: seen.append("open"))
    t.activated(tray.TRIGGER)
    assert seen == []


def test_tray_qml_binds_the_icon_to_the_bridge(qapp, qtbot, qtlog):
    """A8.19: Tray.qml loads in its own engine, its visibility, tooltip and icon the bridge's;
    offscreen has no tray, which it says (`available`), and no native menu, whose Qt warning is the
    one it gives."""
    t = Tray()
    t.setProperty("available", True)
    engine = tray.load_icon(t)
    (icon,) = engine.rootObjects()
    assert icon.property("visible") is False and t.property("available") is False
    assert icon.property("tooltip") == "MusiKata"
    t.set_keep_running(True)
    t.set_state("~/Music")
    assert icon.property("visible") is True and icon.property("tooltip") == "MusiKata · ~/Music"
    Shiboken.delete(engine)
    errors = [r.message for r in qtlog.records if "Tray.qml" in r.message]
    assert errors == []


def test_the_icons_data_url_loads_as_an_image(qapp, qtbot):
    t = Tray()
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(
        b"import QtQuick\nImage { property bool ok: status === Image.Ready; source: '"
        + t.property("icon").encode()
        + b"' }",
        QUrl(),
    )
    image = component.create()
    qtbot.waitUntil(lambda: image.property("ok"), timeout=WAIT)
    assert base64.b64decode(t.property("icon").partition(",")[2])[:4] == b"\x89PNG"
    Shiboken.delete(image)
    Shiboken.delete(engine)


def test_a_tray_qml_that_doesnt_load_says_so(qapp, monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(tray, "QML", str(tmp_path / "Missing.qml"))
    engine = tray.load_icon(Tray())
    assert engine.rootObjects() == [] and "didn't load" in caplog.text
    Shiboken.delete(engine)


# ---------- Running: the switch, closing and Open ----------


class World:
    """What Running is given, recorded."""

    def __init__(self, qapp, keep=False, window=True, platform="linux"):
        self.calls, self.quit_on_close = [], []
        self.tray = Tray(platform=platform)
        self.running = Running(
            self.tray,
            lambda: self.calls.append("release"),
            lambda: self.calls.append("reopen"),
            lambda: self.calls.append("show"),
            lambda: self.calls.append("quit"),
            self.quit_on_close.append,
            keep,
            window,
        )


def test_with_keep_running_off_closing_quits_and_there_is_no_icon(qapp):
    """R1.8: Qt quits as the last window closes, and the icon never shows."""
    w = World(qapp)
    assert w.quit_on_close == [True] and not w.tray.property("shownNow")
    w.running.closed()
    assert w.calls == ["quit"]


def test_with_keep_running_on_closing_releases_the_window_and_the_icon_stays(qapp):
    """R20.8: the window let go of, MusiKata running, the icon shown window open or not; a second
    close (the released window's own) does nothing; Open makes it again."""
    w = World(qapp, keep=True)
    assert w.quit_on_close == [False] and w.tray.property("shownNow")
    w.running.closed()
    assert w.calls == ["release"] and not w.running.window_open
    assert w.tray.property("shownNow")
    w.running.closed()
    assert w.calls == ["release"]
    w.tray.act(OPEN)
    assert w.calls == ["release", "reopen"] and w.running.window_open
    w.tray.act(OPEN)  # open: brought to the front
    assert w.calls == ["release", "reopen", "show"]
    w.tray.act(QUIT)
    assert w.calls[-1] == "quit"


def test_turning_keep_running_on_and_off_shows_and_hides_the_icon_and_sets_how_closing_ends(qapp):
    """R20.8: turned off, the icon goes (the window is open: the switch is in its Settings), and
    closing quits again."""
    w = World(qapp)
    w.running.set_keep_running(True)
    assert w.tray.property("shownNow") and w.quit_on_close[-1] is False
    w.running.set_keep_running(False)
    assert not w.tray.property("shownNow") and w.quit_on_close[-1] is True
    w.running.closed()
    assert w.calls == ["quit"]


def test_started_at_login_to_the_icon_open_makes_the_window(qapp):
    """R20.8: with Keep running on, started at login with no window: the icon shows, Open makes
    the window, and closing it releases it again."""
    w = World(qapp, keep=True, window=False)
    assert w.tray.property("shownNow") and w.quit_on_close == [False]
    w.running.open()
    assert w.calls == ["reopen"] and w.tray.property("shownNow")
    w.running.closed()
    assert w.calls[-1] == "release"


# ---------- the session's window released and made again ----------


def session(tmp_path):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.Session(env, FakeClock(), False, lambda: ThreadPoolExecutor(1))
    return s, env


@pytest.mark.slow
def test_a_released_window_is_let_go_of_and_made_again_over_the_same_bridges(tmp_path, qtbot):
    """R20.8, A8.19: the window and its views deleted, the bridges kept; Open makes the window
    again over them and shows it; a second release or Open of the same does nothing more."""
    s, env = session(tmp_path)
    music = tmp_path / "Music"
    music.mkdir()
    s.start(str(music))
    s.show()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    shell, library, window = s.shell, s.library, s.window
    s.release()
    assert s.released and s.shell is shell and shell.window is None
    assert not Shiboken.isValid(window) and Shiboken.isValid(library)
    del window  # its C++ object gone: what it drew, its items and its scene graph with it
    with pytest.raises(AssertionError, match="released"):
        s.window  # noqa: B018
    s.release()  # again: nothing to let go of
    s.reopen()
    assert not s.released and s.shell is shell and s.window.isVisible()
    assert s.library is library and s.library.property("root") == os.path.join("~", "Music")
    again = s.window
    s.reopen()  # open: brought to the front, the same window
    assert s.window is again and s.window.isVisible()
    s.release()
    s.close()  # closed while released: the engine and the bridges
    assert not Shiboken.isValid(library)


@pytest.mark.slow
def test_the_first_starts_window_released_opens_again_as_the_first_start(tmp_path, qtbot):
    s, _ = session(tmp_path)
    s.start(None)
    s.show()
    first = s.first
    s.release()
    assert s.released and s.root is None and s.first is None
    s.reopen()
    assert s.first is not None and s.first is not first and s.window.isVisible()
    s.close()


@pytest.mark.slow
def test_closed_with_keep_running_the_music_plays_on_and_the_window_comes_back_showing_it(
    tmp_path, qtbot, qapp, null_output
):
    """R20.8 (the owner's decision on #178): closing the window keeps the music playing, its
    position going on; the icon names the song and its Play / Pause pauses and plays it; Open
    shows the window over the song playing."""
    tone = Tone(60.0)
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.Session(env, FakeClock(), False, lambda: ThreadPoolExecutor(1),
                    playback=lambda: player.Engine(tone, null_output))  # fmt: skip
    music = tmp_path / "Music"
    music.mkdir()
    s.start(str(music))
    s.show()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    fill(s.shell.index, [{"path": "a.flac", "title": "Signal Fires", "artist": "Lumen Drift"}])
    s.library.reload()
    extra = app.beside(qapp, s, env, False, None, None, None)
    extra.running.set_keep_running(True)
    t, p = extra.tray, s.shell.player
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("playing") and p.property("position") > 0, timeout=WAIT)
    assert t.property("tip") == "Signal Fires · Lumen Drift"
    windows.close(s.window)
    qapp.lastWindowClosed.emit()  # Qt says so from exec() only, which a test doesn't run
    qtbot.waitUntil(lambda: s.released, timeout=WAIT)
    at = p.property("position")
    qtbot.waitUntil(lambda: p.property("position") > at + 0.2, timeout=WAIT)  # it plays on
    assert p.property("playing") and t.property("shownNow")
    t.act(PLAY)  # Pause
    qtbot.waitUntil(lambda: not p.property("playing"), timeout=WAIT)
    assert t.property("tip") == "MusiKata · " + os.path.join("~", "Music")
    assert [i["text"] for i in t.property("menu") if i["visible"]] == ["Open", "Play", "Quit"]
    t.act(PLAY)
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    t.act(OPEN)
    assert not s.released and s.window.isVisible() and s.shell.player is p
    (title,) = tree.named(s.window.contentItem(), "barTitle")
    assert title.property("text") == "Signal Fires"  # the bar shows what plays
    assert p.property("title") == "Signal Fires" and p.property("playing")
    extra.close()
    s.close()
    qapp.setQuitOnLastWindowClosed(True)  # Qt's own, as the other tests have it


class Edge:
    def __init__(self):
        self.on = None

    def read(self, item):
        return "x" if self.on else None

    def write(self, item):
        self.on = True

    def remove(self, item):
        self.on = False


@pytest.mark.slow
def test_the_switches_from_settings_reach_the_icon_and_the_login_item(tmp_path, qtbot, qapp):
    """R13.2, R20.8: Keep running turned on in Settings shows the icon and closing the window
    releases it; Start at login registers and unregisters MusiKata; the window's close then
    releases it, Open brings it back, and turned off, closing quits."""
    s, env = session(tmp_path)
    music = tmp_path / "Music"
    music.mkdir()
    s.start(str(music))
    s.show()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    item = login.Item(login.FILE, str(tmp_path / "autostart" / "musikata.desktop"), "x")
    edge = Edge()
    quits = []
    loaded = []

    def icon(t):
        loaded.append(t)
        return tray.load_icon(t)

    original = windows.quit_later
    windows.quit_later = lambda: quits.append(1)  # noqa: E731
    try:
        extra = app.beside(qapp, s, env, False, None, item, edge, icon)
    finally:
        windows.quit_later = original
    t = extra.tray
    assert loaded == [t] and not t.property("shownNow")
    assert t.property("tip") == "MusiKata · " + os.path.join("~", "Music")
    prefs = s.shell.prefs
    prefs.set("sync.keep_running", True)
    assert t.property("shownNow") and not qapp.quitOnLastWindowClosed()
    prefs.set("sync.start_at_login", True)
    extra.keeping.submit(lambda: None).result()
    assert edge.on is True
    windows.close(s.window)
    qapp.lastWindowClosed.emit()  # Qt says so from exec() only, which a test doesn't run
    qtbot.waitUntil(lambda: s.released, timeout=WAIT)
    assert t.property("shownNow") and quits == []
    t.act(OPEN)
    assert not s.released and s.window.isVisible()
    s.shell.prefs.set("sync.start_at_login", False)
    s.shell.prefs.set("sync.keep_running", False)
    extra.keeping.submit(lambda: None).result()
    assert edge.on is False and not t.property("shownNow") and qapp.quitOnLastWindowClosed()
    extra.close()
    s.release()
    t.act(OPEN)  # let go of: Open no longer reaches the session, whose close is its own now
    assert s.released
    s.close()
    qapp.setQuitOnLastWindowClosed(True)  # Qt's own, as the other tests have it
    kept = settings.load(settings.shared_path(env), str(tmp_path)).sync
    assert kept == settings.Sync(keep_running=False, start_at_login=False)


def test_this_musikatas_login_item_is_pythons_from_source():
    """From source, MusiKata starts at login as the Python running it with -m musikata."""
    item = app.login_item({"HOME": "/home/ana"})
    assert item is not None
    assert "musikata" in item.content and "--background" in item.content


def test_at_start_the_switch_says_what_the_system_has_registered(tmp_path):
    """R20.8: an item removed by hand reads off, and one there reads on, the shared settings kept
    so; when they agree nothing is written."""
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    path = settings.shared_path(env)
    item = login.Item(login.FILE, str(tmp_path / "a.desktop"), "x")
    edge = Edge()
    assert not app.login_at_start(env, item, edge) and not (tmp_path / "data").exists()
    edge.on = True
    assert app.login_at_start(env, item, edge)
    assert settings.load(path, str(tmp_path)).sync.start_at_login
    edge.on = False  # removed by hand
    assert not app.login_at_start(env, item, edge)
    assert not settings.load(path, str(tmp_path)).sync.start_at_login
    assert not app.login_at_start(env, None, edge)  # a platform with none
