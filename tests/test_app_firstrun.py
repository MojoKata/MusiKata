"""The first start (src/musikata/firstrun.py, qml/FirstRun.qml; R2.1, X01-first-run): a folder
dropped onto the window, chosen in the folder dialog, or the platform's music folder becomes the
root; what isn't a folder is refused with a word why; the window loads with its text in its boxes;
Ctrl+, opens Settings over it, its shared groups working and the music folder's waiting (R13.1).

Why: the first start is the one screen every user sees, and the one no later run shows again; a
drop of a file, or a music folder that isn't there yet, must not leave the user without a root."""

import os

import pytest
import tree
from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, firstrun, layout, preferences, scaling
from musikata_core import settings


def url(path):
    return QUrl.fromLocalFile(str(path))


@pytest.fixture
def first(tmp_path):
    return firstrun.FirstRun(str(tmp_path / "Music"), str(tmp_path))


def chosen(first):
    got = []
    first.chosen.connect(got.append)
    return got


def test_the_music_folder_offered_is_the_platforms_shown_from_the_home(tmp_path, first):
    assert firstrun.music_folder(str(tmp_path)) == str(tmp_path / "Music")  # own_home's HOME
    assert first.property("musicText") == f"Use {os.path.join('~', 'Music')}"


def test_a_folder_dropped_is_the_root_and_the_first_of_several(tmp_path, first):
    (tmp_path / "A").mkdir()
    (tmp_path / "B").mkdir()
    (tmp_path / "song.mp3").write_bytes(b"x")
    got = chosen(first)
    assert first.accepts([url(tmp_path / "song.mp3"), url(tmp_path / "A")])
    first.drop([url(tmp_path / "song.mp3"), url(tmp_path / "A"), url(tmp_path / "B")])
    assert got == [str(tmp_path / "A")] and first.property("error") == ""


def test_a_drop_that_holds_no_folder_says_it_wants_one(tmp_path, first):
    (tmp_path / "song.mp3").write_bytes(b"x")
    got = chosen(first)
    assert not first.accepts([url(tmp_path / "song.mp3"), "https://example.org/a"])
    first.drop([url(tmp_path / "song.mp3"), url(tmp_path / "gone")])
    assert got == [] and first.property("error") == firstrun.NOT_A_FOLDER


def test_the_folder_dialogs_choice_is_the_root(tmp_path, first):
    (tmp_path / "Tunes").mkdir()
    got = chosen(first)
    first.choose(url(tmp_path / "Tunes").toString())
    first.choose(str(tmp_path / "Tunes"))
    first.choose(url(tmp_path / "nowhere").toString())
    assert got == [str(tmp_path / "Tunes")] * 2
    assert first.property("error") == firstrun.NOT_A_FOLDER


def test_use_music_makes_the_music_folder_when_it_isnt_there(tmp_path, first):
    got = chosen(first)
    first.useMusic()
    assert got == [str(tmp_path / "Music")] and (tmp_path / "Music").is_dir()


def test_a_music_folder_that_cant_be_made_says_why(tmp_path):
    (tmp_path / "file").write_bytes(b"x")
    first = firstrun.FirstRun(str(tmp_path / "file" / "Music"), str(tmp_path))
    got = chosen(first)
    first.useMusic()
    assert got == [] and first.property("error").startswith(
        f"{os.path.join('~', 'file', 'Music')} can't be made:"
    )


@pytest.mark.slow
def test_the_first_starts_window_loads_with_its_text_in_its_boxes(tmp_path, qtbot, qtlog):
    shell = app.first_start({"HOME": str(tmp_path)})
    shell.window.show()
    for w, h in ((1280, 800), (1920, 1040), (960, 600)):
        shell.window.setWidth(w)
        shell.window.setHeight(h)
        item = shell.window.contentItem()
        qtbot.waitUntil(
            lambda w=w, h=h, item=item: (item.width(), item.height()) == (w, h), timeout=WAIT
        )
        shell.window.grabWindow()
        assert layout.faults(shell.window) == [], (w, h)
    shell.first.drop([])  # a drop with nothing in it: the error under the box
    shell.window.grabWindow()
    assert layout.faults(shell.window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    shell.close()


@pytest.mark.slow
def test_the_first_starts_zoom_keys_set_its_text_size_and_keep_it_for_the_main_window(
    tmp_path, qtbot
):
    """R18.3, R13.8: Ctrl+= (Ctrl++), Ctrl+− and Ctrl+0 step the first start's Text size as the
    main window's do, through 80, 90, 100, 110, 125, 150, 175 and 200, and keep it in the shared
    settings, where the main window opened after a folder is chosen reads it (as a new main
    window does: R13.8's test)."""
    env = {"HOME": str(tmp_path)}
    shell = app.first_start(env)
    window, path = shell.window, settings.shared_path(env)
    window.show()
    window.requestActivate()
    qtbot.waitUntil(lambda: window.isActive(), timeout=WAIT)
    ctrl = Qt.KeyboardModifier.ControlModifier
    for key, size in ((Qt.Key.Key_Equal, 110), (Qt.Key.Key_Plus, 125), (Qt.Key.Key_Minus, 110),
                      (Qt.Key.Key_0, 100), (Qt.Key.Key_Minus, 90), (Qt.Key.Key_Minus, 80),
                      (Qt.Key.Key_Minus, 80), (Qt.Key.Key_Plus, 90)):  # fmt: skip
        QTest.keyClick(window, key, ctrl)
        assert scaling.scale_of(window) == size / 100 and shell.zoom.text_size == size
        assert shell.prefs.state.shared["appearance"]["text_size"] == size  # Settings' row's
        qtbot.waitUntil(  # kept on the first start's keeping thread
            lambda s=size: settings.load(path, str(tmp_path)).appearance.text_size == s,
            timeout=WAIT,
        )
    shell.close()


def find(window, name):
    return tree.one(window.contentItem(), name)


@pytest.mark.slow
def test_ctrl_comma_opens_settings_over_the_first_start_its_folders_groups_waiting(
    tmp_path, qtbot, qtlog
):
    """R13.1, R6.9 (⌘, on macOS, Qt's Ctrl): Settings opens at General, as S04 draws it, its
    folder's rows saying they wait for one and its two switches of R20.8 shown; Appearance's
    Theme and Text size change the window at once (R6.2, R18.3); a group of the music folder's
    says it waits for one in place of its rows; every group's text is in its boxes, in both
    themes, at the mockups' size and the design point; and Esc closes it."""
    env = {"HOME": str(tmp_path)}
    shell = app.first_start(env)
    window, prefs = shell.window, shell.prefs
    window.show()
    window.requestActivate()
    qtbot.waitUntil(lambda: window.isActive(), timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: prefs.property("opened"), timeout=WAIT)
    assert prefs.property("group") == "general" and find(window, "settingsDialog").isVisible()
    assert not find(window, "dropArea").isEnabled()  # nothing is dropped behind it
    waiting = find(window, "settingsWaiting")
    qtbot.waitUntil(lambda: find(window, "row_sync.start_at_login").isVisible(), timeout=WAIT)
    assert waiting.isVisible() and waiting.property("text") == "Choose your music folder first"
    assert find(window, "row_sync.keep_running").isVisible()
    assert find(window, "pill_sync.keep_running").property("label") == "Shared"
    assert tree.named(window.contentItem(), "row_library.root", visible=True) == []
    prefs.choose("appearance")
    qtbot.waitUntil(lambda: find(window, "row_appearance.theme").isVisible(), timeout=WAIT)
    assert not waiting.isVisible()
    dark = window.color()
    prefs.setTheme("light")
    qtbot.waitUntil(lambda: window.color() != dark, timeout=WAIT)
    prefs.set("appearance.text_size", 125)
    assert scaling.scale_of(window) == 1.25
    prefs.set("appearance.text_size", 100)
    prefs.choose("tags")
    qtbot.waitUntil(lambda: waiting.isVisible(), timeout=WAIT)
    assert waiting.property("text") == "Choose your music folder first"
    assert tree.named(window.contentItem(), "row_tags.id3_version", visible=True) == []
    for theme in ("dark", "light"):
        prefs.setTheme(theme)
        for w, h in ((1280, 800), (1920, 1040)):
            window.setWidth(w)
            window.setHeight(h)
            item = window.contentItem()
            qtbot.waitUntil(
                lambda w=w, h=h, item=item: (item.width(), item.height()) == (w, h), timeout=WAIT
            )
            for group, _, _ in preferences.GROUPS:
                prefs.choose(group)
                window.grabWindow()
                assert layout.faults(window) == [], (theme, w, h, group)
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not prefs.property("opened"), timeout=WAIT)
    assert find(window, "dropArea").isEnabled()
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    shell.close()
