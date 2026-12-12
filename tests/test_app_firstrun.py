"""The first start (src/musikata/firstrun.py, qml/FirstRun.qml; R2.1, X01-first-run): a folder
dropped onto the window, chosen in the folder dialog, or the platform's music folder becomes the
root; what isn't a folder is refused with a word why; the window loads with its text in its boxes;
Ctrl+, opens Settings over it, its shared groups working and the music folder's waiting (R13.1).
Its last step (R20.10, X10-first-run-pair): shown once the folder is chosen, the root opened
behind it; Find computers turning sync on, a pick opening the panel over it, Not now and Done once
paired opening the library, an ending closed coming back to the step.

Why: the first start is the one screen every user sees, and the one no later run shows again; a
drop of a file, or a music folder that isn't there yet, must not leave the user without a root;
and a new computer pairs here before its library is anything but empty, where a pairing that
ends must leave it able to try again or go on alone."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, firstrun, layout, preferences, scaling
from musikata.sync import Sync
from musikata_core import settings
from musikata_core.sync import engine, pairing, peers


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


# ---------- the last step: pairing (R20.10, X10-first-run-pair) ----------


class Engine:
    """The sync engine as the bridge sees it: what it was asked, in order."""

    def __init__(self, config, on_state, on_reached):
        self.config, self.calls = config, []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args: self.calls.append((name, *args))


class Maker:
    def __init__(self):
        self.made = []

    def __call__(self, config, on_state, on_reached):
        self.made.append(Engine(config, on_state, on_reached))
        return self.made[-1]


LAPTOP_KEY = "f1" * 32
FOUND = (
    engine.Found("Desktop", "192.168.1.37", False, "e1" * 32),
    engine.Found("Laptop", "192.168.1.41", False, LAPTOP_KEY),
)


def state(**fields):
    snapshot = peers.Snapshot(
        True, peers.Port(peers.PortState.LISTENING, 22718), "", False, (), (), (), None, True
    )
    return engine.State(snapshot, port=22718, finding=True, **fields)


def panel(stage, calling=True, lines=()):
    title = pairing.panel_title("Laptop") if calling else "Pair with 'Laptop'?"
    words = ("cedar", "quilt", "lunar") if stage in ("words", "waiting") else ()
    over = stage in ("paired", "ended")
    return engine.Shown(calling, "Laptop", "192.168.1.41", stage, words, title=title,
                        lines=tuple(lines), over=over)  # fmt: skip


PAIRED = (
    "Paired with Laptop: 212 GB needed, 640 GB free",
    "The library arrives an album at a time.",
)
ENDED = ("The words didn't match", "Nothing changed on either computer.")


@pytest.mark.parametrize(
    ("before", "after", "ends"),
    [
        ({"open": True, "status": "paired"}, {"open": False}, True),  # Done
        ({"open": True, "status": "ended"}, {"open": False}, False),  # Close: back to the step
        ({"open": True, "status": "waiting"}, {"open": False}, False),  # Cancel
        ({"open": True, "status": "paired"}, {"open": True, "status": "paired"}, False),
        ({"open": False}, {"open": False}, False),
        ({}, {}, False),
    ],
)
def test_only_a_dialog_closed_once_paired_ends_the_first_start(before, after, ends):
    assert firstrun.paired_then_closed(before, after) is ends


def test_with_no_sync_bridge_the_step_does_nothing_but_not_now(tmp_path, qapp):
    """A root with no Sync bridge (none made: a root that can't sync): Find computers and a pick
    do nothing; Not now ends it; the folder's step ignores Not now; the tour's step shows both."""
    first = firstrun.FirstRun(str(tmp_path / "Music"), str(tmp_path))
    finished = []
    first.finished.connect(lambda: finished.append(1))
    first.notNow()  # the folder's step: nothing to end yet
    assert finished == []
    first.offer(None, str(tmp_path / "Tunes"))
    first.findComputers()
    first.pick("ab" * 32)
    first._followed()
    assert first.property("picked") == "" and first.property("sync") is None
    assert first.property("folderText") == os.path.join("~", "Tunes")
    first.notNow()
    assert finished == [1]
    first.go(None)
    assert first.property("step") == firstrun.FOLDER and first.property("folderText") == ""


@pytest.fixture
def step(tmp_path, qapp):
    """The last step over a Sync bridge whose engine is a fake, sync off as on a new computer."""
    first = firstrun.FirstRun(str(tmp_path / "Music"), str(tmp_path))
    maker = Maker()
    sync = Sync(settings.Sync(), "Studio-PC", maker, clock=FakeClock())
    finished = []
    first.finished.connect(lambda: finished.append(1))
    assert first.property("step") == firstrun.FOLDER and first.property("sync") is None
    first.offer(sync, str(tmp_path / "Music"))
    yield first, sync, maker, finished
    sync.close()


def test_the_step_shows_the_folder_and_find_computers_turns_sync_on_and_lists_them(step):
    """R20.10: the step comes after the folder, shown at its top; Find computers turns sync on
    (kept, the engine made and asked to find), and what it finds is listed under the question; a
    pick opens the panel on it, the row picked; the panel closing lets the row go."""
    first, sync, maker, finished = step
    assert first.property("step") == firstrun.PAIR and first.property("sync") is sync
    assert first.property("folderText") == os.path.join("~", "Music")
    assert maker.made == [] and not sync.config.on
    first.findComputers()
    [made] = maker.made
    assert sync.config.on and made.calls == [("start",), ("find", True)]
    sync._take(state(found=FOUND))
    assert [r["text"] for r in sync.property("pageShown")["found"]] == [
        "Desktop · 192.168.1.37", "Laptop · 192.168.1.41"
    ]  # fmt: skip
    first.pick(LAPTOP_KEY)
    assert made.calls[-1] == ("pair", LAPTOP_KEY) and first.property("picked") == LAPTOP_KEY
    sync._take(state(found=FOUND, pairing=panel("words", lines=["Check"])))
    assert sync.property("panelShown")["open"] and first.property("picked") == LAPTOP_KEY
    sync._take(state(found=FOUND))
    assert first.property("picked") == "" and finished == []


def test_not_now_ends_the_first_start_once_and_stops_finding(step):
    first, sync, maker, finished = step
    first.findComputers()
    first.notNow()
    first.notNow()
    assert finished == [1] and maker.made[0].calls[-1] == ("find", False)


def test_done_once_paired_ends_it_and_an_ending_closed_comes_back_to_the_step(step):
    """R20.10: a pairing that ends says why, and Close comes back to the step, which goes on;
    Paired then Done opens the library; a request from another computer, paired and done, too."""
    first, sync, maker, finished = step
    first.findComputers()
    sync._take(state(found=FOUND, pairing=panel("words", lines=["Check"])))
    sync._take(state(found=FOUND, pairing=panel("ended", lines=ENDED)))
    sync._take(state(found=FOUND))  # Close
    assert finished == [] and first.property("step") == firstrun.PAIR
    sync._take(state(found=FOUND, pairing=panel("waiting")))
    sync._take(state(found=FOUND, pairing=panel("paired", lines=PAIRED)))
    assert finished == []
    sync._take(state(found=FOUND))  # Done
    assert finished == [1]


def test_a_request_paired_and_done_ends_it_too(step):
    first, sync, _, finished = step
    sync._take(state(request=panel("words", False, ["x"])))
    sync._take(state(request=panel("paired", False, PAIRED)))
    sync._take(state())
    assert finished == [1]


# ---------- the last step in the session: the root behind it, then the library ----------


@pytest.fixture
def chosen_run(tmp_path, qtbot):
    """A run with nothing configured, its folder chosen: the last step shows, the root opened
    behind it with its Sync bridge's engine a fake."""
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.Session(env, FakeClock(), False, lambda: ThreadPoolExecutor(1))
    s.start(None)
    s.window.setGeometry(40, 50, 1100, 700)
    s.show()
    music = tmp_path / "Music"
    music.mkdir()
    first = s.first
    first.first.choose(str(music))
    qtbot.waitUntil(lambda: s.shell is not None, timeout=WAIT)
    s.shell.sync._make = Maker()
    yield s, first
    s.close()


def press(window, item):
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


def one(window, name):
    return tree.one(window.contentItem(), name)


@pytest.mark.slow
def test_the_folder_chosen_opens_behind_the_last_step_and_not_now_shows_it(
    tmp_path, chosen_run, qtbot, qtlog
):
    """R2.1, R20.10: the folder chosen is the configured root and opens behind the first
    start's window, scanned, whose last step asks; its text is in its boxes; Not now shows the
    library in the window's place."""
    s, first = chosen_run
    assert s.first is first and s.window is first.window and s.window.isVisible()
    assert first.first.property("step") == firstrun.PAIR and not s.released
    assert first.first.property("sync") is s.shell.sync
    assert not s.shell.window.isVisible()
    assert settings.load(settings.shared_path(s._env), str(tmp_path)).root == str(
        tmp_path / "Music"
    )
    qtbot.waitUntil(lambda: one(s.window, "pairStep").isVisible(), timeout=WAIT)
    assert one(s.window, "pairQuestion").property("text") == "Have MusiKata on another computer?"
    assert one(s.window, "pairFolderText").property("text") == os.path.join("~", "Music")
    assert not one(s.window, "dropArea").isEnabled()
    s.window.grabWindow()
    assert layout.faults(s.window) == []
    qtbot.waitUntil(lambda: not s.library.scanning, timeout=WAIT)
    shell = s.shell
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        press(s.window, one(s.window, "pairNotNow"))
    assert s.first is None and s.shell is shell and s.window is shell.window
    assert s.window.isVisible() and (s.window.width(), s.window.height()) == (1100, 700)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_find_computers_a_pick_the_panel_and_done_once_paired_open_the_library(chosen_run, qtbot):
    """R20.10, X10: Find computers turns sync on and lists what it finds under the question; a
    row clicked opens the panel over the step; an ending, closed, comes back to the step; Paired,
    then Done, opens the library; a folder given another library id is opened anew there
    (R20.11, A2.9)."""
    s, first = chosen_run
    window, b = s.window, s.shell.sync
    qtbot.waitUntil(lambda: one(window, "pairFind").isVisible(), timeout=WAIT)
    press(window, one(window, "pairFind"))
    [made] = b._make.made
    assert b.config.on and made.calls == [("start",), ("find", True)]

    def take(given):
        b._take(given)
        window.grabWindow()

    take(state(found=FOUND))
    qtbot.waitUntil(lambda: one(window, "pairFound_1").isVisible(), timeout=WAIT)
    press(window, one(window, "pairFound_1"))
    assert made.calls[-1] == ("pair", LAPTOP_KEY)
    take(state(found=FOUND, pairing=panel("words", lines=["Check"])))
    assert one(window, "pairingPanel").isVisible() and one(window, "pairFound_1").property("picked")
    assert layout.faults(window) == []
    press(window, one(window, "pairingPair"))
    assert made.calls[-1] == ("answer", engine.PAIR, 0)
    take(state(found=FOUND, pairing=panel("ended", lines=ENDED)))
    press(window, one(window, "pairingDone"))  # Close
    assert made.calls[-1] == ("answer", engine.CLOSE, 0)
    take(state(found=FOUND))
    assert not one(window, "pairingPanel").isVisible() and s.first is first
    take(state(found=FOUND, request=panel("words", False, ["x"])))
    assert one(window, "pairRequest").isVisible()  # another's request, over the step
    take(state(found=FOUND, pairing=panel("paired", lines=PAIRED)))
    assert one(window, "pairingLine").property("text") == PAIRED[0]
    assert layout.faults(window) == []
    shell = s.shell
    press(window, one(window, "pairingDone"))
    with qtbot.waitSignal(s.opened, timeout=WAIT):
        take(state(found=FOUND, index="another-library"))
    assert s.first is None and s.shell is not shell and s.window.isVisible()
    # the step left, nothing more asked; the bridge of the root opened before closed
    assert made.calls[-2:] == [("find", False), ("close",)]
    qtbot.wait(20)  # the moved bridge's signal, queued, opens nothing more
    assert s.shell is not shell and s.window.isVisible()


@pytest.mark.slow
def test_closed_on_the_last_step_with_keep_running_the_library_comes_back(chosen_run, qtbot):
    """R20.8: the window closed on the last step ends the first start, the folder kept; Open
    shows the library."""
    s, _ = chosen_run
    shell = s.shell
    s.release()
    assert s.first is None and s.released
    s.reopen()
    assert s.shell is shell and s.window is shell.window and s.window.isVisible()
