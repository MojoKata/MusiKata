"""The sleep timer in the running app (src/musikata/sleeptimer.py, the Player bridge's fade and
end, SleepMenu.qml, SleepSheet.qml, the bar's moon; R7.10): its choices and the one checked, the
moon's time and tooltip, a number of minutes counted down on a clock the test moves, the fade told
to the engine after the volume, the pause at the end with the volume whole again, the end of a song
or an album found in the queue and the stream ended there, a skip, a seek, a pause and the volume
moved while it fades, Custom…'s minutes, and nothing kept.

The engine is a stand-in that plays nothing (`FakeEngine`, tests/fakes.py), and the clock a fake one
(`FakeClock`): the timer is looked at (`look`) as its own timer would, after the clock is moved, so
no test waits for minutes to pass.

Why: whoever sets a sleep timer is falling asleep and won't notice it fail. One that never ends
plays all night, one that ends with the volume left at nothing greets the morning with silence,
and one that stops mid-album, or plays the next album, does what wasn't asked."""

import json
import os
import random
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import Qt
from PySide6.QtGui import QWindow
from PySide6.QtTest import QTest

from musikata import app, bridges, layout, sleeptimer, tour
from musikata.player import gain_of
from musikata_core import db
from musikata_core.audio import sleep
from musikata_core.audio.queue import ONE
from musikata_core.audio.sleep import ALBUM, SONG, TIMED, Choice

WAIT = 5_000

SONGS = [
    {"path": "LD/GH/01.flac", "title": "Tidewater", "artist": "Lumen Drift",
     "album": "Glass Harbor", "track": 1, "length": 200.0},
    {"path": "LD/GH/02.flac", "title": "Glass Harbor", "artist": "Lumen Drift",
     "album": "Glass Harbor", "track": 2, "length": 100.0},
    {"path": "LD/GH/03.flac", "title": "Breakers", "artist": "Lumen Drift",
     "album": "Glass Harbor", "track": 3, "length": 60.0},
    {"path": "MO/Kindling.mp3", "title": "Kindling", "artist": "Mara Okafor", "length": 90.0},
]  # fmt: skip


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    fill(i, SONGS)
    yield i
    i.close()


@pytest.fixture
def made(tmp_path, index, qapp):
    """A player over the index with a fake engine on a fake clock: (player, engine, clock, the
    songs' ids by file name)."""
    engine = FakeEngine()
    clock = FakeClock()
    p = bridges.Player(str(tmp_path), engine, read=index.read, rng=random.Random(5), clock=clock)
    found = {
        os.path.basename(path): i for path, i in index.read().execute("SELECT path, id FROM song")
    }
    yield p, engine, clock, found
    p.close()


def playing(qtbot, p, engine, n):
    """Until the engine was asked for its nth song and the player heard it begin."""
    qtbot.waitUntil(
        lambda: len(engine.played()) >= n and p.property("playing") and p.property("length") == 42,
        timeout=WAIT,
    )


def checked(s):
    return [c["key"] for c in s.property("choices") if c["checked"]]


def volumes(engine):
    return [a[1] for a in engine.asked if a[0] == "volume"]


def last_volume(engine):
    """The gain the engine was last told, or None."""
    told = volumes(engine)
    return told[-1] if told else None


# ---------- the words (plain functions) ----------


def test_the_menu_offers_r7_10s_choices_in_order_the_one_running_checked():
    assert [(c["key"], c["text"]) for c in sleeptimer.menu(None)] == [
        ("15", "15 minutes"), ("30", "30 minutes"), ("45", "45 minutes"), ("60", "60 minutes"),
        ("custom", "Custom…"), ("song", "End of this song"), ("album", "End of this album"),
        ("off", "Off"),
    ]  # fmt: skip
    assert [c["key"] for c in sleeptimer.menu(None) if c["checked"]] == ["off"]
    assert [c["key"] for c in sleeptimer.menu(Choice(TIMED, 45)) if c["checked"]] == ["45"]
    custom = Choice(TIMED, 45, custom=True)  # typed in: Custom… is checked, not 45
    assert [c["key"] for c in sleeptimer.menu(custom) if c["checked"]] == ["custom"]
    assert [c["key"] for c in sleeptimer.menu(Choice(ALBUM)) if c["checked"]] == ["album"]


def test_each_key_starts_its_choice_and_off_and_custom_start_none():
    assert sleeptimer.choice_of("30") == Choice(TIMED, 30)
    assert sleeptimer.choice_of("song") == Choice(SONG)
    assert sleeptimer.choice_of("album") == Choice(ALBUM)
    for key in ("off", "custom", "25", "nonesuch", ""):
        assert sleeptimer.choice_of(key) is None
    assert sleeptimer.key_of(None) == "off" and sleeptimer.key_of(Choice(TIMED, 60)) == "60"


def test_the_moon_says_the_time_left_rounded_up_or_a_word_and_its_tooltip_when_it_pauses():
    assert sleeptimer.left_text(Choice(TIMED, 30), 1420.0) == "23:40"
    assert sleeptimer.left_text(Choice(TIMED, 30), 1419.2) == "23:40"  # down a second at 23:39
    assert sleeptimer.left_text(Choice(TIMED, 60), 3600.0) == "1:00:00"
    assert sleeptimer.left_text(Choice(TIMED, 60), 0.4) == "0:01"
    assert sleeptimer.left_text(Choice(SONG), None) == "Song"  # one word (R3.9's rule)
    assert sleeptimer.left_text(Choice(ALBUM), None) == "Album"
    assert sleeptimer.left_text(None, 12.0) == ""
    assert sleeptimer.tip_text(Choice(TIMED, 30), "23:40") == "Playback pauses in 23:40"
    assert sleeptimer.tip_text(Choice(SONG), "3:12") == (
        "Playback pauses at the end of this song, in 3:12"
    )
    assert sleeptimer.tip_text(Choice(ALBUM), "Album") == "Playback pauses at the end of this album"
    assert sleeptimer.tip_text(None, "") == ""


def test_a_songs_album_and_length_are_read_and_one_gone_left_out(index):
    c = index.read()
    found = dict(c.execute("SELECT path, id FROM song"))
    read = sleeptimer.read_albums(c, [found["LD/GH/01.flac"], found["MO/Kindling.mp3"], 9999])
    album, length = read[found["LD/GH/01.flac"]]
    assert album is not None and length == 200.0
    assert read[found["MO/Kindling.mp3"]] == (None, 90.0)  # on no album
    assert 9999 not in read and sleeptimer.read_albums(c, []) == {}


# ---------- a number of minutes ----------


def test_minutes_fade_over_their_last_30_seconds_then_pause_and_put_the_volume_back(made, qtbot):
    p, engine, clock, ids = made
    p.setVolume(0.5)
    p.play_songs([ids["01.flac"], ids["02.flac"]], "Glass Harbor")
    playing(qtbot, p, engine, 1)
    s = p.sleep_timer
    s.choose("15")
    assert s.property("running") and checked(s) == ["15"]
    assert s.property("leftText") == "15:00" and s.property("tip") == "Playback pauses in 15:00"
    clock.advance(seconds=600)
    s.look()
    assert s.property("leftText") == "5:00"
    whole = round(gain_of(0.5), 3)
    assert volumes(engine) == [whole]  # no fade yet
    clock.advance(seconds=290)  # 10 seconds left
    s.look()
    faded = round(gain_of(0.5) * sleep.fade_gain(10.0), 3)
    qtbot.waitUntil(lambda: last_volume(engine) == faded, timeout=WAIT)
    assert 0 < faded < whole / 10
    assert p.property("volume") == 0.5  # the volume shown never moved
    clock.advance(seconds=10)
    s.look()
    qtbot.waitUntil(lambda: ("pause",) in engine.asked and last_volume(engine) == whole,
                    timeout=WAIT)  # fmt: skip
    at = engine.asked.index(("pause",))
    assert engine.asked[at - 1] == ("volume", 0.0)  # silence, then the pause, then the volume
    assert engine.asked[at + 1] == ("volume", whole)
    assert not s.property("running") and checked(s) == ["off"] and s.property("leftText") == ""
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    assert p.property("volume") == 0.5


def test_a_volume_moved_while_it_fades_is_the_one_it_fades_and_the_one_after(made, qtbot):
    p, engine, clock, ids = made
    p.play_songs([ids["01.flac"]], "")
    playing(qtbot, p, engine, 1)
    s = p.sleep_timer
    s.choose("30")
    clock.advance(seconds=1800 - 20)
    s.look()
    p.setVolume(0.8)  # the user, mid-fade
    qtbot.waitUntil(
        lambda: last_volume(engine) == round(gain_of(0.8) * sleep.fade_gain(20.0), 3),
        timeout=WAIT,
    )
    clock.advance(seconds=20)
    s.look()
    qtbot.waitUntil(lambda: last_volume(engine) == round(gain_of(0.8), 3), timeout=WAIT)
    assert p.property("volume") == 0.8


def test_minutes_run_on_through_a_pause_a_seek_and_a_skip_and_end_with_nothing_to_pause(
    made, qtbot
):
    p, engine, clock, ids = made
    p.play_songs([ids["01.flac"], ids["02.flac"]], "")
    playing(qtbot, p, engine, 1)
    s = p.sleep_timer
    s.choose("15")
    qtbot.waitUntil(lambda: engine.told == ["02.flac"], timeout=WAIT)  # minutes end no song
    clock.advance(seconds=880)
    s.look()
    p.toggle()  # paused while it fades: it fades on, on the clock
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    p.seek(5.0)
    p.next()  # paused: the next song is cued
    clock.advance(seconds=10)
    s.look()
    assert s.property("leftText") == "0:10"
    qtbot.waitUntil(lambda: last_volume(engine) == round(sleep.fade_gain(10.0), 3), timeout=WAIT)
    clock.advance(seconds=10)
    s.look()
    qtbot.waitUntil(lambda: last_volume(engine) == 1.0, timeout=WAIT)
    assert engine.asked.count(("pause",)) == 1  # the user's: nothing more to pause
    assert not s.property("running")


def test_a_timer_chosen_again_starts_over_and_off_cancels_it(made, qtbot):
    p, _, clock, _ = made
    s = p.sleep_timer
    s.choose("60")
    assert s.property("leftText") == "1:00:00"
    clock.advance(minutes=50)
    s.choose("60")
    assert s.property("leftText") == "1:00:00"
    s.choose("45")
    assert checked(s) == ["45"] and s.property("leftText") == "45:00"
    s.choose("off")
    assert not s.property("running") and checked(s) == ["off"] and s.property("tip") == ""
    s.choose("nonesuch")  # nothing
    assert not s.property("running")
    s.cancel()  # none runs: nothing changes
    assert not s.property("running")


# ---------- the end of this song or this album ----------


def test_end_of_this_song_ends_the_stream_there_and_cues_the_next_paused(made, qtbot):
    p, engine, clock, ids = made
    p.setVolume(0.5)
    p.play_songs([ids["01.flac"], ids["02.flac"]], "Glass Harbor")
    playing(qtbot, p, engine, 1)
    qtbot.waitUntil(lambda: engine.told == ["02.flac"], timeout=WAIT)
    s = p.sleep_timer
    slept = []
    p.slept.connect(lambda: slept.append(True))
    s.choose("song")
    qtbot.waitUntil(lambda: engine.told == ["02.flac", ""], timeout=WAIT)  # nothing follows it
    assert checked(s) == ["song"] and s.property("leftText") == "0:42"  # the engine's length
    engine.moved.emit(30.0)
    qtbot.waitUntil(lambda: s.property("leftText") == "0:12", timeout=WAIT)
    qtbot.waitUntil(
        lambda: last_volume(engine) == round(gain_of(0.5) * sleep.fade_gain(12.0), 3),
        timeout=WAIT,
    )
    assert s.property("tip") == "Playback pauses at the end of this song, in 0:12"
    engine.ended.emit(engine.ticket)
    qtbot.waitUntil(lambda: slept == [True], timeout=WAIT)
    assert p.property("path") == "LD/GH/02.flac" and not p.property("playing")  # cued
    assert engine.played() == ["01.flac"] and p.property("position") == 0
    assert not s.property("running") and p.property("volume") == 0.5
    qtbot.waitUntil(lambda: last_volume(engine) == round(gain_of(0.5), 3), timeout=WAIT)
    p.toggle()  # play goes on from the next song
    playing(qtbot, p, engine, 2)
    assert engine.played() == ["01.flac", "02.flac"]


def test_end_of_this_album_runs_through_its_songs_in_the_queue_and_ends_before_the_next(
    made, qtbot
):
    p, engine, clock, ids = made
    p.play_songs([ids[n] for n in ("01.flac", "02.flac", "03.flac", "Kindling.mp3")], "")
    playing(qtbot, p, engine, 1)
    s = p.sleep_timer
    s.choose("album")
    assert s.property("leftText") == "3:22"  # 0:42 of this one, then 1:40 and 1:00
    qtbot.waitUntil(lambda: engine.told == ["02.flac"], timeout=WAIT)  # its album goes on
    engine.join()
    qtbot.waitUntil(lambda: engine.told == ["02.flac", "03.flac"], timeout=WAIT)
    assert s.property("leftText") == "1:42"
    engine.join()
    qtbot.waitUntil(lambda: engine.told == ["02.flac", "03.flac", ""], timeout=WAIT)  # its last
    assert s.property("leftText") == "0:42"
    engine.ended.emit(engine.ticket)
    qtbot.waitUntil(lambda: not s.property("running"), timeout=WAIT)
    assert p.property("path") == "MO/Kindling.mp3" and not p.property("playing")
    assert engine.played() == ["01.flac"]


def test_an_album_timer_on_a_song_of_no_album_ends_with_the_song(made, qtbot):
    p, engine, _, ids = made
    p.play_songs([ids["Kindling.mp3"], ids["01.flac"]], "")
    playing(qtbot, p, engine, 1)
    qtbot.waitUntil(lambda: engine.told == ["01.flac"], timeout=WAIT)
    p.sleep_timer.choose("album")
    qtbot.waitUntil(lambda: engine.told == ["01.flac", ""], timeout=WAIT)
    assert p.sleep_timer.property("leftText") == "0:42"


def test_an_album_timer_ends_with_the_queue_and_with_the_song_repeat_one_plays_again(made, qtbot):
    p, engine, _, ids = made
    p.play_songs([ids["01.flac"], ids["02.flac"]], "")
    playing(qtbot, p, engine, 1)
    s = p.sleep_timer
    s.choose("album")
    assert s.property("leftText") == "2:22"  # the queue ends before the album does
    p.cycleRepeat()
    p.cycleRepeat()  # One
    qtbot.waitUntil(lambda: engine.told[-1] == "", timeout=WAIT)
    assert s.property("leftText") == "0:42" and p.queue.repeat == ONE
    engine.ended.emit(engine.ticket)
    qtbot.waitUntil(lambda: not s.property("running"), timeout=WAIT)
    assert p.property("path") == "LD/GH/01.flac" and not p.property("playing")  # cued again


def test_the_end_moves_with_a_skip_and_a_seek_and_a_pause_holds_it(made, qtbot):
    p, engine, _, ids = made
    p.play_songs([ids["01.flac"], ids["02.flac"], ids["03.flac"]], "")
    playing(qtbot, p, engine, 1)
    s = p.sleep_timer
    s.choose("song")
    engine.moved.emit(30.0)
    qtbot.waitUntil(lambda: last_volume(engine) == round(sleep.fade_gain(12.0), 3), timeout=WAIT)
    p.seek(5.0)  # back out of the fade: whole again
    qtbot.waitUntil(lambda: last_volume(engine) == 1.0, timeout=WAIT)
    assert s.property("leftText") == "0:37"
    p.toggle()  # paused: the time left holds
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    assert s.property("leftText") == "0:37"
    p.toggle()
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    p.next()  # skipped: the end is the new song's
    playing(qtbot, p, engine, 2)
    qtbot.waitUntil(lambda: engine.told[-1] == "" and len(engine.told) >= 3, timeout=WAIT)
    assert s.property("running") and s.property("leftText") == "0:42"
    engine.ended.emit(engine.ticket)
    qtbot.waitUntil(lambda: not s.property("running"), timeout=WAIT)
    assert p.property("path") == "LD/GH/03.flac" and engine.played() == ["01.flac", "02.flac"]


def test_a_song_timer_set_once_the_next_song_was_joined_pauses_as_it_begins(made, qtbot):
    p, engine, _, ids = made
    p.play_songs([ids["01.flac"], ids["02.flac"]], "")
    playing(qtbot, p, engine, 1)
    qtbot.waitUntil(lambda: engine.told == ["02.flac"], timeout=WAIT)
    ticket, path = engine.follower  # the device has it already
    p.sleep_timer.choose("song")
    qtbot.waitUntil(lambda: engine.told == ["02.flac", ""], timeout=WAIT)
    engine.joined.emit(ticket, path, 42.0)  # too late to keep it out: it joins
    qtbot.waitUntil(lambda: not p.sleep_timer.property("running"), timeout=WAIT)
    qtbot.waitUntil(lambda: ("stop",) in engine.asked, timeout=WAIT)
    assert p.property("path") == "LD/GH/02.flac" and not p.property("playing")


def test_a_song_timer_with_nothing_after_it_ends_with_the_queue(made, qtbot):
    p, engine, _, ids = made
    p.play_songs([ids["03.flac"]], "")
    playing(qtbot, p, engine, 1)
    p.sleep_timer.choose("song")
    engine.ended.emit(engine.ticket)
    qtbot.waitUntil(lambda: not p.sleep_timer.property("running"), timeout=WAIT)
    assert p.property("path") == "" and p.last == "ended"


def test_a_song_timer_with_no_song_says_so_in_a_word_and_waits(made, qtbot):
    p, _, _, _ = made
    s = p.sleep_timer
    s.choose("song")
    assert s.property("running") and s.property("leftText") == "Song"
    assert s.property("tip") == "Playback pauses at the end of this song"
    s.choose("album")
    assert s.property("leftText") == "Album"


# ---------- Custom… ----------


def test_custom_asks_for_whole_minutes_and_runs_them(made, qtbot):
    p, _, _, _ = made
    s = p.sleep_timer
    s.setCustomText("5")  # no sheet open: nothing
    s.submitCustom()
    assert s.property("sheet") == {} and not s.property("running")
    s.choose("custom")
    sheet = s.property("sheet")
    assert sheet["title"] == "Sleep timer" and sheet["text"] == "90" and sheet["problem"] == ""
    assert sheet["detail"] == "Pause playback after how many minutes?"
    assert sheet["hint"] == "1 to 720" and sheet["label"] == "Start"
    s.setCustomText("1.5")
    s.submitCustom()
    assert s.property("sheet")["problem"] == "Whole minutes, from 1 to 720"
    assert not s.property("running")
    s.setCustomText("20")  # typing clears it
    assert s.property("sheet")["problem"] == ""
    s.submitCustom()
    assert s.property("sheet") == {} and checked(s) == ["custom"]
    assert s.property("leftText") == "20:00"
    s.choose("custom")  # offers the minutes typed last
    assert s.property("sheet")["text"] == "20"
    s.cancelCustom()
    assert s.property("sheet") == {} and s.property("leftText") == "20:00"
    s.cancelCustom()  # closed: nothing


# ---------- never kept ----------


def test_closing_cancels_it_and_a_new_player_has_none(made, index, tmp_path, qapp):
    p, _, _, _ = made
    p.sleep_timer.choose("30")
    p.close()
    again = bridges.Player(str(tmp_path), FakeEngine(), read=index.read, clock=FakeClock())
    try:
        assert not again.sleep_timer.property("running")
        assert again.property("sleepTimer") is again.sleep_timer
    finally:
        again.close()


# ---------- the tour ----------


def test_the_tours_steps_hold_a_timer_at_its_time_and_open_the_moons_menu(made, qtbot):
    p, _, clock, _ = made
    s = p.sleep_timer
    asked = []
    s.menuRequested.connect(lambda: asked.append(True))
    s.go({"view": "album", "sleep": 1420})
    assert s.property("leftText") == "23:40" and checked(s) == ["30"] and asked == []
    clock.advance(minutes=30)
    s.look()  # held: shown at its time, never ending
    assert s.property("leftText") == "23:40" and s.property("running")
    s.go({"view": "album", "sleep": 1420, "sleepMenu": True})
    assert asked == [True]
    s.go({"view": "albums"})
    assert not s.property("running")
    s.go({"view": "albums"})  # none runs: nothing
    steps = dict(tour.STEPS)
    assert steps["N03-now-playing-queue"]["sleep"] == steps["M02-mini-player-menu"]["sleep"]
    assert steps["N09-sleep-timer"]["sleepMenu"] is True


# ---------- in the window ----------


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    s.window.show()
    s.env, s.home = env, tmp_path
    yield s
    s.close()


def items(window):
    """The window's items, never a popup's (a tooltip's, a menu's): those are passed by with the
    overlay that holds them (testing.md)."""
    found = []

    def walk(item):
        if item.inherits("QQuickOverlay"):
            return
        found.append(item)
        for child in item.childItems():
            walk(child)

    walk(window.contentItem())
    return found


def find(window, name):
    found = [i for i in items(window) if i.objectName() == name]
    return ([i for i in found if i.isVisible()] or found)[0]


def source(name):
    with open(os.path.join(os.path.dirname(app.QML), name), encoding="utf-8") as f:
        return f.read()


@pytest.mark.slow
def test_the_bars_moon_shows_the_time_left_only_while_a_timer_runs(shell, qtbot, qtlog):
    s = shell.player.sleep_timer
    moon = find(shell.window, "sleepMoon")
    assert not moon.isVisible()
    s.go({"view": "albums", "sleep": 1420})
    qtbot.waitUntil(lambda: moon.isVisible() and moon.width() > 60, timeout=WAIT)
    assert find(shell.window, "sleepLeft").property("text") == "23:40"
    shell.window.setWidth(1280)
    seek, length = find(shell.window, "seekBar"), find(shell.window, "barLength")

    def room():  # the length's box ends before the moon begins
        right = length.mapToScene(length.boundingRect().topRight()).x()
        return right <= moon.mapToScene(moon.boundingRect().topLeft()).x()

    qtbot.waitUntil(room, timeout=WAIT)
    assert seek.width() < 460  # narrowed for it
    s.go({"view": "albums"})
    qtbot.waitUntil(lambda: not moon.isVisible() and seek.width() == 460, timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_customs_sheet_shows_over_the_window_and_starts_the_minutes_typed(shell, qtbot, qtlog):
    s = shell.player.sleep_timer
    s.choose("custom")
    card = find(shell.window, "sleepSheet")
    qtbot.waitUntil(lambda: card.isVisible(), timeout=WAIT)
    field = find(shell.window, "sleepMinutes")
    qtbot.waitUntil(lambda: field.hasActiveFocus(), timeout=WAIT)
    assert shell.window.property("modal")  # the window's keys wait
    assert layout.faults(shell.window) == []
    for ch in "25":  # typed over the 90 selected
        QTest.keyClick(shell.window, ch)
    QTest.keyClick(shell.window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: not card.isVisible(), timeout=WAIT)
    assert s.property("leftText") == "25:00" and checked(s) == ["custom"]
    s.choose("custom")
    qtbot.waitUntil(lambda: card.isVisible(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not card.isVisible(), timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_the_menus_offer_it_where_r6_6_and_r15_4_say_and_custom_brings_the_window_back(
    shell, qtbot
):
    # read from the sources: a menu (a Popup) isn't touched from Python (testing.md)
    header = source("ViewHeader.qml")
    menu = header[header.index('objectName: "moreMenu"') :]
    assert 0 < menu.index('"equalizerItem"') < menu.index('"sleepItem"')
    assert 'title: qsTr("Sleep timer")' in menu
    mini = source("MiniPlayer.qml")
    names = ("miniLayout_", "miniSleep", "miniStayOnTop", "miniShowMain")
    entries = [mini.index(f'objectName: "{n}') for n in names]
    assert entries == sorted(entries)
    assert "later" not in mini[mini.index('"miniSleep"') : mini.index('"miniStayOnTop"')]
    assert "showMain()" in mini[mini.index('objectName: "miniSleepMenu"') :]
    assert find(shell.window, "header").property("sleep") is shell.player.sleep_timer
    shell.mini.open()  # the main window minimized
    qtbot.waitUntil(lambda: shell.window.visibility() == QWindow.Visibility.Minimized, timeout=WAIT)
    shell.mini.showMain()
    qtbot.waitUntil(lambda: shell.window.visibility() != QWindow.Visibility.Minimized, timeout=WAIT)
    assert shell.mini.property("opened")  # the mini player stays
    shell.mini.close()
    shell.mini.showMain()  # shown already: raised


@pytest.mark.slow
def test_nothing_of_it_is_kept_and_the_next_start_has_none(shell, qtbot, tmp_path, qapp):
    shell.player.sleep_timer.choose("30")
    shell.player.setVolume(0.4)  # something that is kept beside it, if anything were
    shell.close()
    for folder, _, files in os.walk(tmp_path):
        for name in files:
            if name.endswith(".json"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = f.read()
                assert "sleep" not in text.lower(), name
                json.loads(text)
    again = app.load(
        str(tmp_path / "Music"), shell.env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine
    )
    try:
        assert not again.player.sleep_timer.property("running")
    finally:
        again.close()
    shell.close = lambda: None  # closed already
