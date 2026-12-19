"""Now Playing (src/musikata/nowplayingview.py, NowPlayingView.qml; R11.4 to R11.4.5, R6.2.2,
R7.4): what it says of the song playing (the line over the title, the album line, the chips, the
format, Up next, the minute marks), opening and closing it from the bar's button, its cover, ‹
Library and Esc, the picker and the choice kept, each mode drawn with no QML warning and its text
in its boxes, seeking on the large waveform, and the queue's Clear and Save as playlist….

Why: Now Playing takes over the window; one that can't be closed, a picker whose choice is lost at
the next start, chips that say another song's format, or a waveform that seeks elsewhere than it is
clicked would each strand the user in it or mislead them about what they hear."""

import re
from concurrent.futures import ThreadPoolExecutor

import pytest
import tree
from fakes import FakeClock, FakeEngine
from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QWindow
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, nowplayingview, resting, tints, tour
from musikata_core import art, scanner, settings
from musikata_core.tags import AudioInfo, Tags

# ---------- what it says (plain) ----------


def test_the_line_over_the_title_names_the_track_of_its_album():
    assert nowplayingview.kicker_text(4, 10) == "Now playing · Track 4 of 10"
    assert nowplayingview.kicker_text(4, None) == "Now playing · Track 4"
    assert nowplayingview.kicker_text(None, 10) == "Now playing"


def test_the_album_line_and_the_chips_say_each_part_known():
    line = nowplayingview.album_line
    assert line("Glass Harbor", 2019, ["Electronic"]) == "Glass Harbor · 2019 · Electronic"
    assert line("", None, ["Soul", "Jazz"]) == "Soul, Jazz" and line("", None, []) == ""
    chips = nowplayingview.chips_of
    assert chips("flac", 16, 44_100, 912_000, -6.2) == [
        "FLAC", "16-bit / 44.1 kHz", "912 kbps", "ReplayGain −6.2 dB"
    ]  # fmt: skip
    assert chips("mp3", 16, 48_000, 320_000, None) == ["MP3", "48 kHz", "320 kbps"]
    assert chips("wav", None, 96_000, 0, 1.5) == ["WAV", "96 kHz", "ReplayGain +1.5 dB"]
    assert chips(None, None, None, None, 0.0) == ["ReplayGain 0.0 dB"]
    assert nowplayingview.rate_text(24, None) == "24-bit" and nowplayingview.rate_text(0, 0) == ""


def test_the_format_under_n03s_cover_is_its_depth_and_rate_or_its_bit_rate():
    fmt = nowplayingview.format_line
    assert fmt("flac", 16, 44_100, 900_000) == "FLAC 16-bit / 44.1 kHz"
    assert fmt("mp3", None, 44_100, 320_000) == "MP3 320 kbps"
    assert fmt("opus", None, 48_000, 0) == "Opus" and fmt(None, None, None, None) == ""


def test_replaygains_chip_is_the_gain_its_mode_plays_at():
    shown = nowplayingview.gain_shown
    assert shown("album", -6.2, -7.0) == -7.0 and shown("album", -6.2, None) == -6.2
    assert shown("track", -6.2, -7.0) == -6.2 and shown("off", -6.2, -7.0) is None


def test_a_radial_analyzers_gear_says_only_its_bands_and_its_kind_is_its_ring():
    assert nowplayingview.gear_text("radial_wave", 96, 3.0) == "Bands: 96"  # R11.5.3
    assert nowplayingview.gear_text("radial_ripple", 128, 6.0) == "Bands: 128"
    assert nowplayingview.gear_text("analyzer", 96, 3.0) == "Bands: 96 · Speed: 1×"
    assert [nowplayingview.radial_kind(m) for m in settings.RADIALS] == [
        "breath", "wave", "scope", "ripple"
    ]  # fmt: skip
    assert nowplayingview.radial_kind("analyzer") == "" and nowplayingview.radial_kind("x") == ""


def test_cymatics_gear_says_only_its_sand():
    assert nowplayingview.gear_text("cymatic", 96, 3.0) == "Sand: Medium"  # R11.6.3
    assert nowplayingview.gear_text("cymatic", 128, 6.0, "fine") == "Sand: Fine"
    assert nowplayingview.gear_text("cymatic", 96, 3.0, "coarse") == "Sand: Coarse"
    assert nowplayingview.gear_text("cymatic", 96, 3.0, "?") == "Sand: Medium"
    assert nowplayingview.gear_text("radial_wave", 96, 3.0, "fine") == "Bands: 96"
    assert nowplayingview.radial_kind("cymatic") == ""


def test_a_click_on_a_choice_shows_it_and_on_the_checked_one_clears_the_picker():
    assert nowplayingview.picked("waveform", "cymatic") == "cymatic"  # R11.4.5
    assert nowplayingview.picked("cymatic", "cymatic") == "none"  # the checked one: cleared
    assert nowplayingview.picked("none", "analyzer") == "analyzer"
    assert list(nowplayingview.MODES) == [
        "analyzer", "cymatic", "radial_breath", "radial_ripple", "radial_scope", "radial_wave",
        "waveform",
    ]  # fmt: skip


def test_the_analyzers_gear_says_its_bands_and_speed():
    assert nowplayingview.analyzer_text(96, 3.0) == "Bands: 96 · Speed: 1×"  # N02's
    assert nowplayingview.analyzer_text(128, 1.5) == "Bands: 128 · Speed: 2×"
    assert nowplayingview.speed_text(6.0) == "0.5×" and nowplayingview.speed_text(4) == "0.75×"
    assert nowplayingview.speed_text(7) == "0.43×"  # a hand-edited file's


def test_the_minute_marks_fall_every_minute_or_every_few_on_a_long_song():
    marks = nowplayingview.minute_marks(258.0)  # 4:18
    assert [m["text"] for m in marks] == ["0:00", "1:00", "2:00", "3:00", "4:00"]
    assert marks[1]["at"] == pytest.approx(60 / 258)
    long = nowplayingview.minute_marks(3 * 3600.0)
    assert len(long) <= nowplayingview.MARKS_AT_MOST and long[1]["text"] == "20:00"
    assert [m["text"] for m in nowplayingview.minute_marks(15 * 60.0)][:3] == [
        "0:00",
        "5:00",
        "10:00",
    ]
    assert nowplayingview.minute_marks(0) == []


# ---------- in the app ----------


def png(color):
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def songs(index, root):
    folder = root / "Lumen Drift" / "Glass Harbor"
    folder.mkdir(parents=True)
    (folder / "cover.png").write_bytes(png("#2255cc"))
    images = {"Lumen Drift/Glass Harbor": [art.Image("cover.png", 1, 1)]}
    rows = []
    for t in range(1, 6):
        tags = Tags(title=f"Song {t}", artist="Lumen Drift", album="Glass Harbor", track=t,
                    tracktotal=5, year=2019, genres=("Electronic",), rg_track_gain=-6.2,
                    rg_album_gain=-7.5, rating=t % 6)  # fmt: skip
        info = AudioInfo("flac", 200.0 + t, 912_000, 44_100, 2, 16)
        path = f"Lumen Drift/Glass Harbor/{t:02d}.flac"
        rows.append(scanner.Read(scanner.Seen(path, 10, 1), tags, info, path))
    loose = scanner.Read(scanner.Seen("Loose.mp3", 10, 1), Tags(title="Loose"),
                         AudioInfo("mp3", 61.0, 320_000, 48_000, 2), "Loose.mp3")  # fmt: skip
    rows.append(loose)
    index.write(lambda c: scanner.write_batch(c, rows, {}, images)).result()


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    settings.set_appearance(settings.shared_path(env), str(tmp_path), "PC", visualization="none")
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    songs(s.index, root)
    s.library.reload()
    s.window.show()
    s.env = env
    yield s
    s.close()


def find(shell, name):
    """The item named `name`: the one shown when there are several (Up next's queue and Now
    Playing's share their parts)."""
    return tree.one(shell.window.contentItem(), name)


def click(shell, item, x=None, y=None):
    at = item.mapToScene(QPointF(item.width() / 2 if x is None else x,
                                 item.height() / 2 if y is None else y)).toPoint()  # fmt: skip
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


def settle(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)
    shell.tints.wait()
    return shell.window.grabWindow()


@pytest.mark.slow
def test_the_song_playing_its_words_and_chips_as_the_queue_moves(shell, qtbot):
    now, p = shell.now, shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    assert now.property("details") == {}  # closed: nothing read
    now.open()
    d = now.property("details")
    assert d["kicker"] == "Now playing · Track 2 of 5" and d["title"] == "Song 2"
    assert d["artist"] == "Lumen Drift" and d["line"] == "Glass Harbor · 2019 · Electronic"
    assert d["chips"] == ["FLAC", "16-bit / 44.1 kHz", "912 kbps", "ReplayGain −7.5 dB"]
    assert d["format"] == "FLAC 16-bit / 44.1 kHz"
    assert now.property("emptyText") == ""
    p.next()
    qtbot.waitUntil(lambda: now.property("details")["title"] == "Song 3", timeout=WAIT)
    p.toggle()  # plays: the fake's 0:42 long
    qtbot.waitUntil(lambda: p.property("length") == 42, timeout=WAIT)
    assert [m["text"] for m in now.property("marks")] == ["0:00"]
    p.go({})
    p.clearQueue()


@pytest.mark.slow
def test_nothing_playing_says_so(shell):
    shell.now.open()
    assert shell.now.property("emptyText") == nowplayingview.NOTHING
    assert shell.now.property("details") == {}


@pytest.mark.slow
def test_the_picker_lists_its_seven_choices_the_current_one_checked_and_kept(shell, qtbot):
    now = shell.now
    assert now.property("mode") == "none"  # cleared, as the shared settings kept it (R11.4.5)
    assert now.property("cleared") and now.property("modeName") == "Visualization"
    assert now.property("modeIcon") == "" and now.property("pickerName") == "Visualization"
    modes = now.property("modes")
    assert [(m["name"], m["icon"], m["checked"]) for m in modes] == [
        ("3D analyzer", "cube", False), ("Cymatic", "cymatic", False),
        ("Radial breath", "radialBreath", False), ("Radial ripple", "radialRipple", False),
        ("Radial scope", "radialScope", False), ("Radial wave", "radialWave", False),
        ("Waveform", "wave", False),
    ]  # fmt: skip
    icons = tree.qml("Icons.js")  # each in the app's set; a radial one its ring with short rays
    assert all(f"\n    {m['icon']}: " in icons for m in modes)
    for name in ("radialBreath", "radialWave", "radialScope", "radialRipple"):
        drawn = re.search(rf"\n    {name}: (.*?)\n    \w+: ", icons, re.S)
        assert drawn and "spokes(10, 10, 7.4, 9.3, 8)" in drawn.group(1), name
    drawn = re.search(r"\n    cymatic: (.*?)\n", icons)  # a plate's rim, a four-lobed figure
    assert (
        drawn and "ellipse(10, 10, 8.6, 8.6)" in drawn.group(1) and "cos(4 * a)" in drawn.group(1)
    )
    kept = []
    view = nowplayingview.NowPlayingView(shell.player, None, keep=lambda **f: kept.append(f))
    view.setMode("analyzer")
    view.setMode("analyzer")  # again: nothing more
    view.setMode("3d")  # not a choice
    assert kept == [{"visualization": "analyzer"}] and view.property("modeName") == "3D analyzer"
    assert view.property("modeIcon") == "cube" and view.property("mode") == "analyzer"
    view.setMode("radial_scope")  # R11.5
    assert (
        kept[-1] == {"visualization": "radial_scope"} and view.property("modeIcon") == "radialScope"
    )
    assert view.property("radialKind") == "scope" and view.property("fills")
    assert view.property("pickerName") == "Visualization: Radial scope"
    view.choose("cymatic")  # R11.6
    assert kept[-1] == {"visualization": "cymatic"} and view.property("cymatic")
    assert view.property("fills") and view.property("radialKind") == ""
    view.choose("cymatic")  # the checked one again: cleared, and kept so
    assert kept[-1] == {"visualization": "none"} and view.property("cleared")
    assert not view.property("fills") and view.property("modeName") == "Visualization"
    view.choose("none")  # not a choice of its menu
    view.choose("waveform")
    view.clear()  # its ×
    assert [k["visualization"] for k in kept[-2:]] == ["waveform", "none"]
    view.clear()  # cleared already: nothing more
    assert kept[-1] == {"visualization": "none"} and len(kept) == 6
    assert (
        nowplayingview.NowPlayingView(shell.player, None, visualization="?").property("mode")
        == "waveform"
    )


@pytest.mark.slow
def test_the_choice_is_kept_in_the_shared_settings_on_the_keepers_thread(tmp_path, qapp, qtbot):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine, keep=True)
    try:
        assert s.now.property("mode") == "waveform"  # nothing kept yet: the default
        s.now.setMode("none")
        s.now.setBands(128)  # the analyzer's gear (R11.3.1)
        s.now.setSeconds(6.0)
        path = settings.shared_path(env)
        qtbot.waitUntil(
            lambda: (
                settings.load(path, str(tmp_path)).appearance
                == settings.Appearance("none", 128, 6.0)
            ),
            timeout=WAIT,
        )
    finally:
        s.close()


@pytest.mark.slow
@pytest.mark.parametrize("mode", ["waveform", "none", "analyzer", *settings.RADIALS, "cymatic"])
@pytest.mark.slow
def test_each_mode_loads_with_no_warning_and_its_text_in_its_boxes(shell, qtbot, qtlog, mode):
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.now.go({"nowPlaying": mode})
    assert shell.now.property("opened") and shell.now.property("mode") == mode
    settle(shell, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(shell.window) == []
    shell.now.go({})
    assert not shell.now.property("opened")


@pytest.mark.slow
def test_it_opens_its_queue_focused_with_the_keyboard_in_use_and_no_warning(shell, qtbot, qtlog):
    # With No visualization the queue takes the focus as it opens; with the keyboard in use that
    # holds its controls (R11.4.2), whose change once told QML `opened` changed too, in the middle
    # of its own `visible` binding: a binding loop (#143).
    window = shell.window
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Shift)  # the keyboard in use (R18.2)
    shell.now.setMode("none")
    shell.now.open()
    settle(shell, qtbot)
    # the queue has the focus, given as it opened, not by Tab: it holds nothing (#146)
    assert window.activeFocusItem() is not None and shell.now.rest.holds == 0
    shell.now.close()
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_analyzer_and_the_covers_bars_draw_in_the_window_while_a_song_plays(shell, qtbot):
    # both are made as Main.qml loads; they never drew there while the mini player's did (#143)
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    p.toggle()
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    shell.now.go({"nowPlaying": "analyzer"})
    analyzer = find(shell, "analyzer")
    qtbot.waitUntil(lambda: analyzer.property("running"), timeout=WAIT)
    assert p.analyzer.on
    shell.now.setMode("none")
    bars = find(shell, "coverSpectrum")
    qtbot.waitUntil(lambda: bars.property("running") and not analyzer.property("running"),
                    timeout=WAIT)  # fmt: skip
    # under it, a view with no cover of what's playing, whose bars would want the samples too
    shell.library.go({"view": "artists"})
    shell.now.close()
    qtbot.waitUntil(lambda: not p.analyzer.on, timeout=WAIT)
    p.toggle()


def test_only_the_3d_or_a_radial_analyzers_controls_rest_and_only_while_now_playing_is_open():
    assert nowplayingview.rests(True, "analyzer")
    assert all(nowplayingview.rests(True, radial) for radial in settings.RADIALS)  # R11.4.2
    assert nowplayingview.rests(True, "cymatic") and not nowplayingview.rests(False, "cymatic")
    assert not nowplayingview.rests(True, "waveform") and not nowplayingview.rests(True, "none")
    assert not nowplayingview.rests(False, "analyzer")
    assert not nowplayingview.rests(False, "radial_wave")


class Bridge(QObject):  # the Player bridge as Now Playing sees it: its song, by id
    changed = Signal()
    queueChanged = Signal()
    song = None

    def song_id(self):
        return self.song


def test_its_controls_rest_as_the_analyzer_is_chosen_and_the_song_change_shows_them(qapp):
    now = [100.0]
    player = Bridge()
    view = nowplayingview.NowPlayingView(player, None, visualization="analyzer")
    view.rest.clock = lambda: now[0]
    assert view.property("controls")  # closed: nothing rests
    view.open()
    assert view.property("controls") and view.rest.resting_in.isActive()  # shown, then at rest
    now[0] += resting.HOLD
    view.rest.resting_in.timeout.emit()
    assert not view.property("controls")
    view.setMode("waveform")  # Waveform keeps them shown
    assert view.property("controls")
    view.setMode("analyzer")  # chosen: shown for a moment
    assert view.property("controls")
    now[0] += resting.HOLD
    view.rest.update()
    assert not view.property("controls")
    player.song = 7  # the song changes: shown for a moment
    player.changed.emit()
    player.song = 8
    player.changed.emit()
    assert view.property("controls")
    view.hold(True)
    assert view.rest.holds == 1
    view.hold(False)
    assert view.property("fade") == [200, 400]
    view.set_motion("on")
    assert view.property("fade") == [0, 0]
    view.go({"nowPlaying": "analyzer", "nowRest": True})  # the tour's N11: at rest, still
    assert not view.property("controls")
    view.go({"nowPlaying": "analyzer"})  # N02: shown
    assert view.property("controls")


def test_a_tours_step_opens_the_pickers_menu_only_where_it_says(qapp):
    view = nowplayingview.NowPlayingView(Bridge(), None)
    asked = []
    view.pickerRequested.connect(asked.append)
    view.go({"nowPlaying": "radial_wave", "nowPicker": True})  # N13's
    view.go({"nowPlaying": "radial_wave", "nowRest": True})  # N17's: closed again
    view.go({"nowPicker": True})  # Now Playing closed: nothing to open
    assert asked == [True, False, False] and view.property("mode") == "radial_wave"
    source = tree.qml("NowPlayingView.qml")
    assert "function onPickerRequested(open) { if (open) pickerMenu.popup(picker, 0," in source


def test_what_holds_or_stirs_its_controls_never_says_opened_changed(qapp):
    # QML binds `visible` to `opened`, and a control taking the focus as it opens holds the
    # controls: said with `changed` too, that re-read `opened` in its own binding (a loop, #143)
    view = nowplayingview.NowPlayingView(Bridge(), None, visualization="analyzer")
    view.rest.clock = lambda: 100.0
    view.open()
    said, rested = [], []
    view.changed.connect(lambda: said.append(1))
    view.restChanged.connect(lambda: rested.append(view.property("controls")))
    view.hold(True)
    view.rest.resting_in.timeout.emit()
    view.hold(False)
    view.rest.clock = lambda: 100.0 + resting.HOLD
    view.rest.resting_in.timeout.emit()
    view.rest.stir()
    assert said == [] and rested == [False, True]
    view.close()  # closed: its controls no longer rest, so they say so too
    assert said == [1] and rested[-1] is True


def shown(item):
    return item.isVisible() and item.opacity() == 1


@pytest.mark.slow
def test_the_3d_analyzers_controls_rest_at_once_when_left_and_never_for_a_clicks_focus(
    shell, qtbot
):
    # the owner's four (#146): they stayed when held still (the volume, clicked, kept the focus
    # and any key after held them), when the pointer left the window and when another app was
    # focused, and came up while MusiKata wasn't the active app
    now = [1000.0]
    rest = shell.now.rest
    rest.clock = lambda: now[0]
    p, window = shell.player, shell.window
    p.go({"queue": "Glass Harbor", "at": 1})
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    shell.now.setMode("analyzer")
    shell.now.open()
    settle(shell, qtbot)
    bar, held = find(shell, "nowPlayingBar"), find(shell, "nowPlayingButton")
    home = held.mapToScene(QPointF(5, 5)).toPoint()  # the bar's button, where it shows
    volume = find(shell, "volume")
    click(shell, volume)  # the volume clicked: it takes the focus
    assert window.activeFocusItem() is volume
    QTest.mouseMove(window, QPointF(400, 300).toPoint())  # off the bar
    QTest.keyClick(window, Qt.Key.Key_F13)  # a key: the keyboard in use, but not by Tab
    assert rest.holds == 0
    now[0] += resting.HOLD
    rest.resting_in.timeout.emit()
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    # the pointer leaving the window over the bar: at rest at once
    QTest.mouseMove(window, QPointF(401, 300).toPoint())
    qtbot.waitUntil(lambda: held.mapToScene(QPointF(5, 5)).toPoint() == home, timeout=WAIT)
    QTest.mouseMove(window, home)
    qtbot.waitUntil(lambda: rest.holds > 0, timeout=WAIT)
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    assert rest.holds == 0
    # another app active: at rest at once; a song change while it is shows nothing
    QTest.mouseMove(window, QPointF(402, 300).toPoint())
    qtbot.waitUntil(bar.isVisible, timeout=WAIT)
    other = QWindow()
    other.resize(100, 100)
    other.show()
    other.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is other, timeout=WAIT)
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    p.next()
    qtbot.wait(50)
    assert not shell.now.property("controls")
    window.requestActivate()  # back: nothing shows them by itself
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    qtbot.wait(50)
    assert not shell.now.property("controls")
    other.close()
    p.go({})


@pytest.mark.slow
def test_the_3d_analyzer_rests_leaving_the_analyzer_and_wakes_on_a_move_or_a_key(shell, qtbot):
    now = [1000.0]
    shell.now.rest.clock = lambda: now[0]
    p, window = shell.player, shell.window
    p.go({"queue": "Glass Harbor", "at": 1})
    window.requestActivate()  # only an active window's moves and keys stir it (#146)
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    shell.now.setMode("analyzer")
    shell.now.open()
    settle(shell, qtbot)
    controls = [find(shell, n) for n in ("nowTopRow", "backToLibrary", "analyzerCard",
                                         "analyzerGear", "analyzerLabels")]  # fmt: skip
    bar, line, analyzer = (find(shell, n) for n in ("nowPlayingBar", "restProgress", "analyzer"))
    buttons = find(shell, "windowButtons")
    if shell.title_bar.property("own"):  # Linux's and Windows' own buttons fade with them
        controls.append(buttons)
    assert all(shown(c) for c in controls) and shown(bar) and not line.isVisible()
    top, height = analyzer.mapToScene(QPointF(0, 0)).y(), analyzer.height()

    def at_rest():
        now[0] += resting.HOLD  # two seconds after the mouse stops
        shell.now.rest.resting_in.timeout.emit()
        qtbot.waitUntil(lambda: not bar.isVisible() and shown(line), timeout=WAIT)

    at_rest()
    assert not any(c.isVisible() for c in controls)
    assert bar.mapToScene(QPointF(0, 0)).y() >= window.contentItem().height()  # slid away
    assert analyzer.isVisible() and analyzer.mapToScene(QPointF(0, 0)).y() == top  # its top kept
    assert analyzer.height() == pytest.approx(height + bar.height())  # grown into the bar's room
    assert line.width() == window.contentItem().width() and line.height() == 3
    done = find(shell, "restProgressDone")
    assert done.width() == pytest.approx(line.width() * p.property("progress"))
    QTest.mouseMove(window, QPointF(400, 300).toPoint())  # a mouse move: shown
    qtbot.waitUntil(lambda: all(shown(c) for c in controls) and shown(bar), timeout=WAIT)
    assert not line.isVisible() and analyzer.height() == pytest.approx(height)
    at_rest()
    QTest.keyClick(window, Qt.Key.Key_F13)  # a key press: shown
    qtbot.waitUntil(lambda: shown(bar) and shown(controls[0]), timeout=WAIT)
    # over a control, or the bar: kept, however long the mouse stays still
    for held in (find(shell, "visualizationPicker"), find(shell, "nowPlayingButton")):
        QTest.mouseMove(window, held.mapToScene(QPointF(5, 5)).toPoint())
        qtbot.waitUntil(lambda: shell.now.rest.holds > 0, timeout=WAIT)
        now[0] += 60
        shell.now.rest.resting_in.timeout.emit()
        assert shown(bar) and shown(controls[0])
        QTest.mouseMove(window, QPointF(400, 300 + now[0] % 7).toPoint())  # off it
        qtbot.waitUntil(lambda: shell.now.rest.holds == 0, timeout=WAIT)
    at_rest()
    p.next()  # the song changes: shown for a moment
    qtbot.waitUntil(lambda: shown(bar), timeout=WAIT)
    at_rest()
    shell.now.setMode("waveform")  # Waveform keeps them shown
    qtbot.waitUntil(lambda: shown(bar) and shown(controls[0]), timeout=WAIT)
    now[0] += 60
    shell.now.rest.resting_in.timeout.emit()
    assert shown(bar) and not line.isVisible()
    shell.prefs.set("appearance.reduce_motion", "on")  # at once (R18.5)
    assert shell.now.property("fade") == [0, 0]
    p.go({})


@pytest.mark.slow
def test_the_bars_button_and_cover_open_it_and_the_button_esc_and_library_close_it(shell, qtbot):
    now = shell.now
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.library.go({"view": "album", "album": "Glass Harbor"})
    view = find(shell, "nowPlaying")
    button = find(shell, "nowPlayingButton")
    settle(shell, qtbot)
    click(shell, button)
    qtbot.waitUntil(lambda: view.isVisible(), timeout=WAIT)
    assert now.property("opened") and button.property("color") != find(
        shell, "nowPlayingBar"
    ).property("color")
    click(shell, button)  # again: closed, back to the album's page
    qtbot.waitUntil(lambda: not view.isVisible(), timeout=WAIT)
    assert shell.library.property("view") == "album"
    click(shell, find(shell, "barCover"))  # the bar's cover opens it too (R11.4)
    qtbot.waitUntil(lambda: view.isVisible(), timeout=WAIT)
    qtbot.waitUntil(
        lambda: view.hasActiveFocus() or find(shell, "nowQueue").hasActiveFocus(), timeout=WAIT
    )
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)  # R11.4.4
    qtbot.waitUntil(lambda: not now.property("opened"), timeout=WAIT)
    now.open()
    settle(shell, qtbot)
    click(shell, find(shell, "backToLibrary"))
    qtbot.waitUntil(lambda: not now.property("opened"), timeout=WAIT)
    assert shell.library.property("view") == "album"
    now.toggle()
    now.toggle()
    assert not now.property("opened")
    now.close()  # closed already: nothing


@pytest.mark.slow
def test_the_pickers_menu_chooses_a_visualization_and_the_later_ones_say_so(shell, qtbot):
    now = shell.now
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    now.open()
    settle(shell, qtbot)
    assert find(shell, "visualizationPicker").isVisible()
    # its menu (a Popup: read from NowPlayingView.qml) lists the bridge's modes in order, the one
    # shown checked, each setting it
    view = tree.qml("NowPlayingView.qml")
    assert "onTapped: pickerMenu.popup(picker, 0, picker.height + 6)" in view
    names = ("chooseAnalyzer", "chooseCymatic", "chooseRadialBreath", "chooseRadialRipple",
             "chooseRadialScope", "chooseRadialWave", "chooseWaveform")  # fmt: skip
    for n, name in enumerate(names):
        item = tree.qml_item(view, name)
        assert f"mode: np.now.modes[{n}]; onTriggered: np.now.choose(mode.mode)" in item
    # by name in alphabetical order, with no lines between them (R11.4.5)
    menu = view[view.index("id: pickerMenu") : view.index("Connections {  // the tour's picker")]
    order = [menu.index(f'objectName: "{name}"') for name in names]
    assert order == sorted(order) and "RaisedSeparator" not in menu and "chooseNone" not in view
    modes = now.property("modes")
    assert [m["mode"] for m in modes] == list(nowplayingview.MODES)
    assert now.property("mode") == "none" and not any(m["checked"] for m in modes)  # cleared
    now.choose(now.property("modes")[6]["mode"])
    qtbot.waitUntil(lambda: now.property("mode") == "waveform", timeout=WAIT)
    assert [m["checked"] for m in now.property("modes")] == [False] * 6 + [True]
    assert find(shell, "waveformMode").isVisible() and not find(shell, "queueMode").isVisible()
    assert find(shell, "lyricsSwitch").property("later") == ""  # R17.3: built (lyrics.py)
    assert find(shell, "equalizerButton").property("later") == ""  # R19.2: built (equalizer.py)
    now.setMode("analyzer")
    settle(shell, qtbot)
    assert find(shell, "analyzer").isVisible() and not find(shell, "waveformMode").isVisible()


@pytest.mark.slow
def test_the_gear_lists_the_bands_and_speeds_the_current_ones_checked_and_kept(shell, qtbot):
    now = shell.now
    assert now.property("analyzerBands") == 96 and now.property("analyzerSeconds") == 3.0
    assert [(c["text"], c["checked"]) for c in now.property("bandChoices")] == [
        ("48 bands", False), ("96 bands", True), ("128 bands", False),
    ]  # fmt: skip
    assert [(c["text"], c["checked"]) for c in now.property("speedChoices")] == [
        ("0.5× · 6 s", False), ("1× · 3 s", True), ("2× · 1.5 s", False),
    ]  # fmt: skip
    kept = []
    view = nowplayingview.NowPlayingView(
        shell.player, None, keep=lambda **f: kept.append(f), bands=64, seconds=0
    )
    assert view.property("analyzerBands") == 96 and view.property("analyzerSeconds") == 3.0
    view.setBands(128)
    view.setBands(128)  # again: nothing more
    view.setBands(64)  # not a choice
    view.setSeconds(1.5)
    view.setSeconds(4.0)  # not the gear's
    assert kept == [{"analyzer_bands": 128}, {"analyzer_seconds": 1.5}]
    assert view.property("analyzerText") == "Bands: 128 · Speed: 2×"
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    now.go({"nowPlaying": "analyzer"})
    settle(shell, qtbot)
    analyzer = find(shell, "analyzer")
    assert find(shell, "analyzerCard").isVisible()  # the song's card, top left (R11.4.2)
    assert find(shell, "analyzerGear").isVisible()
    # the gear's menu (a Popup: read from NowPlayingView.qml) lists the bridge's choices, each
    # setting its value
    source = tree.qml("NowPlayingView.qml")
    assert "analyzerAgo" not in source and 'qsTr("now")' not in source  # no time words (#143)
    assert (
        'readonly property var menu: np.now.cymatic ? sandMenu : np.now.radialKind !== "" ?'
        " bandsMenu : gearMenu" in source
    )
    assert (
        "onTapped: gear.menu.popup(gear, gear.width - gear.menu.width, gear.height + 6)" in source
    )
    for n, name in enumerate(("bands48", "bands96", "bands128")):
        item = tree.qml_item(source, name)
        assert f"choice: np.now.bandChoices[{n}]" in item
        assert "onTriggered: np.now.setBands(choice.value)" in item
    for n, name in enumerate(("speedSlow", "speedNormal", "speedFast")):
        item = tree.qml_item(source, name)
        assert f"choice: np.now.speedChoices[{n}]" in item
        assert "onTriggered: np.now.setSeconds(choice.value)" in item
    now.setBands(now.property("bandChoices")[2]["value"])
    qtbot.waitUntil(lambda: analyzer.property("bands") == 128, timeout=WAIT)
    now.setSeconds(now.property("speedChoices")[0]["value"])
    qtbot.waitUntil(lambda: analyzer.property("seconds") == 6.0, timeout=WAIT)
    assert now.property("analyzerText") == "Bands: 128 · Speed: 0.5×"
    now.go({})


@pytest.mark.slow
def test_a_radial_analyzer_fills_the_view_as_the_3d_one_with_a_gear_of_only_its_bands(shell, qtbot):
    """R11.4.2, R11.5 to R11.5.3: the card and the gear as the 3D analyzer's, the gear saying and
    setting only the bands; the ring a fifth of the window's shorter side across, centered, kept as
    the bar slides away at rest while its center glides down with the view's middle; drawing
    while a song plays, stopped when paused."""
    now, p, window = shell.now, shell.player, shell.window
    clock = [1000.0]
    now.rest.clock = lambda: clock[0]
    p.go({"queue": "Glass Harbor", "at": 1})
    window.requestActivate()  # only an active window's controls rest and wake (#146)
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    now.setMode("radial_wave")
    now.open()
    settle(shell, qtbot)
    radial, bar = find(shell, "radial"), find(shell, "nowPlayingBar")
    assert radial.isVisible() and radial.property("kind") == "wave"
    assert not find(shell, "analyzer").isVisible() and not find(shell, "analyzerLabels").isVisible()
    assert find(shell, "analyzerCard").isVisible() and find(shell, "analyzerGear").isVisible()
    assert not find(shell, "nowPlayingTint").isVisible()
    assert now.property("gearText") == "Bands: 96" and radial.property("bands") == 96
    now.setBands(48)  # the shared bands (R11.3.1)
    qtbot.waitUntil(lambda: radial.property("bands") == 48, timeout=WAIT)
    assert now.property("gearText") == "Bands: 48"
    now.setMode("analyzer")
    assert now.property("gearText") == "Bands: 48 · Speed: 1×"
    now.setMode("radial_scope")
    assert radial.property("kind") == "scope" and now.property("gearText") == "Bands: 48"
    # its gear's menu (a Popup: read from NowPlayingView.qml) has the bands alone
    source = tree.qml("NowPlayingView.qml")
    menu = source[source.index("id: bandsMenu") :]
    menu = menu[: menu.index("\n        }\n")]
    for n, name in enumerate(("radialBands48", "radialBands96", "radialBands128")):
        assert f'objectName: "{name}"; choice: np.now.bandChoices[{n}]' in menu
    assert "speed" not in menu.lower()
    # the ring: a fifth of the window's shorter side across, in the view's middle (R11.5.1)
    lay = radial._parts.lay
    side = min(window.width(), window.height())
    assert lay.radius * 2 == pytest.approx(side / 5)
    assert (lay.cx, lay.cy) == (radial.width() / 2, radial.height() / 2)
    top = radial.mapToScene(QPointF(0, 0)).y()
    height = radial.height()
    clock[0] += resting.HOLD  # at rest: the bar slides away
    now.rest.resting_in.timeout.emit()
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    rested = radial._parts.lay
    assert radial.height() == pytest.approx(height + bar.height())
    assert rested.radius == lay.radius and radial.mapToScene(QPointF(0, 0)).y() == top
    assert rested.cy == pytest.approx(lay.cy + bar.height() / 2)  # its center glides down
    p.toggle()  # plays: it draws
    qtbot.waitUntil(lambda: radial.property("running") and p.analyzer.on, timeout=WAIT)
    p.toggle()  # paused: it stops, its last frame kept
    qtbot.waitUntil(lambda: not radial.property("running"), timeout=WAIT)
    now.go({})
    assert not radial.isVisible()


@pytest.mark.slow
def test_the_pickers_x_clears_it_and_cleared_it_says_visualization_muted(shell, qtbot):
    """R11.4.5: the × left of the chevron clears the picker, not opening its menu; cleared, it
    says "Visualization" in the muted color with no icon and no ×, and the song and the queue
    show (R11.4.3)."""
    now = shell.now
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    now.go({"nowPlaying": "cymatic"})
    settle(shell, qtbot)
    picker, x = find(shell, "visualizationPicker"), find(shell, "pickerClear")
    text = find(shell, "pickerText")
    assert x.isVisible() and text.property("text") == "Cymatic"
    chosen = QColor(text.property("color"))
    source = tree.qml("NowPlayingView.qml")
    clear = tree.qml_item(source, "pickerClear")
    assert 'ToolTip.text: qsTr("Clear")' in clear and "onTapped: np.now.clear()" in clear
    assert x.mapToScene(QPointF(0, 0)).x() < picker.mapToScene(QPointF(picker.width() - 27, 0)).x()
    click(shell, x)
    qtbot.waitUntil(lambda: now.property("cleared"), timeout=WAIT)
    settle(shell, qtbot)
    view = find(shell, "nowPlaying")
    assert not view.property("menuOpen")  # the × doesn't open the menu
    assert not x.isVisible() and text.property("text") == "Visualization"
    assert QColor(text.property("color")) != chosen  # muted
    assert text.property("font").weight() < 600  # not bold
    assert find(shell, "queueMode").isVisible() and not find(shell, "analyzerMode").isVisible()
    click(shell, picker)  # the picker itself opens its menu
    qtbot.waitUntil(lambda: view.property("menuOpen"), timeout=WAIT)
    now.pickerRequested.emit(False)  # closed again
    now.go({})


@pytest.mark.slow
def test_cymatic_fills_the_view_as_the_3d_analyzer_with_a_gear_of_only_its_sand(shell, qtbot):
    """R11.4.2, R11.6 to R11.6.4: the card and the gear as the 3D analyzer's, the gear saying and
    setting only the sand, kept; the figure three eighths of the window's shorter side in radius,
    in the view's middle, its sand kept as the bar slides away at rest while the center glides
    down with the view's middle; drawing while a song plays, stopped when paused."""
    now, p, window = shell.now, shell.player, shell.window
    clock = [1000.0]
    now.rest.clock = lambda: clock[0]
    p.go({"queue": "Glass Harbor", "at": 1})
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    now.setMode("cymatic")
    now.open()
    settle(shell, qtbot)
    sand, bar = find(shell, "cymatic"), find(shell, "nowPlayingBar")
    assert sand.isVisible() and not find(shell, "radial").isVisible()
    assert find(shell, "analyzerCard").isVisible() and find(shell, "analyzerGear").isVisible()
    assert (
        not find(shell, "nowPlayingTint").isVisible()
        and not find(shell, "analyzerLabels").isVisible()
    )
    assert now.property("gearText") == "Sand: Medium" and sand.property("sand") == "medium"
    assert [(c["text"], c["checked"]) for c in now.property("sandChoices")] == [
        ("Fine", False), ("Medium", True), ("Coarse", False),
    ]  # fmt: skip
    source = tree.qml("NowPlayingView.qml")
    menu = source[source.index("id: sandMenu") :]
    menu = menu[: menu.index("\n        }\n")]
    for n, name in enumerate(("sandFine", "sandMedium", "sandCoarse")):
        assert f'objectName: "{name}"; choice: np.now.sandChoices[{n}]' in menu
    assert "onTriggered: np.now.setSand(choice.value)" in menu and "band" not in menu.lower()
    medium = sand.property("grains")
    now.setSand("coarse")
    qtbot.waitUntil(lambda: sand.property("sand") == "coarse", timeout=WAIT)
    assert now.property("gearText") == "Sand: Coarse" and sand.property("grains") < medium
    # the figure: 3/8 of the window's shorter side in radius, in the view's middle (R11.6)
    where = sand._plate.place
    assert where.unit == pytest.approx(0.375 * min(window.width(), window.height()))
    assert (where.cx, where.cy) == (sand.width() / 2, sand.height() / 2)
    count = len(sand._plate.sand)
    clock[0] += resting.HOLD  # at rest: the bar slides away, the sand stays
    now.rest.resting_in.timeout.emit()
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)
    rested = sand._plate.place
    assert rested.unit == where.unit and len(sand._plate.sand) == count
    assert rested.cy == pytest.approx(where.cy + bar.height() / 2)
    p.toggle()  # plays: it draws
    qtbot.waitUntil(lambda: sand.property("running") and p.analyzer.on, timeout=WAIT)
    p.toggle()  # paused: it stops, its last frame kept
    qtbot.waitUntil(lambda: not sand.property("running"), timeout=WAIT)
    now.go({})
    assert not sand.isVisible()


def test_cymatics_cycle_pattern_is_checked_from_its_gear_and_kept(qapp):
    """R11.6.5: the gear's Cycle pattern, unchecked to start, its tooltip saying what it does,
    checked and unchecked by a click and kept; the gear's box still says only the sand; Settings'
    Cymatic cycle, 15 seconds to start, kept when it is one of 10, 15, 30 and 60."""
    kept = []
    view = nowplayingview.NowPlayingView(Bridge(), None, keep=lambda **f: kept.append(f))
    assert not view.property("cycle") and view.property("cycleSeconds") == 15
    assert view.property("cycleChoice") == {
        "text": "Cycle pattern", "tip": "Cycle the patterns instead of follow the music",
        "checked": False,
    }  # fmt: skip
    view.toggleCycle()
    assert view.property("cycle") and view.property("cycleChoice")["checked"]
    view.setCycle(True)  # again: nothing more
    view.setMode("cymatic")
    assert view.property("gearText") == "Sand: Medium"  # its box says only the sand
    view.toggleCycle()
    assert not view.property("cycle")
    view.set_cycle_seconds(60)
    view.set_cycle_seconds(60)  # again: nothing more
    for wrong in (20, 0, True):  # not one of Settings' choices
        view.set_cycle_seconds(wrong)
    assert view.property("cycleSeconds") == 60
    assert kept == [
        {"cymatic_cycle": True}, {"visualization": "cymatic"}, {"cymatic_cycle": False},
        {"cymatic_cycle_seconds": 60},
    ]  # fmt: skip
    read = nowplayingview.NowPlayingView(Bridge(), None, cycle=True, every=30)
    assert read.property("cycle") and read.property("cycleSeconds") == 30
    wrong = nowplayingview.NowPlayingView(Bridge(), None, cycle="yes", every=20)
    assert not wrong.property("cycle") and wrong.property("cycleSeconds") == 15


def test_cymatics_gear_has_cycle_pattern_under_the_sand_with_its_tooltip():
    """R11.6.5, R6.12: the gear's check item under the sand's choices, after a line, a click
    toggling it, its label from the view and its tooltip its choice's; Now Playing's Cymatic and
    the mini player's bound to the same setting and interval."""
    source = tree.qml("NowPlayingView.qml")
    menu = source[source.index("id: sandMenu") :]
    menu = menu[: menu.index("\n        }\n")]
    assert menu.index('"sandCoarse"') < menu.index("MenuSeparator") < menu.index('"cyclePattern"')
    item = menu[menu.index('"cyclePattern"') :].splitlines()[0]
    assert "choice: np.now.cycleChoice" in item and "onTriggered: np.now.toggleCycle()" in item
    assert "Accessible.checkable: true" in item
    setting = source[source.index("component Setting: MenuItem") :]
    setting = setting[: setting.index('Heading { label: qsTr("Bands") }')]
    assert "readonly property string tip: setting.choice.tip" in setting
    assert (
        "ToolTip.text: setting.tip" in setting and "Accessible.description: setting.tip" in setting
    )
    cymatic = source[source.index("Cymatic {  // the sand") :]
    cymatic = cymatic[: cymatic.index("\n        }\n")]
    assert "cycle: np.now.cycle" in cymatic and "cycleSeconds: np.now.cycleSeconds" in cymatic
    mini = tree.qml("MiniPlayer.qml")
    plate = mini[mini.index('objectName: "miniCymatic"') :]
    plate = plate[: plate.index("Accessible.ignored")]
    assert "cycle: miniWin.now !== null && miniWin.now.cycle" in plate
    assert "cycleSeconds: miniWin.now !== null ? miniWin.now.cycleSeconds : 15" in plate


@pytest.mark.slow
def test_cymatics_cycle_reaches_its_plate_and_carries_on_across_songs(shell, qtbot):
    """R11.6.5: the gear's Cycle pattern reaches Now Playing's Cymatic at once, starting at the
    figure on screen at Settings' interval; a new song resets nothing; unchecked, the music picks
    the figure again."""
    now, p = shell.now, shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    now.setMode("cymatic")
    now.open()
    settle(shell, qtbot)
    sand = find(shell, "cymatic")
    sand.go({"cymatic": 3})  # the figure on screen: D sharp
    now.set_cycle_seconds(10)
    now.toggleCycle()
    qtbot.waitUntil(lambda: sand.property("cycle"), timeout=WAIT)
    cycle = sand._plate.cycle
    assert cycle.figure == 3 and cycle.interval == 10.0 and sand.property("cycleSeconds") == 10
    cycle.feed(4.0)  # four seconds drawn
    first = p.song_id()
    p.go({"queue": "Glass Harbor", "at": 2})  # the next song: the cycle carries on
    qtbot.waitUntil(lambda: p.song_id() not in (None, first), timeout=WAIT)
    assert sand._plate.cycle is cycle and cycle.feed(6.0) == 4  # its first turn, ten seconds in
    now.toggleCycle()
    qtbot.waitUntil(lambda: not sand.property("cycle"), timeout=WAIT)
    assert sand._plate.cycle is None and sand._plate.leader.figure == 4
    now.go({})


def test_cymatics_sand_is_set_from_its_gear_and_kept(qapp):
    kept = []
    view = nowplayingview.NowPlayingView(Bridge(), None, keep=lambda **f: kept.append(f), sand="?")
    assert view.property("sand") == "medium"
    view.setSand("fine")
    view.setSand("fine")  # again: nothing more
    view.setSand("lumpy")  # not a choice
    assert kept == [{"cymatic_sand": "fine"}] and view.property("sand") == "fine"
    assert [c["checked"] for c in view.property("sandChoices")] == [True, False, False]
    assert nowplayingview.NowPlayingView(Bridge(), None, sand="coarse").property("sand") == "coarse"


@pytest.mark.slow
def test_clicking_and_dragging_on_the_large_waveform_seeks_there(shell, qtbot):
    """R7.4's Now Playing half (R11.4.1)."""
    p, now = shell.player, shell.now
    p.go({"queue": "Glass Harbor", "at": 1})
    now.go({"nowPlaying": "waveform"})
    p.toggle()  # plays: the fake's 0:42
    seek = find(shell, "nowSeek")
    qtbot.waitUntil(lambda: seek.property("enabled"), timeout=WAIT)
    settle(shell, qtbot)
    click(shell, seek, seek.width() / 2)
    qtbot.waitUntil(lambda: p.property("position") == pytest.approx(21.0, abs=0.2), timeout=WAIT)
    start = seek.mapToScene(QPointF(seek.width() / 4, seek.height() / 2)).toPoint()
    end = seek.mapToScene(QPointF(seek.width() * 3 / 4, seek.height() / 2)).toPoint()
    QTest.mousePress(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), start)
    QTest.mouseMove(shell.window, end)
    QTest.mouseRelease(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), end)
    qtbot.waitUntil(lambda: p.property("position") == pytest.approx(31.5, abs=0.3), timeout=WAIT)
    assert find(shell, "nowPlayTime").property("visible")


@pytest.mark.slow
def test_the_queues_clear_and_save_as_playlist_act_on_the_queue(shell, qtbot):
    p, now = shell.player, shell.now
    p.go({"queue": "Glass Harbor", "at": 1})
    now.go({"nowPlaying": "none"})
    settle(shell, qtbot)
    queue = find(shell, "nowQueue")
    assert queue.property("model") is p.property("queueList")
    click(shell, find(shell, "saveQueue"))
    qtbot.waitUntil(lambda: shell.library.property("view") == "playlist", timeout=WAIT)
    assert not now.property("opened")  # closed, so its name is edited in the sidebar (R8.3)
    assert shell.playlists.property("editing") >= 0
    now.open()
    settle(shell, qtbot)
    click(shell, find(shell, "clearQueue"))
    qtbot.waitUntil(lambda: len(p.queue) == 1, timeout=WAIT)
    assert p.property("queueList").rowCount() == 1


def queue_rows(shell, panel):
    """The ListView of Now Playing's queue `panel` ("waveQueue" or "nowQueue"), shown."""
    return tree.one(find(shell, panel), "queueRows")


def row_item(rows, i):
    """Row `i` of the queue's `rows`, as its delegate draws it; None while it isn't made."""
    content = rows.property("contentItem")
    found = [
        r
        for r in tree.walk(rows)
        if r.property("headed") is not None
        and r.property("index") == i
        and r.parentItem() is content
    ]
    return found[0] if found else None


def placed(rows):
    """Where `rows` is scrolled, from its top: its contentY past its originY."""
    return rows.property("contentY") - rows.property("originY")


@pytest.mark.slow
def test_waveform_shows_the_whole_queue_as_no_visualization_does(shell, qtbot):
    """#161: the queue at full size in N01's Up next's place, the same list as No
    visualization's, every song played above the one playing."""
    p, now = shell.player, shell.now
    p.go({"queue": "Glass Harbor", "at": 3})
    now.go({"nowPlaying": "waveform"})
    settle(shell, qtbot)
    queue = find(shell, "waveQueue")
    assert queue.isVisible() and queue.property("model") is p.property("queueList")
    assert tree.named(shell.window.contentItem(), "nowUpNext") == []  # N01's five songs gone
    about = find(shell, "nowTitle")
    assert about.mapToScene(QPointF(about.width(), 0)).x() < queue.mapToScene(QPointF(0, 0)).x()
    cover, wave = find(shell, "nowCover"), find(shell, "nowWaveformPanel")
    assert queue.height() > cover.height()  # a little taller than the cover
    assert queue.mapToScene(QPointF(0, queue.height())).y() < wave.mapToScene(QPointF(0, 0)).y()
    model = p.property("queueList")
    kinds = [model.row_of(i)["kind"] for i in range(model.rowCount())]
    assert kinds == ["played", "played", "played", "now", "next"]
    p.go({})
    p.clearQueue()


@pytest.mark.slow
def test_the_queue_opens_on_the_last_song_played_and_follows_the_song_unless_scrolled(shell, qtbot):
    """#161: it opens with the last song played just above the one playing, the heading Played
    held over it; a new song brings it back there, but not within 10 seconds of a scroll by
    hand; the heading of the group at its top stays in view within its group's room."""
    p, now = shell.player, shell.now
    p.go({"queue": "Glass Harbor", "at": 3})
    now.go({"nowPlaying": "waveform"})
    settle(shell, qtbot)
    queue = find(shell, "waveQueue")
    rows = queue_rows(shell, "waveQueue")
    model = p.property("queueList")

    def home():
        """Where the list's home is: the last song played's top a heading below the list's
        top, as far as the list scrolls."""
        last = row_item(rows, model.property("homeRow"))
        most = max(0.0, rows.property("contentHeight") - rows.height())
        want = last.y() - rows.property("originY") - (28 - last.property("headed"))
        return max(0.0, min(most, want))

    qtbot.waitUntil(lambda: placed(rows) == pytest.approx(home(), abs=1), timeout=WAIT)
    assert placed(rows) > 0  # scrolled: the songs played before it out of view above
    pinned = tree.one(queue, "queuePinned")
    assert pinned.isVisible() and pinned.property("text") == "Played"
    rows.setProperty("contentY", rows.property("originY"))  # scrolled to the top, by hand
    qtbot.waitUntil(lambda: not pinned.isVisible(), timeout=WAIT)  # every heading in its place
    p.next()  # within 10 seconds of the scroll: the list stays
    qtbot.waitUntil(lambda: model.property("homeRow") == 3, timeout=WAIT)
    qtbot.wait(100)
    assert placed(rows) == pytest.approx(0, abs=1)
    queue.setProperty("scrolledAt", queue.property("scrolledAt") - 11000)  # 11 seconds later
    p.previous()
    qtbot.waitUntil(lambda: model.property("homeRow") == 2, timeout=WAIT)
    qtbot.waitUntil(lambda: placed(rows) == pytest.approx(home(), abs=1), timeout=WAIT)
    now.close()
    rows.setProperty("contentY", rows.property("originY"))
    now.open()  # opened again: home, whatever the scroll
    settle(shell, qtbot)
    qtbot.waitUntil(lambda: placed(rows) == pytest.approx(home(), abs=1), timeout=WAIT)
    p.go({})
    p.clearQueue()


@pytest.mark.slow
def test_up_next_is_the_queue_in_its_order_pointing_down_to_its_button_closed_by_a_click_outside(
    shell, qtbot
):
    """#161: the popup the bar's queue button opens lists the queue as Now Playing does, every song
    played first, its headings held at its top as it scrolls, each with its count and time; it is
    centered over the queue button with a point down to it, has no x, and a click anywhere outside
    it closes it, but not one inside it, nor the queue button's own, which closes it once."""
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 3, "upNext": True})
    settle(shell, qtbot)
    panel = find(shell, "upNext")
    rows = tree.one(panel, "upNextRows")
    model = p.property("upNext")
    assert [model.row_of(i)["kind"] for i in range(model.rowCount())] == [
        "played", "played", "played", "now", "next",
    ]  # fmt: skip
    button, point = find(shell, "queueButton"), find(shell, "upNextPoint")
    center = button.mapToScene(QPointF(button.width() / 2, 0))
    middle = panel.mapToScene(QPointF(panel.width() / 2, panel.height()))
    assert middle.x() == pytest.approx(center.x(), abs=1) or panel.mapToScene(
        QPointF(panel.width(), 0)
    ).x() == pytest.approx(shell.window.width() - 16, abs=1)  # centered, or kept in the window
    tip = point.mapToScene(QPointF(point.width() / 2, point.height() / 2))
    assert tip.x() == pytest.approx(center.x(), abs=1)
    assert middle.y() < center.y() and center.y() - middle.y() < 20  # just above the button
    assert tree.named(shell.window.contentItem(), "closeUpNext") == []
    pinned = tree.one(panel, "upNextPinned")
    rows.setProperty("contentY", row_item(rows, 1).y() + 10)  # into the second song played
    qtbot.waitUntil(lambda: pinned.isVisible(), timeout=WAIT)
    assert pinned.property("text") == "Played" and pinned.property("count").startswith("(3 songs")
    left = QTest.mouseClick
    left(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0),
         panel.mapToScene(QPointF(panel.width() / 2, panel.height() / 2)).toPoint())  # fmt: skip
    qtbot.wait(50)
    assert panel.isVisible()  # inside: it stays
    click(shell, button)  # its button: closed, not opened again
    qtbot.waitUntil(lambda: not panel.isVisible(), timeout=WAIT)
    qtbot.wait(50)
    assert not panel.isVisible()
    click(shell, button)
    qtbot.waitUntil(lambda: panel.isVisible(), timeout=WAIT)
    left(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), QPoint(400, 300))
    qtbot.waitUntil(lambda: not panel.isVisible(), timeout=WAIT)  # outside: closed
    p.go({})
    p.clearQueue()


@pytest.mark.slow
def test_now_playings_queue_has_no_title_its_buttons_icons_and_no_panel_nor_the_waveform(
    shell, qtbot
):
    """#161: Save as playlist and Clear as icons, their tooltips saying what they do; no title,
    and no panel behind the queue or the waveform: both on the view itself."""
    p, now = shell.player, shell.now
    p.go({"queue": "Glass Harbor", "at": 3})
    now.go({"nowPlaying": "waveform"})
    settle(shell, qtbot)
    queue = find(shell, "waveQueue")
    assert queue.property("color").alpha() == 0
    assert (
        "border.color"
        not in tree.qml("UpNext.qml").split("Rectangle {\n    id: panel")[1].split("\n\n")[0]
    )
    assert find(shell, "nowWaveformPanel").property("color").alpha() == 0
    save, clear = find(shell, "saveQueue"), find(shell, "clearQueue")
    assert (save.property("tip"), clear.property("tip")) == (
        "Save the queue as a playlist", "Take every song out but the one playing",
    )  # fmt: skip
    assert save.width() == save.height() == 32 and clear.property("icon") == "clearQueue"
    words = [i.property("text") for i in tree.walk(queue) if i.property("text") is not None]
    assert "Queue" not in words and not any(str(w).startswith("Playing from") for w in words)
    p.go({})
    p.clearQueue()


@pytest.mark.slow
def test_the_cover_of_now_playing_an_album_and_a_folders_card_tint_what_is_behind_them(
    shell, qtbot
):
    """R6.2.2, R2.9.4's Cards: the cover's color behind Now Playing, an album's page and a
    folder's card; nothing for a folder without a cover."""
    blue = tints.tint_of((0x22, 0x55, 0xCC))
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.library.go({"view": "album", "album": "Glass Harbor"})
    settle(shell, qtbot)
    tint = find(shell, "albumTint")
    qtbot.waitUntil(lambda: tint.isVisible(), timeout=WAIT)
    assert tint.property("tint") == blue
    shell.now.open()
    settle(shell, qtbot)
    qtbot.waitUntil(lambda: find(shell, "nowPlayingTint").isVisible(), timeout=WAIT)
    shell.now.close()
    shell.library.go({"view": "folders", "folder": "Lumen Drift", "mode": "cards"})
    settle(shell, qtbot)

    def cards():
        return {
            i.property("name"): i.property("tint")
            for i in tree.walk(shell.window.contentItem())
            if i.property("tint") is not None and i.property("pathChip") is not None
        }

    qtbot.waitUntil(lambda: cards().get("Glass Harbor") == blue, timeout=WAIT)


@pytest.mark.slow
def test_an_album_pages_header_is_readable_over_its_tint_in_both_themes(shell, qtbot):
    """R6.2.2, R18.4: behind Back's name and the songs' count, at the page's top, where the tint is
    strongest: in the light theme it was the dark theme's, and they all but vanished."""
    prefs = shell.prefs
    shell.window.resize(1280, 800)
    for theme in ("dark", "light"):
        prefs.setTheme(theme)
        shell.library.go({"view": "album", "album": "Glass Harbor"})
        settle(shell, qtbot)
        tint = find(shell, "albumTint")
        qtbot.waitUntil(lambda t=tint: t.isVisible(), timeout=WAIT)
        settle(shell, qtbot)
        at = tint.mapToScene(QPointF(tint.width() / 2, 4)).toPoint()  # above the header's words
        behind = shell.window.grabWindow().pixelColor(at)
        levels = sorted(
            tints.luminance((c.redF(), c.greenF(), c.blueF())) + 0.05
            for c in (behind, QColor("#99a0b2" if theme == "dark" else "#545b6b"))  # Theme.muted
        )
        assert levels[1] / levels[0] >= 4.5, (theme, behind.name())
        assert behind.hsvSaturationF() > 0.05, (theme, behind.name())  # tinted, all the same


@pytest.mark.slow
def test_a_double_click_on_now_playing_plays_nothing_in_the_view_behind_it(shell, qtbot):
    """#163, R6.12.2: Now Playing covers the view it was opened from, and a double click on its
    empty space played the song row under it."""
    shell.library.go({"view": "songs"})
    shell.window.resize(1280, 800)
    settle(shell, qtbot)
    shell.now.open()
    settle(shell, qtbot)
    QTest.mouseDClick(
        shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), QPoint(400, 140)
    )
    qtbot.wait(100)  # nothing is to happen behind: a short wait, then a look
    assert not shell.player.property("playing")
