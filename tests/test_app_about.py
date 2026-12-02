"""About MusiKata and Quit MusiKata, the last items of ⋮ (R6.6; src/musikata/about.py): what the
dialog shows, worked out without Qt; the bridge's buttons; the dialog in the window, in its boxes at
both text sizes and reached by the keyboard (R6.9); and Ctrl+Q in both windows."""

import base64
import os
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from musikata import about, app, layout, windows
from musikata_core import MUSIKATA_REPO, __version__, update

WAIT = 10_000
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FPR = "ABCD 1234 ABCD 1234 ABCD  1234 ABCD 1234 ABCD 1234"


def test_the_notices_are_found_where_each_build_carries_them(tmp_path):
    """A6.6: the macOS bundle's beside the packages, Windows' beside musikata.exe (the packages
    in its _internal), the AppImage's in usr/share/licenses/musikata (the packages in
    usr/lib/musikata); none run from source."""
    mac = tmp_path / "MusiKata.app" / "Contents" / "Frameworks"
    win = tmp_path / "MusiKata" / "_internal"
    usr = tmp_path / "AppDir" / "usr"
    image = usr / "lib" / "musikata"
    for folder in (mac, win, image, usr / "share" / "licenses" / "musikata"):
        folder.mkdir(parents=True)
    (mac / about.NOTICES).write_text("notices")
    (win.parent / about.NOTICES).write_text("notices")
    (usr / "share" / "licenses" / "musikata" / about.NOTICES).write_text("notices")
    assert about.notices_file(str(mac)) == str(mac / about.NOTICES)
    assert about.notices_file(str(win)) == str(win.parent / about.NOTICES)
    assert about.notices_file(str(image)) == str(usr / "share/licenses/musikata" / about.NOTICES)
    assert about.notices_file(os.path.join(ROOT, "src")) == ""


def test_the_facts_are_the_version_the_licence_the_page_and_what_the_build_carries(tmp_path):
    packages = tmp_path / "usr" / "lib" / "musikata"
    packages.mkdir(parents=True)
    bare = about.facts_of(str(packages))
    assert bare == about.Facts(__version__, about.LICENCE, MUSIKATA_REPO, "", "")
    with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as f:
        assert "GNU GENERAL PUBLIC LICENSE" in f.read(200)
    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as f:
        assert 'license = "GPL-3.0-or-later"' in f.read()
    assert about.LICENCE == "GNU General Public License, version 3 or later"
    v4 = bytes([4]) + b"a key"
    packet = bytes([0xC6, len(v4)]) + v4
    armored = (
        "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n"
        f"{base64.b64encode(packet).decode()}\n-----END PGP PUBLIC KEY BLOCK-----\n"
    )
    (packages / update.KEY_FILE).write_text(armored)
    (tmp_path / "usr" / "share" / "licenses" / "musikata").mkdir(parents=True)
    notices = tmp_path / "usr" / "share" / "licenses" / "musikata" / about.NOTICES
    notices.write_text("notices")
    built = about.facts_of(str(packages))
    assert built.fingerprint == update.fingerprint(armored) and built.notices == str(notices)


def test_a_key_that_cant_be_read_shows_no_fingerprint_and_says_why(tmp_path, caplog):
    (tmp_path / update.KEY_FILE).write_text("not a key")
    with caplog.at_level("WARNING", logger="musikata.about"):
        assert about.facts_of(str(tmp_path)).fingerprint == ""
    assert "can't be read" in caplog.text


def test_an_address_is_shown_without_its_scheme():
    assert about.shown_address("https://github.com/MojoKata/MusiKata/") == (
        "github.com/MojoKata/MusiKata"
    )
    assert about.shown_address("github.com/x") == "github.com/x"


def test_the_bridge_opens_closes_and_opens_the_page_the_notices_and_quits(qapp):
    opened, quits = [], []
    facts = about.Facts("1.2.3", about.LICENCE, MUSIKATA_REPO, FPR, "/opt/notices.txt")
    a = about.About(facts, open_url=opened.append, quit=lambda: quits.append(1))
    seen = []
    a.changed.connect(lambda: seen.append(a.property("opened")))
    assert a.property("opened") is False
    a.open()
    a.open()
    assert a.property("opened") is True and seen == [True]
    assert a.property("version") == "Version 1.2.3" and a.property("fingerprint") == FPR
    assert a.property("licence") == about.LICENCE
    assert a.property("page") == "github.com/MojoKata/MusiKata"
    assert a.property("noticesLater") == ""
    a.openPage()
    a.openNotices()
    assert opened == [QUrl(MUSIKATA_REPO), QUrl.fromLocalFile("/opt/notices.txt")]
    a.close()
    a.close()
    assert seen == [True, False]
    a.quit()
    assert quits == [1]
    a.go({"view": "albums", "about": True})
    assert a.property("opened") is True
    a.go({"view": "albums"})
    assert a.property("opened") is False
    bare = about.About(
        about.Facts("1", about.LICENCE, MUSIKATA_REPO, "", ""), open_url=opened.append
    )
    bare.openNotices()  # none: nothing opened
    assert len(opened) == 2 and bare.property("noticesLater") == about.NO_NOTICES
    assert bare.facts.notices == ""
    assert about.About.__init__.__defaults__[1] is windows.quit_later  # quits as the last window


def test_the_more_menu_offers_about_and_quit_where_r6_6_puts_them_and_ctrl_q_quits():
    """R6.6's order, read from the source, as a menu (a Popup) isn't touched from Python
    (testing.md): Show app log, About MusiKata, Check for updates…, Quit MusiKata; Ctrl+Q in the
    window and in the mini player's."""
    header = tree.qml("ViewHeader.qml")
    menu = header[header.index('objectName: "moreMenu"') :]
    order = [
        menu.index(f'"{n}"') for n in ("showAppLog", "aboutItem", "checkForUpdates", "quitItem")
    ]
    assert order == sorted(order)
    assert re.findall(r'objectName: "(\w+)"', menu)[-1] == "quitItem"  # the menu's last
    item = tree.qml_item(menu, "aboutItem")
    assert 'qsTr("About MusiKata")' in item and "header.about.open()" in item
    item = tree.qml_item(menu, "quitItem")
    assert 'qsTr("Quit MusiKata")' in item and "header.about.quit()" in item
    main = tree.qml("Main.qml")
    assert "about: win.about" in main and "|| win.about.opened" in main
    key = tree.qml_item(main, "quitKey")
    assert 'sequence: "Ctrl+Q"' in key and "win.about.quit()" in key
    mini = tree.qml("MiniPlayer.qml")
    key = mini[mini.index('objectName: "miniQuitKey"') :].split("\n")[0]
    assert 'sequence: "Ctrl+Q"' in key and "miniWin.about.quit()" in key


@pytest.fixture
def shell(tmp_path, qapp, monkeypatch):
    def facts(packages=None):
        return about.Facts(__version__, about.LICENCE, MUSIKATA_REPO, FPR, "/opt/notices.txt")

    monkeypatch.setattr(app, "facts_of", facts)
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    s.opened, s.quits = [], []
    s.about._open_url = s.opened.append
    s.about._quit = lambda: s.quits.append(1)
    s.window.show()
    yield s
    s.close()


def _visible(s, name):
    return tree.named(s.window.contentItem(), name, visible=True)


@pytest.mark.slow
def test_the_dialog_loads_in_the_window_with_its_text_in_its_boxes_at_both_text_sizes(
    shell, qtbot, qtlog
):
    s = shell
    header = tree.one(s.window.contentItem(), "header")
    assert header.property("about") is s.about
    s.about.open()  # the menu item's call (ViewHeader.qml)
    qtbot.waitUntil(lambda: bool(_visible(s, "aboutDialog")), timeout=WAIT)
    for text_size in (100, 150):
        s.zoom.set_text_size(text_size)
        s.window.grabWindow()
        assert _visible(s, "aboutName") and _visible(s, "aboutKey") and _visible(s, "aboutNotices")
        assert tree.one(s.window.contentItem(), "aboutVersion").property("text") == (
            f"Version {__version__}"
        )
        assert layout.faults(s.window) == [], text_size
    s.zoom.set_text_size(100)
    assert not [r for r in qtlog.records if "qml" in r.message.lower()]
    s.about.close()
    qtbot.waitUntil(lambda: not _visible(s, "aboutDialog"), timeout=WAIT)


@pytest.mark.slow
def test_its_buttons_and_link_are_reached_by_tab_and_escape_closes_it(shell, qtbot):
    """R6.9's keyboard: the project's page, the notices and Close, by Tab and Enter."""
    s = shell
    s.window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is s.window, timeout=WAIT)
    s.about.open()
    qtbot.waitUntil(lambda: bool(_visible(s, "aboutDialog")), timeout=WAIT)

    def tab_to(name):
        for _ in range(20):
            QTest.keyClick(s.window, Qt.Key.Key_Tab)
            item = s.window.activeFocusItem()
            if item is not None and name in (item.objectName(), item.parentItem().objectName()):
                return item
        raise AssertionError(f"Tab never reached {name}")

    tab_to("aboutPage")
    QTest.keyClick(s.window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: s.opened == [QUrl(MUSIKATA_REPO)], timeout=WAIT)
    tab_to("aboutNotices")
    QTest.keyClick(s.window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: len(s.opened) == 2, timeout=WAIT)
    assert s.opened[1] == QUrl.fromLocalFile("/opt/notices.txt")
    tab_to("aboutClose")
    QTest.keyClick(s.window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not s.about.property("opened"), timeout=WAIT)
    s.about.open()
    qtbot.waitUntil(lambda: bool(_visible(s, "aboutDialog")), timeout=WAIT)
    QTest.keyClick(s.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not s.about.property("opened"), timeout=WAIT)


@pytest.mark.slow
def test_ctrl_q_quits_from_the_window_a_dialog_open_and_from_the_mini_player(shell, qtbot):
    s = shell
    s.window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is s.window, timeout=WAIT)
    QTest.keyClick(s.window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: s.quits == [1], timeout=WAIT)
    s.about.open()
    qtbot.waitUntil(lambda: bool(_visible(s, "aboutDialog")), timeout=WAIT)
    QTest.keyClick(s.window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: s.quits == [1, 1], timeout=WAIT)
    s.about.close()
    s.mini.open()
    qtbot.waitUntil(lambda: s.mini.property("opened"), timeout=WAIT)
    window = s.mini.window
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: s.quits == [1, 1, 1], timeout=WAIT)
    s.mini.close()
