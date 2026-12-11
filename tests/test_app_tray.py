"""Running without a window (musikata.tray, R20.8, R1.8, A8.19): when the icon shows, its menu and
tooltip, a click on it, closing with Keep running on or off, Open; Tray.qml loading over the
bridge; and a session's window released and made again, and the switches followed from Settings
(app.beside)."""

from __future__ import annotations

import base64
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import FakeClock
from PySide6.QtCore import QUrl
from PySide6.QtGui import QImage
from PySide6.QtQml import QQmlComponent, QQmlEngine
from shiboken6 import Shiboken
from waits import WAIT

from musikata import app, login, tray, windows
from musikata.tray import OPEN, PAUSE, QUIT, RELEASE, Running, Tray
from musikata_core import settings

# ---------- the plain functions ----------


@pytest.mark.parametrize(
    "keep, window, shown",
    [(True, True, True), (True, False, True), (False, True, False), (False, False, True)],
)
def test_the_icon_shows_with_keep_running_on_or_while_no_window_is_open(keep, window, shown):
    """R20.8: always with the switch on, window open or not; with it off there is none (R1.8),
    but while MusiKata runs with no window at all (started at login), its one way back."""
    assert tray.shown(keep, window) is shown


def test_closing_releases_the_window_with_keep_running_on_and_quits_with_it_off():
    assert tray.on_close(True) == RELEASE and tray.on_close(False) == QUIT


@pytest.mark.parametrize(
    "syncing, paused, texts",
    [
        (False, False, ["Open", "Quit"]),
        (False, True, ["Open", "Quit"]),
        (True, False, ["Open", "Pause sync", "Quit"]),
        (True, True, ["Open", "Resume", "Quit"]),
    ],
)
def test_the_menu_is_open_pause_sync_or_resume_and_quit_pause_hidden_until_sync_runs(
    syncing, paused, texts
):
    got = tray.items(syncing, paused)
    assert [i["key"] for i in got] == [OPEN, PAUSE, QUIT]
    assert [i["text"] for i in got if i["visible"]] == texts
    assert all(len(i["text"].split()) <= 2 for i in got)  # a word or two


def test_the_tooltip_is_musikata_and_what_it_says_of_itself():
    assert tray.tooltip("") == "MusiKata"
    assert tray.tooltip("~/Music") == "MusiKata · ~/Music"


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
    t.set_window_open(False)
    assert t.property("shownNow")
    t.set_window_open(True)
    assert not t.property("shownNow")
    assert [i["text"] for i in t.property("menu") if i["visible"]] == ["Open", "Quit"]
    t.act(OPEN)
    t.act(PAUSE)  # hidden, and nothing to pause until sync runs
    t.act("nothing")
    t.act(QUIT)
    t.activated(tray.TRIGGER)
    t.activated(1)
    assert seen == ["open", "quit", "open"]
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


@pytest.mark.parametrize("keep", [False, True])
def test_started_at_login_there_is_no_window_and_the_icon_opens_it(qapp, keep):
    """R20.8: --background: no window, the icon shown either way; Open makes the window, and
    closing it then follows the switch."""
    w = World(qapp, keep=keep, window=False)
    assert w.tray.property("shownNow") and w.quit_on_close == [False]
    w.running.open()
    assert w.calls == ["reopen"] and w.tray.property("shownNow") is keep
    assert w.quit_on_close[-1] is (not keep)
    w.running.closed()
    assert w.calls[-1] == ("release" if keep else "quit")


# ---------- the session's window released and made again ----------


def session(tmp_path):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.Session(env, FakeClock(), False, lambda: ThreadPoolExecutor(1))
    return s, env


@pytest.mark.slow
def test_a_released_window_is_let_go_of_with_its_bridges_and_opens_again_on_its_root(
    tmp_path, qtbot
):
    """R20.8, A8.19: the window, its engine and its bridges closed as for quitting, what was
    playing kept (R1.8); Open makes them again over the same root and shows the window."""
    s, env = session(tmp_path)
    music = tmp_path / "Music"
    music.mkdir()
    settings.choose_root(settings.shared_path(env), str(tmp_path), str(music), "pc")
    s.start(str(music))
    s.show()
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    old = s.shell
    library = old.library
    s.release()
    assert s.released and s.shell is None and not Shiboken.isValid(library)
    s.release()  # again: nothing to let go of
    s.reopen()
    assert not s.released and s.shell is not old and s.window.isVisible()
    assert s.library.property("root") == os.path.join("~", "Music")
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    s.reopen()  # open: brought to the front, the same window
    assert s.window.isVisible()
    s.close()


@pytest.mark.slow
def test_the_first_starts_window_released_opens_again_as_the_first_start(tmp_path, qtbot):
    s, _ = session(tmp_path)
    s.start(None)
    s.show()
    first = s.first
    s.release()
    assert s.released and s.root is None
    s.reopen()
    assert s.first is not None and s.first is not first and s.window.isVisible()
    s.close()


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
