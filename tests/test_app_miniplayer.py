"""The mini player (src/musikata/miniplayer.py, MiniPlayer.qml; R15, A1.8), a mode of MusiKata's one
window: its layouts and their limits, the window's flags in each mode, where each mode goes, snaps
and comes back onto a screen, Ctrl+F6's steps, what it says of the song, the wheel's volume, its
menu; in the app, the window turned into it from the bar's pop-out button, ⋮, F6 and
Ctrl+Shift+M and back from its menu, its icon and the keys, at each mode's own place, maximized as
it was, playback never stopped; × closing MusiKata and MusiKata opening again in the mode it
closed in; each layout drawn with no QML warning and its text in its boxes, a layout chosen, each
mode's own Stay on top, the place kept, the keys and the wheel, songs dropped on it, the last song
shown when none plays, and its visuals stopped when it can't be seen.

Why: the mini player is what the user leaves on screen while the rest of MusiKata is out of the
way. One that opens off every screen, loses its place or layout, stops the music, can't turn back
into the full-size window, comes back at the wrong size, or draws its spectrum to nobody would each
be noticed every day."""

import itertools
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
import tree
from fakes import FakeClock, FakeEngine
from PySide6.QtCore import (
    Q_ARG,
    QBuffer,
    QCoreApplication,
    QEvent,
    QMetaObject,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QGuiApplication, QImage, QMouseEvent, QWheelEvent, QWindow
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, miniplayer, palettes, resting, scaling, titlebar, tour, windows
from musikata.miniplayer import LAYOUTS, MARGIN, layout_named
from musikata_core import art, scanner, settings
from musikata_core.tags import AudioInfo, Tags

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCREEN = (0, 0, 1920, 1040)  # a screen's area, its panel left out
SECOND = (1920, 0, 1280, 1024)  # a second screen, to its right


# ---------- the layouts (R15.3) ----------


def test_the_twelve_layouts_in_r15_3s_order_at_their_default_sizes():
    # by name, in alphabetical order, with no numbers (#170)
    assert [(lay.title, lay.size) for lay in LAYOUTS] == [
        ("Analyzer", (496, 170)), ("Card", (300, 512)), ("Cover", (300, 300)),
        ("Details", (300, 240)), ("Disc", (264, 320)), ("Radial breath", (264, 320)),
        ("Radial cymatic", (264, 320)), ("Radial ripple", (264, 320)),
        ("Radial scope", (264, 320)), ("Radial wave", (264, 320)),
        ("Remote", (346, 76)), ("Strip", (576, 76)),
    ]  # fmt: skip
    assert [lay.name for lay in LAYOUTS] == list(settings.MINI_LAYOUTS)
    # the radial ones laid out as the Disc: its sizes, its limits and its corners (R15.3, M05, M06)
    disc = layout_named("disc")
    for name in settings.MINI_LAYOUTS[5:10]:
        lay = layout_named(name)
        assert name.startswith("radial_") and (lay.least, lay.most, lay.radius) == (
            disc.least, disc.most, disc.radius)  # fmt: skip
    for lay in LAYOUTS:
        assert lay.least[0] <= lay.size[0] <= lay.most[0]
        assert lay.least[1] <= lay.size[1] <= lay.most[1]
    # Cover's and Analyzer's song and controls fade out at rest (R15.4)
    assert [lay.name for lay in LAYOUTS if lay.fades] == ["analyzer", "cover"]
    assert layout_named("nonesuch").name == "card" and layout_named("disc") is disc


def test_a_size_is_held_within_its_layouts_limits():
    strip = layout_named("strip")
    assert miniplayer.fitted(strip, 2000, 300) == (strip.most[0], 76)
    assert miniplayer.fitted(strip, 10, 10) == (strip.least[0], 76)
    assert miniplayer.fitted(layout_named("cover"), 420, 420) == (420, 420)


def test_the_window_is_the_card_with_its_shadows_margin_around_it():
    assert miniplayer.window_of((100, 200, 300, 76)) == (
        100 - MARGIN, 200 - MARGIN, 300 + 2 * MARGIN, 76 + 2 * MARGIN
    )  # fmt: skip
    assert miniplayer.card_of(miniplayer.window_of((5, 6, 7, 8))) == (5, 6, 7, 8)


def test_at_a_larger_text_size_a_layout_and_its_margin_are_larger_in_the_windows_pixels():
    """R18.3: the window holds its content at the interface's scale (scaling.Zoom), so its
    sizes, limits and the shadow's margin grow with it; the corners' radius is QML's own."""
    strip = layout_named("strip")
    large = miniplayer.scaled(strip, 1.5)
    assert (large.size, large.least, large.most) == ((864, 114), (720, 114), (1500, 114))
    assert large.radius == strip.radius and large.name == "strip"
    assert miniplayer.scaled(strip, 1) is strip
    margin = round(MARGIN * 1.5)
    assert miniplayer.window_of((100, 200, 864, 114), margin) == (79, 179, 906, 156)
    assert miniplayer.card_of((79, 179, 906, 156), margin) == (100, 200, 864, 114)


# ---------- where it goes (R15.2) ----------


def test_a_layout_with_no_place_kept_opens_in_the_primary_screens_bottom_right_corner():
    card = miniplayer.place_for(layout_named("remote"), {}, [SCREEN, SECOND])
    gap = miniplayer.GAP
    assert card == (1920 - gap - 346, 1040 - gap - 76, 346, 76)
    assert miniplayer.place_for(layout_named("remote"), {}, []) == (0, 0, 346, 76)


def test_a_kept_place_opens_where_it_was_its_size_held_within_its_limits():
    kept = {"card": (2000, 100, 330, 9000)}  # on the second screen; a hand edit's height
    assert miniplayer.place_for(layout_named("card"), kept, [SCREEN, SECOND]) == (
        2000, 100, 330, layout_named("card").most[1]
    )  # fmt: skip


@pytest.mark.parametrize(
    "card, back",
    [
        ((5000, 100, 300, 300), True),  # a screen unplugged
        ((-290, 100, 300, 300), True),  # 10 pixels show: too few to take hold of
        ((-250, 100, 300, 300), False),  # 50 show
        ((1900, 1030, 300, 76), True),  # off the bottom between the screens, a corner showing
        ((100, 1000, 300, 76), False),  # 40 pixels of its height show
        ((2500, 900, 246, 76), False),  # on the second screen
    ],
)
def test_a_place_off_every_screen_comes_back_on_the_primary_one(card, back):
    found = miniplayer.on_screen(card, [SCREEN, SECOND])
    if back:
        gap = miniplayer.GAP
        assert found == (1920 - gap - card[2], 1040 - gap - card[3], card[2], card[3])
    else:
        assert found == card
    assert miniplayer.on_screen(card, []) == card


@pytest.mark.parametrize(
    "card, snapped",
    [
        ((10, 10, 300, 76), (0, 0, 300, 76)),  # near the top left: onto both edges
        ((1920 - 300 - 12, 500, 300, 76), (1620, 500, 300, 76)),  # near the right edge
        ((500, 1040 - 76 - 16, 300, 76), (500, 964, 300, 76)),  # within 16 of the bottom
        ((500, 1040 - 76 - 17, 300, 76), (500, 947, 300, 76)),  # 17 away: left
        ((-8, 500, 300, 76), (0, 500, 300, 76)),  # a little past the left edge
        ((1930, 5, 300, 76), (1920, 0, 300, 76)),  # on the second screen, near its corner
        ((400, 400, 300, 76), (400, 400, 300, 76)),  # nowhere near an edge
    ],
)
def test_the_card_snaps_to_the_edges_of_the_screen_it_is_on(card, snapped):
    assert miniplayer.snapped(card, [SCREEN, SECOND]) == snapped
    assert miniplayer.snapped(card, []) == card


def test_the_screen_a_card_is_on_is_the_one_showing_most_of_it_else_the_nearest():
    assert miniplayer.area_of((1900, 10, 300, 76), [SCREEN, SECOND]) == SECOND  # 280 of 300
    assert miniplayer.area_of((1700, 10, 300, 76), [SCREEN, SECOND]) == SCREEN  # 220 of 300
    assert miniplayer.area_of((4000, 10, 300, 76), [SCREEN, SECOND]) == SECOND  # off both
    assert miniplayer.area_of((-900, 10, 300, 76), [SCREEN, SECOND]) == SCREEN
    assert miniplayer.area_of((1, 2, 3, 4), []) == (1, 2, 3, 4)


def test_a_layout_chosen_keeps_the_corner_nearest_its_screens_and_stays_on_it():
    gap = miniplayer.GAP
    remote = (1920 - gap - 246, 1040 - gap - 76, 246, 76)  # in the bottom right corner
    card = miniplayer.switched(remote, (300, 582), [SCREEN])
    assert card == (1920 - gap - 300, 1040 - gap - 582, 300, 582)  # it grew up and to the left
    assert miniplayer.switched((40, 30, 246, 76), (300, 582), [SCREEN]) == (40, 30, 300, 582)
    # grown past the screen's top: moved down onto it
    assert miniplayer.switched((40, 30, 246, 1000), (300, 1040), [SCREEN])[1] == 0
    assert miniplayer.switched((40, 30, 246, 76), (300, 582), []) == (40, 30, 300, 582)
    assert miniplayer.inside((-50, 2000, 10, 10), SCREEN) == (0, 1030, 10, 10)


# ---------- the window's two modes (R15.1, R15.2) ----------


def test_the_window_is_frameless_as_the_mini_player_and_on_top_while_its_modes_own_is_on():
    window, frameless = Qt.WindowType.Window, Qt.WindowType.FramelessWindowHint
    on_top = Qt.WindowType.WindowStaysOnTopHint
    assert miniplayer.mode_flags(True, "linux", False) == window | frameless
    assert miniplayer.mode_flags(True, "darwin", True) == window | frameless | on_top
    assert miniplayer.mode_flags(False, "linux", False) == titlebar.flags_for("linux")
    assert miniplayer.mode_flags(False, "darwin", True) == titlebar.flags_for("darwin") | on_top
    assert miniplayer.mode_flags(False, "win32", True) & on_top
    # each mode takes its own Stay on top, never the other's
    for mini_on_top in (False, True):
        for full_on_top in (False, True):
            assert miniplayer.on_top_in(True, mini_on_top, full_on_top) is mini_on_top
            assert miniplayer.on_top_in(False, mini_on_top, full_on_top) is full_on_top


def test_each_mode_takes_its_own_stay_on_top_and_each_switch_flips_only_its_own(qapp):
    kept, kept_window = [], []
    mini = miniplayer.MiniPlayer(
        Bridge(), kept=settings.MiniPlayer(), window_kept=settings.Window(),
        keep=lambda **f: kept.append(f), keep_window=lambda **f: kept_window.append(f),
        areas=lambda: [SCREEN],
    )  # fmt: skip
    window = QWindow()
    mini.attach(window)

    def on_top():
        return bool(window.flags() & Qt.WindowType.WindowStaysOnTopHint)

    # as before: on in the mini player, off at full size
    assert mini.property("stayOnTop") and not mini.property("fullStayOnTop") and not on_top()
    mini.toggleFullStayOnTop()  # ⋮ › Stay on top, at full size
    assert mini.property("fullStayOnTop") and mini.property("stayOnTop") and on_top()
    assert kept_window == [{"stay_on_top": True}] and kept == []
    mini.open()
    assert on_top()  # the mini player's own
    mini.toggleStayOnTop()  # the pin
    assert not mini.property("stayOnTop") and mini.property("fullStayOnTop") and not on_top()
    assert kept == [{"stay_on_top": False}]
    assert [f for f in kept_window if "stay_on_top" in f] == [{"stay_on_top": True}]
    mini.full()
    assert on_top()  # full size's own, still on
    mini.toggleFullStayOnTop()
    assert not on_top() and kept_window[-1] == {"stay_on_top": False}
    mini.open()
    assert not on_top() and not mini.property("stayOnTop")
    mini.toggleFullStayOnTop()  # full size's, while the mini player: the window stays as it is
    assert not on_top() and mini.property("fullStayOnTop")
    mini.detach()


# ---------- the pin: on top and on all spaces (R15.2, #146, M04) ----------


def test_all_spaces_can_be_set_on_macos_and_x11_only_in_each_ones_words():
    assert miniplayer.spaces_can("cocoa") and miniplayer.spaces_can("xcb")
    for name in ("windows", "wayland", "wayland-egl", "offscreen", "minimal", ""):
        assert not miniplayer.spaces_can(name)
    assert miniplayer.spaces_word("xcb") == "desktops"
    assert miniplayer.spaces_word("cocoa") == miniplayer.spaces_word("windows") == "spaces"


def test_a_click_on_the_pin_steps_through_its_four_states_and_back():
    state, after = miniplayer.pin_state, miniplayer.pin_after
    on_top, spaces, seen = False, False, []
    for _ in range(5):
        seen.append(state(on_top, spaces, True))
        on_top, spaces = after(on_top, spaces, True)
    assert seen == ["off", "top", "top_spaces", "spaces", "off"]
    assert list(miniplayer.PIN_STATES) == seen[:4]
    assert set(miniplayer.PIN_ICONS) == set(miniplayer.PIN_STATES)


def test_where_all_spaces_cant_be_set_the_pin_is_off_or_on_top_and_leaves_it_as_kept():
    """Windows and Wayland: off and on top in turn. All spaces as the shared settings keep it (a
    Mac's or an X11 desktop's too) is neither shown nor changed."""
    state, after = miniplayer.pin_state, miniplayer.pin_after
    assert state(True, True, False) == "top" and state(False, True, False) == "off"
    assert after(False, True, False) == (True, True)
    assert after(True, True, False) == (False, True)
    assert after(True, False, False) == (False, False)


def test_the_pins_tooltip_names_its_state_in_the_platforms_words():
    tip = miniplayer.pin_tip
    assert [tip(s, "spaces") for s in miniplayer.PIN_STATES] == [
        "Pin: off", "Pin: on top", "Pin: on top, all spaces", "Pin: all spaces",
    ]  # fmt: skip
    assert tip("top_spaces", "desktops") == "Pin: on top, all desktops"
    assert tip("spaces", "desktops") == "Pin: all desktops"


def pinned(qpa="cocoa", kept=None, window_kept=None):
    """A mini player on `qpa`, what it keeps and the window's every space asked of a fake."""
    log = {"kept": [], "kept_window": [], "stuck": []}
    mini = miniplayer.MiniPlayer(
        Bridge(), kept=kept or settings.MiniPlayer(), window_kept=window_kept or settings.Window(),
        keep=lambda **f: log["kept"].append(f),
        keep_window=lambda **f: log["kept_window"].append(f),
        areas=lambda: [SCREEN], qpa=qpa, stick=lambda w, on: log["stuck"].append(on),
    )  # fmt: skip
    return mini, log


def test_the_pin_steps_the_mini_players_own_and_keeps_each_half_that_changed(qapp):
    mini, log = pinned()
    window = QWindow()
    mini.attach(window)
    mini.open()
    assert mini.property("pin") == "top_spaces"  # as a new one starts
    assert mini.property("pinIcon") == "pinTopSpaces"
    assert mini.property("pinTip") == "Pin: on top, all spaces"
    assert mini.property("canAllSpaces") and mini.property("allSpacesText") == "All spaces"
    mini.cyclePin()
    assert mini.property("pin") == "spaces" and log["kept"] == [{"stay_on_top": False}]
    assert not window.flags() & Qt.WindowType.WindowStaysOnTopHint
    mini.cyclePin()
    assert mini.property("pin") == "off" and log["kept"][-1] == {"all_spaces": False}
    mini.cyclePin()
    assert mini.property("pin") == "top" and log["kept"][-1] == {"stay_on_top": True}
    assert window.flags() & Qt.WindowType.WindowStaysOnTopHint
    mini.cyclePin()
    assert mini.property("pin") == "top_spaces" and log["kept"][-1] == {"all_spaces": True}
    assert not mini.property("fullAllSpaces") and log["kept_window"] == [
        f for f in log["kept_window"] if "all_spaces" not in f and "stay_on_top" not in f
    ]  # full size's own untouched
    mini.detach()


def test_the_title_bars_pin_steps_full_sizes_own_and_leaves_the_mini_players(qapp):
    """#159: full size's pin, in its title bar, is the mini player's in its states, looks and
    tooltip, over full size's own On top and All spaces, off as full size starts."""
    mini, log = pinned("xcb")
    window = QWindow()
    mini.attach(window)
    assert mini.property("fullPin") == "off" and mini.property("fullPinIcon") == "pin"
    assert mini.property("fullPinTip") == "Pin: off"
    mini.cycleFullPin()
    assert mini.property("fullPin") == "top" and log["kept_window"] == [{"stay_on_top": True}]
    assert window.flags() & Qt.WindowType.WindowStaysOnTopHint
    assert mini.property("fullPinIcon") == "pinTop" and mini.property("fullPinTip") == "Pin: on top"
    mini.cycleFullPin()
    assert mini.property("fullPin") == "top_spaces" and log["kept_window"][-1] == {
        "all_spaces": True
    }
    assert log["stuck"] == [True] and mini.property("fullPinTip") == "Pin: on top, all desktops"
    mini.cycleFullPin()
    assert mini.property("fullPin") == "spaces" and log["kept_window"][-1] == {"stay_on_top": False}
    assert not window.flags() & Qt.WindowType.WindowStaysOnTopHint
    mini.cycleFullPin()
    assert mini.property("fullPin") == "off" and log["kept_window"][-1] == {"all_spaces": False}
    assert log["kept"] == [] and mini.property("pin") == "top_spaces"  # the mini player's untouched
    mini.detach()
    two, _ = pinned("windows")  # where all spaces can't be set: off and on top
    two.cycleFullPin()
    assert two.property("fullPin") == "top"
    two.cycleFullPin()
    assert two.property("fullPin") == "off"


def test_each_mode_puts_the_window_on_every_space_while_its_own_all_spaces_is_on(qapp):
    """The window asked onto every space as each mode's own says, at each switch and each change
    of its flags (which can make the system's window anew), and taken back once it goes off."""
    mini, log = pinned("xcb")
    window = QWindow()
    mini.attach(window)
    assert log["stuck"] == []  # full size, off: nothing asked
    mini.open()
    assert log["stuck"] and log["stuck"][-1] is True
    log["stuck"].clear()
    mini.toggleStayOnTop()  # the flags change: asked again
    assert log["stuck"] == [True]
    mini.toggleAllSpaces()  # the menu's All desktops
    assert log["stuck"][-1] is False and log["kept"][-1] == {"all_spaces": False}
    assert mini.property("allSpacesText") == "All desktops"
    assert mini.property("pinTip") == "Pin: off"
    log["stuck"].clear()
    mini.full()  # full size's own, off: nothing more to take back
    assert log["stuck"] == []
    mini.toggleFullAllSpaces()
    assert log["stuck"] == [True] and log["kept_window"][-1] == {"all_spaces": True}
    assert mini.property("fullAllSpaces") and not mini.property("allSpaces")
    mini.open()  # the mini player's own, off: taken back
    assert log["stuck"][-1] is False
    mini.toggleFullAllSpaces()  # full size's, while the mini player: the window stays as it is
    assert log["stuck"][-1] is False and log["kept_window"][-1] == {"all_spaces": False}
    window.show()  # shown: asked again while its mode's is on
    mini.toggleAllSpaces()
    log["stuck"].clear()
    window.hide()
    window.show()
    assert log["stuck"] == [True]
    window.hide()
    mini.detach()


def test_where_all_spaces_cant_be_set_nothing_is_asked_and_the_pin_has_two_states(qapp):
    mini, log = pinned("windows", kept=settings.MiniPlayer(all_spaces=True))
    window = QWindow()
    mini.attach(window)
    mini.open()
    assert log["stuck"] == [] and not mini.property("canAllSpaces")
    assert mini.property("pin") == "top" and mini.property("pinTip") == "Pin: on top"
    mini.cyclePin()
    assert mini.property("pin") == "off" and log["kept"] == [{"stay_on_top": False}]
    mini.cyclePin()
    assert mini.property("pin") == "top" and mini.property("allSpaces")  # as kept, not shown
    assert log["stuck"] == []
    mini.detach()


def test_all_spaces_is_set_on_the_systems_window_only_where_it_can_be(qapp):
    from musikata import allspaces

    on = allspaces.CAN_JOIN_ALL_SPACES
    move = allspaces.MOVE_TO_ACTIVE_SPACE
    assert allspaces.behaviour_with(0, True) == on
    assert allspaces.behaviour_with(move | 1 << 7, True) == on | 1 << 7  # the other bits kept
    assert allspaces.behaviour_with(on | 1 << 7, False) == 1 << 7
    assert allspaces.behaviour_with(0, False) == 0
    message = allspaces.client_message(0x2A00005, 300, [1, 301, 0, 1])
    assert len(message) == 32
    assert message[:4] == bytes([33, 32, 0, 0])  # a client message of 32-bit data
    assert int.from_bytes(message[4:8], sys.byteorder) == 0x2A00005
    assert int.from_bytes(message[8:12], sys.byteorder) == 300
    words = [int.from_bytes(message[i : i + 4], sys.byteorder) for i in range(12, 32, 4)]
    assert words == [1, 301, 0, 1, 0]
    atoms = {"_NET_WM_STATE": 300, "_NET_WM_STATE_STICKY": 301, "_NET_WM_DESKTOP": 302}
    add, desktop = allspaces.sticky_messages(7, True, atoms, current=2)
    assert add == allspaces.client_message(7, 300, [1, 301, 0, 1])
    assert desktop == allspaces.client_message(7, 302, [0xFFFFFFFF, 1])
    remove, back = allspaces.sticky_messages(7, False, atoms, current=2)
    assert remove == allspaces.client_message(7, 300, [0, 301, 0, 1])
    assert back == allspaces.client_message(7, 302, [2, 1])  # back on the desktop shown
    window = QWindow()
    window.show()
    allspaces.apply(window, True)  # Qt's offscreen platform: nothing to set, nothing raised
    window.hide()


def test_full_size_opens_at_its_kept_place_or_in_the_middle_of_the_primary_screen():
    assert miniplayer.full_place((100, 50, 1400, 900), [SCREEN, SECOND]) == (100, 50, 1400, 900)
    assert miniplayer.full_place((2000, 40, 1000, 700), [SCREEN, SECOND]) == (2000, 40, 1000, 700)
    # off every screen (the second one unplugged): back on the primary one, its size kept
    gap = miniplayer.GAP
    assert miniplayer.full_place((4000, 40, 1000, 700), [SCREEN]) == (
        1920 - gap - 1000, 1040 - gap - 700, 1000, 700,
    )  # fmt: skip
    assert miniplayer.full_place(None, [SCREEN]) == (320, 120, 1280, 800)
    assert miniplayer.full_place(None, [(0, 0, 1024, 700)]) == (0, 0, 1024, 700)  # held on it
    assert miniplayer.full_place(None, []) == (0, 0, 1280, 800)


def test_ctrl_f6_steps_from_full_size_through_the_twelve_layouts_and_back():
    # in the menu's order (R15.1): from full size to Analyzer, and from Strip back to full size
    steps, at = [], (False, "card")
    for _ in range(len(LAYOUTS) + 2):
        at = miniplayer.cycled(*at)
        steps.append(at[1] if at[0] else "full")
    assert steps == [lay.name for lay in LAYOUTS] + ["full", "analyzer"]
    assert steps[:6] == ["analyzer", "card", "cover", "details", "disc", "radial_breath"]
    assert miniplayer.cycled(True, "card") == (True, "cover")
    assert miniplayer.cycled(True, "radial_breath") == (True, "radial_cymatic")
    assert miniplayer.cycled(True, "radial_wave") == (True, "remote")
    assert miniplayer.cycled(True, "strip") == (False, "strip")  # its layout kept


LEFT = (-1920, 0, 1920, 1050)  # a screen left of the primary one: x below 0 (#148)
RIGHT = (1920, 0, 2560, 1400)


def test_a_layout_opened_at_the_mini_players_position_takes_its_own_size_there():
    """R15.2: the mini player keeps one position and a size per layout, so a layout it opens in
    other than the one last shown (Ctrl+F6 from full size) goes where that one was, at its own
    kept size or its default one, as a layout chosen does (`switched`), on that screen."""
    areas = [SCREEN, LEFT, RIGHT]
    last = (-1920 + 400, 1050 - 76, 346, 76)  # Remote, snapped to the left screen's foot
    kept = {"remote": last, "strip": (1200, 900, 600, 76)}  # Strip last on the primary one
    strip, card = layout_named("strip"), layout_named("card")
    assert miniplayer.opening_place(strip, "remote", kept, areas) == (-1920 + 400, 1050 - 76,
                                                                       600, 76)  # fmt: skip
    assert miniplayer.opening_place(card, "remote", kept, areas) == (-1920 + 400, 1050 - 512,
                                                                      300, 512)  # fmt: skip
    # the layout last shown opens at its own place; with none kept for either, the default one
    assert miniplayer.opening_place(strip, "strip", kept, areas) == (1200, 900, 600, 76)
    assert miniplayer.opening_place(card, "disc", kept, areas) == miniplayer.place_for(
        card, kept, areas
    )  # fmt: skip
    # the last one's place off every screen: back on the primary one, as it would open
    gone = {"remote": (-1920 + 400, 1050 - 76, 346, 76)}
    assert miniplayer.area_of(miniplayer.opening_place(strip, "remote", gone, [SCREEN]),
                              [SCREEN]) == SCREEN  # fmt: skip


def test_f6_and_ctrl_f6_bring_it_back_where_it_was_on_a_screen_left_of_the_primary_one(qapp):
    """#148: the mini player on the screen left of the primary one, stepped to full size and on
    to Strip by Ctrl+F6, came back at the primary screen's bottom right; F6 there and back too.
    Here from Strip, the last layout since #170, through full size to Analyzer, the first."""
    log = {"kept": [], "kept_window": []}
    mini = miniplayer.MiniPlayer(
        Bridge(), kept=settings.MiniPlayer(layout="strip"), window_kept=settings.Window(),
        keep=lambda **f: log["kept"].append(f),
        keep_window=lambda **f: log["kept_window"].append(f),
        areas=lambda: [SCREEN, LEFT, RIGHT], qpa="offscreen",
    )  # fmt: skip
    window = QWindow()
    mini.attach(window)
    mini.open()
    strip = (-1920 + 400, 1050 - 76, 576, 76)
    mini._place(strip)  # dragged onto the left screen
    mini._settled()
    assert mini._card() == strip
    mini.toggle()  # F6: full size, and back where it was
    assert not mini.property("opened")
    mini.toggle()
    assert mini._card() == strip
    mini.cycle()  # Ctrl+F6 from Strip: full size
    assert not mini.property("opened")
    mini.cycle()  # and on to Analyzer, where Strip was, its foot kept on the screen's
    assert mini.property("layout") == "analyzer"
    assert mini._card() == (-1920 + 400, 1050 - 170, *layout_named("analyzer").size)
    mini.detach()


# ---------- Cover's and Analyzer's rest, the drag strip (R15.4, R15.2) ----------


def test_the_window_is_moved_by_the_strip_where_x_and_the_pin_sit_in_each_layout():
    for lay in LAYOUTS:
        w, h = lay.size
        x, y, sw, sh = miniplayer.drag_strip(lay.name, w, h)
        if lay.name in ("strip", "remote"):  # the right end of its one row
            assert (x, y, sw, sh) == (w - miniplayer.STRIP_END, 0, miniplayer.STRIP_END, h)
        else:  # along the top
            assert (x, y, sw, sh) == (0, 0, w, miniplayer.STRIP)


class Bridge(QObject):  # the Player bridge's signals, and nothing playing
    changed = Signal()
    queueChanged = Signal()


def test_cover_and_analyzers_rest_is_stirred_only_while_the_window_is_the_mini_player(qapp, qtbot):
    now = [100.0]
    mini = miniplayer.MiniPlayer(Bridge(), areas=lambda: [SCREEN], clock=lambda: now[0])
    window = QWindow()
    mini.attach(window)
    window.show()
    window.requestActivate()  # only an active window's moves stir it (#146)
    qtbot.waitUntil(window.isActive, timeout=WAIT)
    move = QMouseEvent(QEvent.Type.MouseMove, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.NoButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)  # fmt: skip
    QCoreApplication.sendEvent(window, move)
    assert not mini.property("controls")  # full size: Now Playing's rest, not this one
    mini._opened = True
    said, rested = [], []  # a move or a hold says so apart from `changed`, which `opened` notifies
    mini.changed.connect(lambda: said.append(1))
    mini.restChanged.connect(lambda: rested.append(mini.property("controls")))
    QCoreApplication.sendEvent(window, move)
    assert mini.property("controls") and mini.rest.resting_in.isActive()
    mini.hold(True)
    assert mini.rest.holds == 1
    mini.hold(False)
    assert said == [] and rested == [True]
    assert mini.property("fade") == [200, 400]
    mini.set_motion("on")
    assert mini.property("fade") == [0, 0]
    mini.detach()
    window.close()


# ---------- what it says and does (R15.3, R15.4) ----------


def test_what_it_says_of_the_song():
    assert miniplayer.song_line("Lumen Drift", "Glass Harbor") == "Lumen Drift · Glass Harbor"
    assert miniplayer.song_line("Lumen Drift", "") == "Lumen Drift"
    assert miniplayer.tooltip_text("Signal Fires", "Lumen Drift") == "Signal Fires — Lumen Drift"
    assert miniplayer.tooltip_text("Signal Fires", "") == "Signal Fires"
    assert miniplayer.kicker_text(4, 10, "Glass Harbor") == "Track 4 of 10 · Glass Harbor"
    assert miniplayer.kicker_text(4, None, "") == "Track 4"
    assert miniplayer.kicker_text(None, 10, "Glass Harbor") == "Glass Harbor"
    line = miniplayer.details_line
    assert line("Lumen Drift", 2019, ["Electronic"]) == "Lumen Drift · 2019 · Electronic"
    assert line("Lumen Drift", None, ["Soul", "Jazz"]) == "Lumen Drift · Soul, Jazz"


def test_the_wheel_turns_the_volume_a_step_a_notch_held_from_0_to_1():
    after = miniplayer.volume_after
    assert after(0.5, 120) == pytest.approx(0.55) and after(0.5, -240) == pytest.approx(0.4)
    assert after(0.98, 360) == 1.0 and after(0.02, -120) == 0.0
    assert after(0.5, 60) == pytest.approx(0.525)  # half a notch: a touchpad's


def test_the_menu_lists_the_twelve_layouts_by_name_in_order_the_current_one_checked():
    items = miniplayer.menu_layouts("remote")
    assert [i["title"] for i in items] == [
        "Analyzer", "Card", "Cover", "Details", "Disc", "Radial breath", "Radial cymatic",
        "Radial ripple", "Radial scope", "Radial wave", "Remote", "Strip",
    ]  # fmt: skip
    assert all(set(i) == {"name", "title", "checked"} for i in items)  # no numbers (#170)
    assert [i["name"] for i in items if i["checked"]] == ["remote"]


def test_its_menus_take_their_sizes_at_the_interfaces_scale():
    """Its menus are windows of their own, which Qt sizes from their items: the scale of the mini
    player's content (R18.3) doesn't reach them, so they are given their sizes at it."""
    assert miniplayer.menu_sizes(1) == miniplayer.MENU
    large = miniplayer.menu_sizes(1.5)
    assert large["row"] == 45 and large["text"] == 19.5 and large["width"] == 354
    assert large["side"] == 21 and large["pad"] == 12

    class Bridge(QObject):
        changed = Signal()
        queueChanged = Signal()

    mini = miniplayer.MiniPlayer(Bridge(), areas=lambda: [SCREEN])
    assert mini.property("menu")["row"] == 30 and mini.property("scale") == 1
    mini.set_scale(1.5)
    assert mini.property("menu")["row"] == 45 and mini.property("scale") == 1.5
    # the menus (Popups: read from their QML) bind their sizes to it
    source = tree.qml("MiniPlayer.qml")
    assert "readonly property var sizes: mini.menu" in source
    # the one menu look's (RaisedMenu, RaisedItem): each row's sizes its menu's
    assert "sizes: miniWin.sizes" in tree.qml_item(source, "miniMenu")
    assert "sizes: miniWin.sizes" in tree.qml_item(source, "miniSleepMenu")
    assert "RaisedMenu {" in tree.qml("SleepMenu.qml")


def test_a_menu_opens_by_what_opened_it_on_the_windows_screen_flipped_to_fit(qapp):
    """R15.4, #148: its menus are windows of their own, which Qt holds on the screen under their
    top left corner, the primary one when none is: above a ⋮ near a screen's top, that was off every
    screen, and the menu went to the primary one. So the place is worked out here, on the screen
    the window is on."""
    place = miniplayer.menu_place
    more = (-1500, 500, 25, 25)  # a ⋮ on the left screen
    assert place(more, (236, 400), LEFT, 6) == (-1711, 500 - 6 - 400)  # above: right ends met
    assert place((-1500, 30, 25, 25), (236, 400), LEFT, 6) == (-1711, 30 + 25 + 6)  # no room: below
    assert place((-1910, 500, 25, 25), (236, 400), LEFT, 6) == (-1910, 94)  # flipped: left ends
    # too tall for either side: held on the screen
    assert place((-1500, 500, 25, 25), (236, 900), LEFT, 6) == (-1711, 0)
    # a right-click: below and right of the pointer, flipped at the screen's right and foot
    assert place((100, 100, 0, 0), (236, 400), SCREEN, 0, above=False, right=False) == (100, 100)
    assert place((1900, 1000, 0, 0), (236, 400), SCREEN, 0, above=False, right=False) == (
        1900 - 236, 1000 - 400
    )  # fmt: skip
    # the window's screen: the one showing most of its card
    mini = miniplayer.MiniPlayer(Bridge(), areas=lambda: [SCREEN, LEFT, RIGHT])
    window = QWindow()
    mini.attach(window)
    mini._opened = True
    mini._place((-1500, 0, 576, 76))
    at = mini.menuAt(-1000, 20, 25, 25, 236, 400, 6, True, True)
    assert at == {"x": -1000 + 25 - 236, "y": 20 + 25 + 6}
    # a tooltip: below what it tells of, right ends met, above it at the screen's foot; the
    # Remote's beside it, left of it, right of it at the screen's left edge
    assert mini.tipAt(-1000, 20, 25, 25, 80, 30, 4, False) == {"x": -1055, "y": 49}
    assert mini.tipAt(-1000, 1040, 25, 10, 80, 30, 4, False) == {"x": -1055, "y": 1006}
    assert mini.tipAt(-1000, 20, 346, 0, 140, 30, 12, True) == {"x": -1152, "y": 20}
    mini._place((-1920, 0, 346, 76))
    assert mini.tipAt(-1920, 22, 346, 0, 140, 30, 12, True) == {"x": -1920 + 346 + 12, "y": 22}
    mini.detach()
    beside = miniplayer.beside_place
    assert beside((500, 50, 346, 0), (140, 30), SCREEN, 12) == (500 - 12 - 140, 50)
    assert beside((0, 50, 346, 0), (140, 30), SCREEN, 12) == (346 + 12, 50)  # flipped
    assert beside((0, 1030, 1920, 0), (140, 30), SCREEN, 12) == (0, 1010)  # neither: held on it


SCREENS = {  # the owner's Mac's (#148): a screen left of the main one, and one right of it
    "synchronousWindowSystemEvents": False,
    "windowFrameMargins": False,
    "screens": [  # the first by name is the primary one
        {"name": "a-main", "x": 0, "y": 0, "width": 1920, "height": 1080,
         "availableGeometry": {"x": 0, "y": 25, "width": 1920, "height": 1055}},
        {"name": "b-left", "x": -1920, "y": 0, "width": 1920, "height": 1080},
        {"name": "c-right", "x": 1920, "y": 0, "width": 2560, "height": 1440},
    ],
}  # fmt: skip
MENUS = """
import json, sys, time
sys.path.insert(0, sys.argv[1])
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import (Q_ARG, QCoreApplication, QEventLoop, QMetaObject, QObject, QPoint,
                            QPointF, Qt)
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
qt = QGuiApplication([])
import tree
from fakes import FakeClock, FakeEngine
from musikata import app
root, data, cases = sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
s = app.load(root, {"MUSIKATA_DATA": data, "HOME": data}, FakeClock(),
             lambda: ThreadPoolExecutor(1), FakeEngine)
from pathlib import Path
from test_app_miniplayer import songs
songs(s.index, Path(root))  # a song, so the Remote has its tooltip
s.library.reload()
s.player.go({"queue": "Glass Harbor", "at": 1})
s.window.show()
s.mini._keep = s.mini._keep_window = None
def wait(done, what=""):
    end = time.monotonic() + 10  # a tooltip's delay is real time
    while time.monotonic() < end:
        if done():
            return
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5)
        time.sleep(0.002)
    raise SystemExit(f"timed out: {what}")
player = tree.one(s.window.contentItem(), "miniPlayer")
menu = s.window.findChild(QObject, "miniMenu")
out = []
for layout, card, how in cases:
    s.mini.go({"mini": layout, "spaces": "cocoa" if how == "key" else "offscreen"})
    s.mini._place(tuple(card))
    if how == "key":  # at once, as the tour's M02 does: its content not yet laid out at the
        s.mini.menuRequested.emit()  # layout's size, nor its menu's All spaces row
    wait(lambda: s.mini._card() == tuple(card))
    content = s.window.contentItem()  # laid out at the window's new size
    wait(lambda: abs(content.width() * content.scale() - s.window.width()) < 1)
    s.window.grabWindow()
    more = tree.named(s.window.contentItem(), "miniMore", visible=True)
    box = []
    if how == "more":
        at = more[0].mapToGlobal(0, 0)
        box = [at.x(), at.y(), round(more[0].width()), round(more[0].height())]
        QMetaObject.invokeMethod(player, "openMenu", Q_ARG("QVariant", more[0]))
    elif how == "click":  # a right-click 30 pixels in from the card's top left
        m = s.mini.property("margin")
        QTest.mouseClick(s.window, Qt.MouseButton.RightButton, Qt.KeyboardModifier(0),
                         QPoint(m + 30, m + 30))
    elif how.startswith("tip:"):  # the pointer on it, until its tooltip shows
        by = tree.named(s.window.contentItem(), how[4:], visible=True)[0]
        at = by.mapToGlobal(0, 0)
        box = [at.x(), at.y(), round(by.width()), round(by.height())]
        point = by.mapToScene(QPointF(by.width() / 2, by.height() / 2) if how == "tip:miniPin"
                              else QPointF(30, 10))
        QTest.mouseMove(s.window, point.toPoint() + QPoint(1, 0))
        QTest.mouseMove(s.window, point.toPoint())
        tips = lambda: [w for w in qt.topLevelWindows() if w.isVisible() and w is not s.window]
        wait(lambda: tips() and tips()[0].geometry().height() > 1, how)
        g = tips()[0].geometry()
        out.append({"menu": [g.x(), g.y(), g.width(), g.height()], "more": box})
        QTest.mouseMove(s.window, QPoint(-5, -5))  # off it: the tooltip goes
        wait(lambda: not tips(), "the tooltip gone")
        continue
    wait(lambda: menu.property("opened"))
    shown = [w for w in qt.topLevelWindows() if w.isVisible() and w is not s.window]
    wait(lambda: shown[0].geometry().height() > 1)
    g = shown[0].geometry()
    out.append({"menu": [g.x(), g.y(), g.width(), g.height()], "more": box})
    QMetaObject.invokeMethod(menu, "close")
    wait(lambda: not menu.property("visible"))
print(json.dumps(out))
s.close()
"""


@pytest.mark.slow
def test_its_menu_opens_next_to_its_button_on_the_screen_the_window_is_on(tmp_path):
    """#148: the ⋮ menu opened on another screen than the window's (the primary one, at its
    edge) when the window was on the screen left of it near its top; its tooltips, windows of
    their own too, did as well (the Remote's at the left screen's edge showed on the main one).
    With three screens of Qt's own (the offscreen platform's), in a process of its own: its
    screens are set as it starts."""
    config = tmp_path / "screens.json"
    config.write_text(json.dumps(SCREENS))
    root, data = tmp_path / "Music", tmp_path / "data"
    root.mkdir()
    left, main, right = (-1920, 0, 1920, 1080), (0, 25, 1920, 1055), (1920, 0, 2560, 1440)
    cases = [
        ("strip", (-1500, 0, 576, 76), "more", left),  # near the left screen's top: below it
        ("strip", (-1500, 700, 576, 76), "more", left),  # above it (the menu's twelve layouts)
        ("card", (-1920, 300, 300, 572), "more", left),  # at its left edge
        ("remote", (100, 25, 346, 76), "more", main),  # under the main screen's menu bar
        ("strip", (1920 + 2560 - 576, 1440 - 76, 576, 76), "more", right),  # at the right's corner
        ("cover", (-300, 1080 - 300, 300, 300), "click", left),  # a right-click near the foot
        ("remote", (-1200, 640, 346, 76), "key", left),  # the Menu key: over the card's right end
        ("strip", (-1500, 0, 576, 76), "tip:miniPin", left),  # the pin's, at the top: below it
        ("strip", (-1500, 1080 - 76, 576, 76), "tip:miniPin", left),  # at the foot: above it
        ("remote", (-1920, 0, 346, 76), "tip:miniRemote", left),  # no room left of it: right
    ]
    src = os.pathsep.join(p for p in (os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH")) if p)
    env = dict(os.environ, QT_QPA_PLATFORM=f"offscreen:configfile={config}", PYTHONPATH=src)
    args = [os.path.join(ROOT, "tests"), str(root), str(data), json.dumps([c[:3] for c in cases])]
    done = subprocess.run([sys.executable, "-c", MENUS, *args], env=env, capture_output=True,
                          text=True, timeout=120)  # fmt: skip
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout.strip().splitlines()[-1])
    for (name, card, how, area), seen in zip(cases, found, strict=True):
        mx, my, mw, mh = seen["menu"]
        assert miniplayer.inside((mx, my, mw, mh), area) == (mx, my, mw, mh), (name, card, seen)
        if how == "more":  # next to ⋮: an end at its end, above or below it (to a pixel)
            bx, by, bw, bh = seen["more"]
            assert abs(mx + mw - bx - bw) <= 1 or abs(mx - bx) <= 1, (name, card, seen)
            assert abs(my + mh - by + 6) <= 1 or abs(my - by - bh - 6) <= 1, (name, card, seen)
        elif how == "click":  # at the pointer, flipped to fit
            px, py = card[0] + 30, card[1] + 30
            assert mx in (px, px - mw) and my in (py, py - mh), (name, card, seen)
        elif how == "tip:miniPin":  # right ends met, 4 below it or above it
            bx, by, bw, bh = seen["more"]
            assert abs(mx + mw - bx - bw) <= 1, (name, card, seen)
            assert abs(my - by - bh - 4) <= 1 or abs(my + mh - by + 4) <= 1, (name, card, seen)
        elif how == "tip:miniRemote":  # 12 left of the Remote, or right of it, 22 down
            bx, by, bw, bh = seen["more"]
            assert abs(mx + mw - bx + 12) <= 1 or abs(mx - bx - bw - 12) <= 1, (name, card, seen)
            assert abs(my - by - 22) <= 1, (name, card, seen)
        else:  # 8 above the card, its right end 6 in from the card's, its All spaces row shown
            assert (mx + mw, my + mh) == (card[0] + card[2] - 6, card[1] - 8), (name, card, seen)
            assert mh > found[0]["menu"][3], (name, card, seen)
    row = tree.qml("RaisedItem.qml")
    assert (
        "item.menu.sizes" in row
        and "implicitHeight: item.heading ? item.sizes.heading : item.sizes.row" in row
    )
    assert "pixelSize: item.sizes.text" in row


@pytest.mark.parametrize(
    ("mode", "key", "fine", "card", "after"),
    [
        ("move", "right", False, (400, 400, 300, 76), (410, 400, 300, 76)),
        ("move", "right", True, (400, 400, 300, 76), (401, 400, 300, 76)),  # Shift: a pixel
        ("move", "up", False, (400, 400, 300, 76), (400, 390, 300, 76)),
        ("move", "up", False, (400, 20, 300, 76), (400, 0, 300, 76)),  # onto the top
        ("move", "left", False, (20, 400, 300, 76), (0, 400, 300, 76)),  # snaps onto the edge
        ("move", "left", False, (0, 400, 300, 76), (-10, 400, 300, 76)),  # on it: goes past
        ("move", "right", False, (0, 400, 300, 76), (10, 400, 300, 76)),  # away: no snap back
        ("move", "down", False, (400, 1040 - 76 - 20, 300, 76), (400, 964, 300, 76)),
        ("move", "right", False, (1920 - 300 - 15, 5, 300, 76), (1620, 5, 300, 76)),
        ("size", "right", False, (400, 400, 300, 300), (400, 400, 310, 300)),
        ("size", "down", True, (400, 400, 300, 300), (400, 400, 300, 301)),
        ("size", "left", False, (400, 400, 205, 300), (400, 400, 200, 300)),  # its least
        ("size", "up", False, (400, 400, 300, 640), (400, 400, 300, 630)),
        ("size", "down", False, (400, 400, 300, 640), (400, 400, 300, 640)),  # its most
        ("size", "right", False, (1920 - 312, 400, 300, 300), (1608, 400, 312, 300)),  # snaps
        ("size", "down", False, (400, 1040 - 312, 300, 300), (400, 728, 300, 312)),  # snaps
        ("other", "right", False, (400, 400, 300, 300), (400, 400, 300, 300)),
    ],
)
def test_the_arrow_keys_move_and_size_it_snapping_to_the_edges_within_its_limits(
    mode, key, fine, card, after
):
    """R15.2, R18.2: Move and Size are dragging's other way: the arrow keys a step at a time, Shift
    a pixel, an edge snapping onto its screen's as a drag's does, the size within its layout's."""
    cover = layout_named("cover")
    assert miniplayer.keyed(card, mode, key, fine, cover, [SCREEN, SECOND]) == after
    assert miniplayer.keyed((400, 400, 300, 300), "move", "down", False, cover, []) == (
        400, 410, 300, 300,
    )  # fmt: skip


def test_the_progress_line_runs_along_the_foot_inside_its_rounded_corners():
    path = miniplayer.progress_path(300, 76, 14, 3, 1.0)
    points = [tuple(float(v) for v in p.split()) for p in path[1:-1].split("L")]
    assert points[0][1] == 73 and points[1] == (points[1][0], 73)
    inset = 14 - (14**2 - 11**2) ** 0.5
    assert points[0][0] == pytest.approx(inset, abs=0.01)
    assert points[1][0] == pytest.approx(300 - inset, abs=0.01)
    assert all(0 <= x <= 300 and 73 <= y <= 76 for x, y in points)
    assert max(y for _, y in points) == 76  # the foot, between the corners
    half = miniplayer.progress_path(300, 76, 14, 3, 0.5)
    assert "150.00 73.00" in half and "150.00 76.00" in half
    assert miniplayer.progress_path(300, 76, 14, 3, 0) == ""
    assert miniplayer.progress_path(300, 76, 14, 3, 0.01) == ""  # inside the corner's curve
    assert miniplayer.progress_path(300, 76, 0, 2, 1).startswith("M0.00 74.00L300.00 74.00")


# ---------- in the app ----------


def png(colour):
    image = QImage(300, 300, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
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
    for t in range(1, 4):
        tags = Tags(title=f"Song {t}", artist="Lumen Drift", album="Glass Harbor", track=t,
                    tracktotal=3, year=2019, genres=("Electronic",), rating=t)  # fmt: skip
        info = AudioInfo("flac", 200.0 + t, 912_000, 44_100, 2, 16)
        path = f"Lumen Drift/Glass Harbor/{t:02d}.flac"
        rows.append(scanner.Read(scanner.Seen(path, 10, 1), tags, info, path))
    index.write(lambda c: scanner.write_batch(c, rows, {}, images)).result()


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    songs(s.index, root)
    s.library.reload()
    s.window.show()
    s.env = env
    s.music = str(root)
    s.kept, s.kept_window = [], []
    s.mini._keep = lambda **f: s.kept.append(f)
    s.mini._keep_window = lambda **f: s.kept_window.append(f)
    yield s
    s.close()


def items(window):
    """The window's items, never a popup's (tree.walk)."""
    return list(tree.walk(window.contentItem()))


def find(window, name):
    return tree.one(window.contentItem(), name)


def click(window, item):
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


def settle(window, qtbot):
    """The window drawn at its size, its covers loaded: a place given comes to its content as
    an event."""
    root, scale = window.contentItem(), scaling.scale_of(window)  # its children scaled, never it
    qtbot.waitUntil(lambda: abs(root.width() * scale - window.width()) < 1, timeout=WAIT)
    window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(window.contentItem()), timeout=WAIT)


def scene(item):
    """`item`'s box in the window's content."""
    at = item.mapToScene(QPointF(0, 0))
    return QRectF(at.x(), at.y(), item.width(), item.height())


def shown(window, name):
    return find(window, name).isVisible()


def modes(shell):
    """The modes kept, in turn."""
    return [f["mode"] for f in shell.kept_window if "mode" in f]


@pytest.mark.slow
def test_the_bars_pop_out_button_turns_the_window_into_the_mini_player_and_back(shell, qtbot):
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    window = shell.window
    windows.set_geometry(window, QRect(60, 40, 1200, 760))
    settle(window, qtbot)
    button = find(window, "miniPlayerButton")
    assert button.property("name") == "Mini-player mode"
    # just left of the Now Playing button (R6.5)
    now = find(window, "nowPlayingButton")
    gap = now.mapToScene(QPointF(0, 0)).x() - button.mapToScene(QPointF(button.width(), 0)).x()
    assert 0 <= gap <= 24
    assert shown(window, "fullSize") and not shown(window, "miniPlayer")
    assert not window.flags() & Qt.WindowType.FramelessWindowHint or titlebar.draws_own_header(
        sys.platform
    )  # fmt: skip
    click(window, button)
    qtbot.waitUntil(lambda: shell.mini.property("opened"), timeout=WAIT)
    assert shown(window, "miniPlayer") and not shown(window, "fullSize")
    assert window.flags() & Qt.WindowType.FramelessWindowHint
    lay = layout_named(shell.mini.property("layout"))
    assert (window.width(), window.height()) == (lay.size[0] + 2 * MARGIN, lay.size[1] + 2 * MARGIN)
    assert (window.minimumWidth(), window.maximumHeight()) == (
        lay.least[0] + 2 * MARGIN, lay.most[1] + 2 * MARGIN,
    )  # fmt: skip
    assert modes(shell) == ["mini"]
    assert {"x": 60, "y": 40, "w": 1200, "h": 760, "maximized": False}.items() <= (
        shell.kept_window[-1].items()
    )  # fmt: skip
    shell.mini.full()
    assert not shell.mini.property("opened") and modes(shell) == ["mini", "full"]
    assert window.geometry() == QRect(60, 40, 1200, 760)  # where it was
    assert (window.minimumWidth(), window.minimumHeight()) == miniplayer.FULL_LEAST
    assert window.maximumWidth() == miniplayer.LARGEST
    assert window.flags() == miniplayer.mode_flags(False, sys.platform, False)
    assert shown(window, "fullSize") and not shown(window, "miniPlayer")
    shell.mini.full()  # full size already: nothing
    assert modes(shell) == ["mini", "full"]
    shell.mini.set_scale(2.0)  # Text size 200 %: its smallest grows with it (R18.3)
    assert (window.minimumWidth(), window.minimumHeight()) == (1280, 800)
    shell.mini.set_scale(1.0)
    assert (window.minimumWidth(), window.minimumHeight()) == miniplayer.FULL_LEAST


@pytest.mark.slow
def test_the_more_menus_entry_f6_and_ctrl_shift_m_switch_the_mode_and_ctrl_f6_steps_through(
    shell, qtbot
):
    settle(shell.window, qtbot)
    # R6.6's order: Mini-player mode after Change history. Read from the source: the menu itself (a
    # Popup) isn't touched from Python, whose wrapper of it outlives what Qt deletes under it
    with open(os.path.join(os.path.dirname(app.QML), "ViewHeader.qml"), encoding="utf-8") as f:
        source = f.read()
    menu = source[source.index('objectName: "moreMenu"') :]
    assert 0 < menu.index('"changeHistory"') < menu.index('"miniPlayerItem"')
    item = tree.qml_item(menu, "miniPlayerItem")
    assert 'text: qsTr("Mini-player mode")' in item and "onTriggered: header.mini.open()" in item
    window = shell.window
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    for key, held in ((Qt.Key.Key_F6, Qt.KeyboardModifier(0)), (Qt.Key.Key_M, ctrl | shift)):
        QTest.keyClick(window, key, held)
        qtbot.waitUntil(lambda: shell.mini.property("opened"), timeout=WAIT)
        assert shell.mini.property("layout") == "card"  # the layout last used
        QTest.keyClick(window, key, held)
        qtbot.waitUntil(lambda: not shell.mini.property("opened"), timeout=WAIT)
    seen = []
    for _ in range(len(LAYOUTS) + 1):
        QTest.keyClick(window, Qt.Key.Key_F6, ctrl)
        seen.append(shell.mini.property("layout") if shell.mini.property("opened") else "full")
    assert seen == [lay.name for lay in LAYOUTS] + ["full"]
    assert {"layout": "strip"} in shell.kept


@pytest.mark.slow
def test_full_size_mode_brings_the_window_back_maximized_as_it_was_and_playing_on(shell, qtbot):
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    p.toggle()
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    window = shell.window
    window.showMaximized()
    # its menu's Full-size mode (a Popup: read from MiniPlayer.qml), with its key
    entry = tree.qml_item(tree.qml("MiniPlayer.qml"), "miniFullSize")
    assert 'text: qsTr("Full-size mode")' in entry and 'note: "F6"' in entry
    assert "onTriggered: miniWin.mini.full()" in entry
    for back in ("menu", "F6", "M"):
        shell.mini.open()
        assert window.visibility() == QWindow.Visibility.Windowed, back
        assert p.property("playing"), back  # playback never stops (R15.1)
        settle(window, qtbot)
        if back == "menu":  # what its menu's entry calls
            shell.mini.full()
        else:
            window.requestActivate()
            qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
            ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
            if back == "F6":
                QTest.keyClick(window, Qt.Key.Key_F6)
            else:
                QTest.keyClick(window, Qt.Key.Key_M, ctrl | shift)
        qtbot.waitUntil(lambda: not shell.mini.property("opened"), timeout=WAIT)
        assert window.visibility() == QWindow.Visibility.Maximized, back
        assert p.property("playing"), back
    assert shell.kept_window[0]["maximized"] is True


@pytest.mark.slow
def test_full_size_keeps_its_place_as_it_is_moved_and_whether_it_is_maximized(shell, qtbot):
    shell.mini._timer.setInterval(10)
    window = shell.window
    with qtbot.waitSignal(shell.mini.placeKept, timeout=WAIT):
        windows.set_geometry(window, QRect(70, 60, 1100, 700))
    assert shell.kept_window[-1] == {"x": 70, "y": 60, "w": 1100, "h": 700, "maximized": False}
    window.showMaximized()
    qtbot.waitUntil(lambda: shell.kept_window[-1] == {"maximized": True}, timeout=WAIT)
    window.showNormal()
    qtbot.waitUntil(lambda: shell.kept_window[-1] == {"maximized": False}, timeout=WAIT)
    shell.mini.open()  # the mini player's moves are its own
    count = len(shell.kept_window)
    with qtbot.waitSignal(shell.mini.placeKept, timeout=WAIT):
        window.setPosition(QPoint(300, 300))
    assert len(shell.kept_window) == count


@pytest.mark.slow
def test_x_closes_musikata_and_it_opens_again_in_the_mode_and_layout_it_closed_in(
    tmp_path, qapp, qtbot
):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    path = settings.shared_path(env)
    settings.set_mini_player(path, str(tmp_path), "PC", layout="remote",
                             places={"remote": {"x": 40, "y": 50, "w": 346, "h": 76}})  # fmt: skip
    settings.set_window(path, str(tmp_path), "PC", x=30, y=20, w=1100, h=700)
    load = lambda: app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1),  # noqa: E731
                            FakeEngine, keep=True)  # fmt: skip
    s = load()
    try:
        s.mini.show()  # full size, where it was left
        assert not s.mini.property("opened") and s.window.isVisible()
        assert s.window.geometry() == QRect(30, 20, 1100, 700)
        s.mini.open()
        settle(s.window, qtbot)
        click(s.window, find(s.window, "miniClose"))  # ×: MusiKata closes
        assert not s.window.isVisible()
        qtbot.waitUntil(lambda: settings.load(path, str(tmp_path)).window.mode == "mini",
                        timeout=WAIT)  # fmt: skip
    finally:
        s.close()
    s = load()
    try:
        assert s.mini.property("opened") and s.mini.property("layout") == "remote"
        s.mini.show()  # the mini player, where it was left
        assert s.window.isVisible() and shown(s.window, "miniPlayer")
        assert s.window.flags() & Qt.WindowType.FramelessWindowHint
        assert (s.window.x() + MARGIN, s.window.y() + MARGIN) == (40, 50)
        assert s.window.width() == 346 + 2 * MARGIN
        s.mini.full()
        assert s.window.geometry() == QRect(30, 20, 1100, 700)
        qtbot.waitUntil(lambda: settings.load(path, str(tmp_path)).window.mode == "full",
                        timeout=WAIT)  # fmt: skip
    finally:
        s.close()


@pytest.mark.slow
@pytest.mark.parametrize("name", [lay.name for lay in LAYOUTS])
def test_each_layout_loads_with_no_warning_and_its_text_in_its_boxes(shell, qtbot, qtlog, name):
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": name, "miniHover": True})
    window = shell.window
    assert shell.mini.property("layout") == name
    lay = layout_named(name)
    assert (window.width(), window.height()) == (lay.size[0] + 2 * MARGIN, lay.size[1] + 2 * MARGIN)
    settle(window, qtbot)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    assert layout.faults(window) == []
    assert find(window, "miniLayout").property("item").objectName() != ""
    titles = [i for i in items(window) if i.objectName() == "miniTitle" and i.isVisible()]
    assert [t.property("text") for t in titles] in ([], ["Song 2"])
    assert find(window, "miniPin").isVisible() and find(window, "miniClose").isVisible()
    # every layout's controls: shuffle, previous, play/pause, next, repeat, then ⋮ (R15.4, M01)
    row = ["miniShuffle", "miniPrevious", "miniPlayPause", "miniNext", "miniRepeat", "miniMore"]
    centres = [scene(find(window, n)).center().x() for n in row]
    assert centres == sorted(centres)
    assert all(find(window, n).isVisible() for n in row)
    assert not [i for i in items(window) if i.objectName() == "miniLogo"]  # no MusiKata icon
    more, last = scene(find(window, "miniMore")), scene(find(window, "miniCard"))
    if name in ("cover", "analyzer"):  # the controls run to the window's edge: ⋮ at its end
        assert last.right() - more.right() < 24
    else:  # ⋮ right after repeat
        assert centres[5] - centres[4] <= centres[4] - centres[3]
    assert window.minimumWidth() == lay.least[0] + 2 * MARGIN
    assert window.maximumHeight() == lay.most[1] + 2 * MARGIN
    shell.mini.go({})
    assert not shell.mini.property("opened") and shown(window, "fullSize")


@pytest.mark.slow
@pytest.mark.parametrize("name", ["strip", "card", "disc", "details", "remote", "radial_wave"])
def test_after_repeat_its_more_button_is_as_far_from_it_as_the_controls_are_apart(
    shell, qtbot, name
):
    """#148: Card's ⋮ sat too close to repeat. Where the controls end inside the layout, ⋮
    comes right after repeat (R15.4) with the room between them that the other controls have, at
    the layout's size and at its least width."""
    shell.mini.go({"mini": name})
    window = shell.window
    lay = layout_named(name)
    row = ["miniShuffle", "miniPrevious", "miniPlayPause", "miniNext", "miniRepeat", "miniMore"]
    for width in (lay.size[0], lay.least[0]):
        x, y, _, h = shell.mini._card()
        shell.mini._place((x, y, width, h))
        settle(window, qtbot)
        boxes = [scene(find(window, n)) for n in row]
        gaps = [b.left() - a.right() for a, b in itertools.pairwise(boxes)]
        assert gaps[-1] >= min(gaps[:-1]) - 1, (name, width, gaps)
        assert gaps[-1] <= max(gaps[:-1]) + 1, (name, width, gaps)  # and right after it
        assert boxes[-1].right() <= scene(find(window, "miniCard")).right() - 8, (name, width)


def on_card(window, name):
    """The item `name`'s box in the card's own units, whatever the interface's scale."""
    item, card = find(window, name), find(window, "miniCard")
    at = item.mapToItem(card, QPointF(0, 0))
    return QRectF(at.x(), at.y(), item.width(), item.height())


def sized(shell, qtbot, width, height):
    """The mini player's card at `width` × `height`, in the window's pixels, drawn."""
    x, y, _, _ = shell.mini._card()
    shell.mini._place((x, y, width, height))
    card, scale = find(shell.window, "miniCard"), scaling.scale_of(shell.window)
    qtbot.waitUntil(lambda: abs(card.width() * scale - width) < 1
                    and abs(card.height() * scale - height) < 1, timeout=WAIT)  # fmt: skip
    settle(shell.window, qtbot)


@pytest.mark.slow
@pytest.mark.parametrize("size", [100, 150])
def test_covers_controls_are_centred_on_the_card_at_each_of_its_sizes(shell, qtbot, size):
    """#150: Cover's controls sat at the left. Their places were M01's at 300 wide, fixed from
    the card's left, so play/pause was left of the middle there, further left the wider the card,
    and at its least width, 200, repeat lay past the card's edge. Play/pause is at the card's
    middle, the five a step apart around it and ⋮ at the right end (R15.4), at the layout's
    default, least and most sizes, at 100 % and 150 %."""
    shell.zoom.set_text_size(size)
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": "cover", "miniHover": True})
    window = shell.window
    lay = miniplayer.scaled(layout_named("cover"), size / 100)
    row = ["miniShuffle", "miniPrevious", "miniPlayPause", "miniNext", "miniRepeat", "miniMore"]
    for width, height in (lay.size, lay.least, lay.most):
        sized(shell, qtbot, width, height)
        card = find(window, "miniCard")
        middle = card.width() / 2
        boxes = [on_card(window, n) for n in row]
        centres = [b.center().x() for b in boxes]
        assert centres[2] == pytest.approx(middle, abs=0.5), (size, width, centres)
        assert (centres[0] + centres[4]) / 2 == pytest.approx(middle, abs=0.5), (size, width)
        steps = [b - a for a, b in itertools.pairwise(centres[:5])]
        assert max(steps) - min(steps) < 0.5, (size, width, steps)  # a step apart
        assert all(b.left() >= a.right() - 0.5 for a, b in itertools.pairwise(boxes)), (
            size, width, [(b.left(), b.right()) for b in boxes])  # fmt: skip
        assert boxes[0].left() >= 4 and boxes[-1].right() <= card.width() - 4, (size, width)
        assert card.width() - boxes[-1].right() < 24  # ⋮ at the right end (R15.4)


@pytest.mark.slow
@pytest.mark.parametrize("size", [100, 110, 150])
def test_the_cards_cover_fills_its_top_to_the_edges_and_its_controls_sit_as_m01s(
    shell, qtbot, size
):
    """#150, #143: Card's cover is edge to edge at its top, as Cover's. It was a square as wide
    as the card only where the card was 272 taller than wide: at the least size, 300 × 520 since
    #149 raised the least width from 260 and left the height, it was 248 wide in the middle of the
    card, every corner rounded; at a text size whose rounding left the card a fraction short of
    that (110 %), the same by a fraction. It fills the card's width and the room above its words
    at every size, its top corners the card's, and the controls sit as M01 draws them: with no
    next song under them (#150), their middle 44 above the card's foot, as Details' are."""
    shell.zoom.set_text_size(size)
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": "card"})
    window = shell.window
    lay = miniplayer.scaled(layout_named("card"), size / 100)
    for width, height in (lay.size, lay.least, lay.most):
        sized(shell, qtbot, width, height)
        card = find(window, "miniCard")
        art = on_card(window, "miniArt")
        assert (art.left(), art.top()) == (0, 0), (size, width, height, art)
        assert art.width() == pytest.approx(card.width(), abs=0.01), (size, width, height)
        assert art.height() == pytest.approx(card.height() - 212, abs=0.01), (size, width)
        assert find(window, "miniArt").property("topOnly")
        play = on_card(window, "miniPlayPause")
        assert card.height() - play.center().y() == pytest.approx(44, abs=0.5), (size, width)
        if size == 100:  # drawn: the cover's blue at the card's sides, none past its corner
            image = window.grabWindow()
            for x, y in ((3, art.height() / 2), (card.width() - 4, art.height() / 2),
                         (card.width() / 2, 3)):  # fmt: skip
                at = card.mapToScene(QPointF(x, y)).toPoint()
                assert near(image.pixelColor(at), "#2255cc", by=40), (width, height, x, y)
            corner = card.mapToScene(QPointF(1, 1)).toPoint()
            assert not near(image.pixelColor(corner), "#2255cc", by=40), (width, height)


@pytest.mark.slow
def test_the_card_says_the_track_and_its_details_and_not_the_next_song(shell, qtbot):
    """R15.3's Card: the track line, the title, its rating and the artist, year and genre; no
    next song since #150, queued or not."""
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": "card"})
    words = shell.mini.property("words")
    assert words["title"] == "Song 2" and words["line"] == "Lumen Drift · Glass Harbor"
    assert words["kicker"] == "Track 2 of 3 · Glass Harbor"
    assert words["details"] == "Lumen Drift · 2019 · Electronic"
    assert words["tooltip"] == "Song 2 — Lumen Drift"
    window = shell.window
    settle(window, qtbot)
    assert find(window, "miniKicker").property("text") == "Track 2 of 3 · Glass Harbor"
    assert find(window, "miniRating").property("rating") == 2
    card = tree.walk(find(window, "miniCard"))
    assert not [i for i in card if "UpNext" in i.objectName()]  # though Song 3 is queued
    shell.player.next()
    qtbot.waitUntil(lambda: shell.mini.property("words")["title"] == "Song 3", timeout=WAIT)
    assert shell.mini.property("upNext") is None


@pytest.mark.slow
def test_the_cards_waveform_seeks_and_its_buttons_play_shuffle_and_repeat(shell, qtbot):
    """R15.3's Card: its waveform as the seek bar (R11.2), its full controls, its stars settable."""
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 0})
    shell.mini.go({"mini": "card"})
    window = shell.window
    settle(window, qtbot)
    click(window, find(window, "miniPlayPause"))
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    seek = find(window, "miniSeek")
    qtbot.waitUntil(lambda: seek.property("enabled"), timeout=WAIT)
    click(window, seek)  # half way: the fake's 0:42
    qtbot.waitUntil(lambda: p.property("position") == pytest.approx(21.0, abs=0.3), timeout=WAIT)
    click(window, find(window, "miniShuffle"))
    qtbot.waitUntil(lambda: p.property("shuffle"), timeout=WAIT)
    click(window, find(window, "miniRepeat"))
    qtbot.waitUntil(lambda: p.property("repeat") == "all", timeout=WAIT)
    click(window, find(window, "miniNext"))
    qtbot.waitUntil(lambda: p.property("title") != "Song 1", timeout=WAIT)
    click(window, find(window, "miniPrevious"))
    assert find(window, "miniRating").property("settable")
    click(window, find(window, "miniPlayPause"))
    qtbot.waitUntil(lambda: not p.property("playing"), timeout=WAIT)


@pytest.mark.slow
def test_with_no_song_playing_it_shows_the_last_one_paused_and_play_plays_it(shell, qtbot):
    p = shell.player
    shell.mini.open()
    assert not shell.mini.property("hasSong")  # nothing played yet
    p.go({"queue": "Glass Harbor", "at": 2})
    p.toggle()
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    p.next()  # past the last song: the queue has played out
    qtbot.waitUntil(lambda: p.property("path") == "", timeout=WAIT)
    assert shell.mini.property("hasSong") and shell.mini.property("words")["title"] == "Song 3"
    assert not p.property("playing")
    shell.mini.playPause()
    qtbot.waitUntil(lambda: p.property("title") == "Song 3", timeout=WAIT)
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    shell.mini.playPause()  # a song shown: the player's play/pause
    qtbot.waitUntil(lambda: not p.property("playing"), timeout=WAIT)


@pytest.mark.slow
def test_a_layout_chosen_from_the_menu_is_shown_at_its_kept_size_and_kept_no_key_chooses_one(
    shell, qtbot
):
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.mini._places["card"] = (100, 100, 320, 600)
    shell.mini.open()
    window = shell.window
    settle(window, qtbot)
    # the menu's layouts (a Popup: read from MiniPlayer.qml) are the bridge's, an item each after
    # the heading, each setting its own, by name alone (no number beside it, #170)
    source = tree.qml("MiniPlayer.qml")
    menu = source[source.index('objectName: "miniMenu"') :]
    made = menu[menu.index("Instantiator {") : menu.index('objectName: "miniLayout_"')]
    assert "model: miniWin.mini.layouts.length" in made
    assert "readonly property var layout: miniWin.mini.layouts[index]" in made
    assert "onObjectAdded: (index, object) => menu.insertItem(index + 1, object)" in menu
    assert menu.index('heading: true; text: qsTr("Layout")') < menu.index("Instantiator {")
    entry = tree.qml_item(source, "miniLayout_")
    assert "text: layout.title" in entry and "note:" not in entry
    assert "onTriggered: miniWin.mini.setLayout(layout.name)" in entry
    strip = next(i for i in shell.mini.property("layouts") if i["name"] == "strip")
    assert strip["title"] == "Strip"
    shell.mini.setLayout(strip["name"])
    assert shell.mini.property("layout") == "strip"
    assert (window.width(), window.height()) == (576 + 2 * MARGIN, 76 + 2 * MARGIN)
    assert {"layout": "strip"} in shell.kept
    checked = [i["name"] for i in shell.mini.property("layouts") if i["checked"]]
    assert checked == ["strip"]
    shell.mini.setLayout("card")
    assert shell.mini.property("layout") == "card"
    assert (window.width(), window.height()) == (320 + 2 * MARGIN, 600 + 2 * MARGIN)
    shell.mini.setLayout("card")  # the current one: nothing
    shell.mini.setLayout("nonesuch")
    assert shell.mini.property("layout") == "card"
    assert not hasattr(shell.mini, "setLayoutNumber")
    # the number keys choose no layout (#170): the menu and Ctrl+F6 do
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    for key in (Qt.Key.Key_1, Qt.Key.Key_3, Qt.Key.Key_7):
        QTest.keyClick(window, key)
    QCoreApplication.processEvents()
    assert shell.mini.property("layout") == "card"
    assert "setLayoutNumber" not in source


def card_point(window, x, y):
    """A point of the card, in the window's content (the card inside its shadow's margin)."""
    card = find(window, "miniCard")
    return card.mapToScene(QPointF(x, y)).toPoint()


@pytest.mark.slow
def test_cover_and_analyzer_rest_with_their_picture_and_progress_and_wake_on_a_move_or_key(
    shell, qtbot
):
    now = [1000.0]
    shell.mini.rest.clock = lambda: now[0]
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    window = shell.window
    for name in ("cover", "analyzer"):
        shell.mini.go({"mini": name})  # at rest: nothing since it opened
        settle(window, qtbot)
        window.requestActivate()  # only an active window's moves and keys stir it (#146)
        qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
        controls = find(window, f"mini{name.title()}Controls")
        assert not shell.mini.property("controls") and not controls.isVisible(), name
        assert find(window, "miniProgress").isVisible()
        if name == "cover":
            assert find(window, "miniCoverSpectrum").isVisible()
        else:
            assert find(window, "miniAnalyzer").isVisible()
        QTest.mouseMove(window, card_point(window, 40, 60))  # a mouse move over it
        qtbot.waitUntil(controls.isVisible, timeout=WAIT)
        now[0] += resting.HOLD  # two seconds after the mouse stops
        shell.mini.rest.resting_in.timeout.emit()
        qtbot.waitUntil(lambda c=controls: not c.isVisible(), timeout=WAIT)
        QTest.keyClick(window, Qt.Key.Key_F13)  # a key press
        qtbot.waitUntil(controls.isVisible, timeout=WAIT)
        # over a control: kept, however long the mouse stays still
        play = tree.one(controls, "miniPlayPause")
        QTest.mouseMove(window, play.mapToScene(QPointF(play.width() / 2, 5)).toPoint())
        qtbot.waitUntil(lambda: shell.mini.rest.holds > 0, timeout=WAIT)
        now[0] += 60
        shell.mini.rest.resting_in.timeout.emit()
        assert controls.isVisible(), name
        QTest.mouseMove(window, card_point(window, 40, 60))  # off it: two seconds more
        qtbot.waitUntil(lambda: shell.mini.rest.holds == 0, timeout=WAIT)
        now[0] += resting.HOLD
        shell.mini.rest.resting_in.timeout.emit()
        qtbot.waitUntil(lambda c=controls: not c.isVisible(), timeout=WAIT)
        p.next()  # the song changes: shown for a moment
        qtbot.waitUntil(controls.isVisible, timeout=WAIT)
        p.previous()
    shell.mini.go({"mini": "strip"})  # the other layouts never rest
    settle(window, qtbot)
    assert find(window, "miniPlayPause").isVisible() and find(window, "miniTitle").isVisible()
    # its fades, as the menu and Reduce motion say (read from the source: a Behavior)
    source = tree.qml("MiniPlayer.qml")
    assert (
        "onAboutToShow: miniWin.mini.menuHold(true)"
        in source[source.index('objectName: "miniMenu"') :]
    )
    shell.mini.rest._still = False  # the tour's go() takes its screens without fades
    assert shell.mini.property("fade") == [200, 400]
    shell.prefs.set("appearance.reduce_motion", "on")
    assert shell.mini.property("fade") == [0, 0]


def other_window(qtbot):
    """Another window made the active one, as another app is."""
    other = QWindow()
    other.resize(100, 100)
    other.show()
    other.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is other, timeout=WAIT)
    return other


def move_to(window, at):
    """The pointer moved to `at`, by way of a pixel beside it: Qt drops a move to where the last
    one ended."""
    QTest.mouseMove(window, at + QPoint(1, 0))
    QTest.mouseMove(window, at)


def a_move(window, at):
    """A mouse move sent to `window`, active or not (QTest's would make it active)."""
    QCoreApplication.sendEvent(window, QMouseEvent(
        QEvent.Type.MouseMove, QPointF(at), QPointF(at), Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
    ))  # fmt: skip


@pytest.mark.slow
def test_cover_and_analyzer_rest_at_once_when_left_and_never_come_up_while_another_is_active(
    shell, qtbot
):
    # the owner's four (#146): they stayed when held still, when the pointer left the window and
    # when another app was focused, and came up while MusiKata wasn't the active app
    now = [1000.0]
    shell.mini.rest.clock = lambda: now[0]
    p, window = shell.player, shell.window
    p.go({"queue": "Glass Harbor", "at": 1})
    for name in ("cover", "analyzer"):
        shell.mini.go({"mini": name})  # the tour's: no fades
        settle(window, qtbot)
        window.requestActivate()
        qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
        controls = find(window, f"mini{name.title()}Controls")
        play = tree.one(controls, "miniPlayPause")
        # held still: at rest two seconds on, even when the timer fires a moment early
        move_to(window, card_point(window, 40, 60))
        qtbot.waitUntil(controls.isVisible, timeout=WAIT)
        now[0] += resting.HOLD - 0.05
        shell.mini.rest.resting_in.stop()
        shell.mini.rest.resting_in.timeout.emit()
        assert shell.mini.rest.resting_in.isActive(), name  # on for what is left
        now[0] += 0.05
        shell.mini.rest.resting_in.timeout.emit()
        qtbot.waitUntil(lambda c=controls: not c.isVisible(), timeout=WAIT)
        # a modifier alone (Cmd as Cmd+Tab begins) shows nothing
        QTest.keyClick(window, Qt.Key.Key_Control)
        assert not shell.mini.property("controls"), name
        # the pointer leaving the window through a control: at rest at once, its hold let go
        move_to(window, card_point(window, 40, 60))
        qtbot.waitUntil(controls.isVisible, timeout=WAIT)
        move_to(window, play.mapToScene(QPointF(play.width() / 2, 5)).toPoint())
        qtbot.waitUntil(lambda: shell.mini.rest.holds > 0, timeout=WAIT)
        QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))
        qtbot.waitUntil(lambda: not shell.mini.property("controls"), timeout=WAIT)
        assert shell.mini.rest.holds == 0, name
        # its menu open, the pointer going into it (a window of its own) isn't leaving
        move_to(window, card_point(window, 40, 60))
        shell.mini.menuRequested.emit()
        menu = window.findChild(QObject, "miniMenu")
        qtbot.waitUntil(lambda m=menu: m.property("opened"), timeout=WAIT)
        QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))
        qtbot.wait(20)
        assert shell.mini.property("controls"), name
        QMetaObject.invokeMethod(menu, "close")
        qtbot.waitUntil(lambda m=menu: not m.property("visible"), timeout=WAIT)
        # another app or window active: at rest at once, nothing holding them
        move_to(window, play.mapToScene(QPointF(play.width() / 2, 5)).toPoint())
        qtbot.waitUntil(lambda: shell.mini.rest.holds > 0, timeout=WAIT)
        other = other_window(qtbot)
        qtbot.waitUntil(lambda c=controls: not c.isVisible(), timeout=WAIT)
        assert shell.mini.rest.holds == 0 and not shell.mini.rest.resting_in.isActive(), name
        # while it isn't active: no move over it, no song change shows them
        a_move(window, card_point(window, 50, 70))
        p.next()
        qtbot.wait(50)
        assert not shell.mini.property("controls"), name
        # active again: nothing shows them by itself
        window.requestActivate()
        qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
        assert not shell.mini.property("controls"), name
        p.previous()  # active: the song's change shows them for a moment
        qtbot.waitUntil(controls.isVisible, timeout=WAIT)
        other.close()


@pytest.mark.slow
def test_a_control_holds_them_with_the_focus_tab_gave_it_not_once_another_window_was_active(
    shell, qtbot
):
    now = [1000.0]
    shell.mini.rest.clock = lambda: now[0]
    window = shell.window
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": "cover"})
    settle(window, qtbot)
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    controls = find(window, "miniCoverControls")
    move_to(window, card_point(window, 40, 60))
    qtbot.waitUntil(controls.isVisible, timeout=WAIT)
    move_to(window, QPoint(1, 1))  # off every control, in the shadow's margin
    for _ in range(12):  # Tab on to a control of theirs
        QTest.keyClick(window, Qt.Key.Key_Tab)
        if shell.mini.rest.holds > 0:
            break
    assert shell.mini.rest.holds > 0
    now[0] += 60
    shell.mini.rest.resting_in.timeout.emit()
    assert controls.isVisible()  # held, however long
    other = other_window(qtbot)
    qtbot.waitUntil(lambda: not controls.isVisible(), timeout=WAIT)
    window.requestActivate()  # its focus back, not by Tab: no hold, nothing shown
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    qtbot.wait(50)
    assert shell.mini.rest.holds == 0 and not shell.mini.property("controls")
    other.close()


@pytest.mark.slow
@pytest.mark.parametrize("name", [lay.name for lay in LAYOUTS])
def test_only_the_strip_where_x_and_the_pin_sit_moves_the_window(shell, qtbot, name):
    moved = []
    shell.mini.start_move = lambda: moved.append(True)
    shell.mini.go({"mini": name, "miniHover": True})
    window = shell.window
    settle(window, qtbot)
    w, h = layout_named(name).size
    strip = find(window, "miniDragStrip")
    x, y, sw, sh = miniplayer.drag_strip(name, w, h)
    assert (strip.x(), strip.y(), strip.width(), strip.height()) == (x, y, sw, sh)
    # its empty part: between × and the pin at the row's end, or left of them along the top
    inside = (w - 20, 38) if name in ("strip", "remote") else (w - 90, 14)
    elsewhere = (20, 70) if name in ("strip", "remote") else (20, h // 2)
    left = Qt.MouseButton.LeftButton
    for at, moves in ((elsewhere, False), (inside, True)):
        start = card_point(window, *at)
        QTest.mousePress(window, left, Qt.KeyboardModifier(0), start)
        QTest.mouseMove(window, start + QPoint(3, 0))  # not yet the platform's distance
        assert not moved
        QTest.mouseMove(window, start + QPoint(30, 12))
        QTest.mouseRelease(window, left, Qt.KeyboardModifier(0), start + QPoint(30, 12))
        assert bool(moved) is moves, (name, at)
    moved.clear()
    on_top = shell.mini.property("stayOnTop")
    click(window, find(window, "miniPin"))  # a click in the strip is the pin's, never a move
    qtbot.waitUntil(lambda: shell.mini.property("stayOnTop") is not on_top, timeout=WAIT)
    assert not moved


@pytest.mark.slow
def test_discs_ring_seeks_where_it_is_clicked_and_dragged_and_shows_the_time_there(shell, qtbot):
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 0})
    shell.mini.go({"mini": "disc"})
    window = shell.window
    settle(window, qtbot)
    p.toggle()
    qtbot.waitUntil(lambda: p.property("seekable"), timeout=WAIT)
    p.toggle()  # paused: the position stays where it is put
    qtbot.waitUntil(lambda: not p.property("playing"), timeout=WAIT)
    disc = find(window, "miniDisc")
    c = disc.width() / 2

    def at(dx, dy):
        return disc.mapToScene(QPointF(c + dx, c + dy)).toPoint()

    QTest.mouseMove(window, at(80, 0))  # on the ring, a quarter of the way round
    tip = find(window, "miniRingTime")
    qtbot.waitUntil(tip.isVisible, timeout=WAIT)
    assert disc.property("hot")
    assert tip.childItems()[0].property("text") == p.timeAt(0.25)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(80, 0))
    length = p.property("length")
    qtbot.waitUntil(lambda: p.property("position") == pytest.approx(length / 4, abs=0.5),
                    timeout=WAIT)  # fmt: skip
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(window, left, Qt.KeyboardModifier(0), at(0, 80))  # the bottom: half way
    QTest.mouseMove(window, at(-30, 0))  # scrubbed round to the left, off the ring: three quarters
    QTest.mouseRelease(window, left, Qt.KeyboardModifier(0), at(-30, 0))
    qtbot.waitUntil(lambda: p.property("position") == pytest.approx(length * 3 / 4, abs=0.5),
                    timeout=WAIT)  # fmt: skip
    QTest.mouseMove(window, at(20, 20))  # the cover: no tip, the ring as it was
    qtbot.waitUntil(lambda: not tip.isVisible(), timeout=WAIT)
    assert not disc.property("hot")
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(20, 20))
    assert p.property("position") == pytest.approx(length * 3 / 4, abs=0.5)  # no seek


def keys_for(window, mode):
    """The menu's Move or Size, as its item calls it (`miniWin.keysFor`): the menu is a Popup."""
    QMetaObject.invokeMethod(find(window, "miniPlayer"), "keysFor", Q_ARG("QVariant", mode))


RADIALS = ["radial_breath", "radial_ripple", "radial_scope", "radial_wave"]


def the_radial(window):
    """The radial layout's analyzer shown (each radial layout made keeps its own)."""
    shown = tree.named(window.contentItem(), "miniRadial", visible=True)
    assert len(shown) == 1, shown
    return shown[0]


@pytest.mark.slow
@pytest.mark.parametrize("name", RADIALS)
def test_each_radial_layout_has_its_analyzer_in_the_discs_place_then_a_thin_progress_line(
    shell, qtbot, name
):
    """R15.3, M05: laid out as the Disc, the radial analyzer of the layout's kind (R11.5.2) with
    72 rays where the disc is, its ring 90 across at 264 × 320 and its rays ending inside its
    square; under the title and its line, the progress as a thin line in the gradient, then the
    controls; all of it scaled with the card as the Disc's is."""
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 0})
    shell.mini.go({"mini": name})
    window = shell.window
    settle(window, qtbot)
    p.toggle()
    qtbot.waitUntil(lambda: p.property("seekable"), timeout=WAIT)
    p.toggle()  # paused: the position stays where it is put
    qtbot.waitUntil(lambda: not p.property("playing"), timeout=WAIT)
    ring = the_radial(window)
    assert ring.property("kind") == name.removeprefix("radial_")
    assert ring.property("bands") == 72 and ring.property("across") == 90
    lay = ring._parts.lay
    assert lay.radius == 45 and len(ring._parts.rays) == 72
    card = find(window, "miniCard")
    centre = ring.mapToItem(card, QPointF(lay.cx, lay.cy))
    assert (centre.x(), centre.y()) == pytest.approx((132, 108))  # M05's, the Disc's middle
    assert (ring.width(), ring.height()) == (212, 212)  # the disc's place: its ring and rays
    # a full ray ends inside it, by the item's own rule: 6 % of its side from its edge
    assert lay.start + lay.stub + lay.reach == pytest.approx(106 - 0.06 * 212)
    title, line = on_card(window, "miniTitle"), on_card(window, "miniLine")
    bar, play = on_card(window, "miniProgressLine"), on_card(window, "miniPlayPause")
    tips = lay.start + lay.stub + lay.reach  # a full ray's end, from the centre
    assert ring.mapToItem(card, QPointF(lay.cx, lay.cy + tips)).y() <= title.top()
    assert title.bottom() <= line.top() + 4 and line.bottom() <= bar.top() < play.top()
    assert (bar.left(), bar.width(), bar.height()) == (28, 208, 2)
    done = find(window, "miniProgressDone")
    assert done.width() == pytest.approx(0, abs=0.5)
    p.seekTo(0.38)
    qtbot.waitUntil(lambda: done.width() == pytest.approx(208 * 0.38, abs=1), timeout=WAIT)
    # it doesn't seek: a click on it is the card's
    position = p.property("position")
    click(window, done)
    click(window, find(window, "miniProgressLine"))
    QCoreApplication.processEvents()
    assert p.property("position") == position
    # at its largest, scaled with the card as the Disc's is
    sized(shell, qtbot, 420, 510)
    k = min(420 / 264, 510 / 320)
    centre = ring.mapToItem(card, QPointF(lay.cx, lay.cy))
    assert (centre.x(), centre.y()) == pytest.approx((210, 108 * k), abs=0.5)
    edge = ring.mapToItem(card, QPointF(lay.cx + lay.radius, lay.cy))
    assert edge.x() - centre.x() == pytest.approx(45 * k, abs=0.5)


@pytest.mark.slow
def test_radial_cymatic_has_a_sand_plate_in_the_rings_place_and_the_rays_round_it(shell, qtbot):
    """R15.3, M06: laid out as the other radial layouts, the rays of a radial analyzer with no
    ring and no middle glow, its ring 96 across so they start round the plate; in the ring's
    place the mini player's sand plate, a disc with its rim half the whole's radius, 2,000 grains;
    both drawing while it plays and stopping when paused."""
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 0})
    shell.mini.go({"mini": "radial_cymatic"})
    window = shell.window
    settle(window, qtbot)
    ring = the_radial(window)
    assert ring.property("kind") == "plate" and ring.property("across") == 96
    assert ring.property("bands") == 72 and ring._parts.strokes == [] and ring._parts.middle == 0
    plates = tree.named(window.contentItem(), "miniCymatic", visible=True)
    assert len(plates) == 1
    plate = plates[0]
    assert plate.property("disc") and len(plate._plate.sand) == 2000
    assert not plate.property("cycle") and plate.property("cycleSeconds") == 15
    shell.now.setCycle(True)  # R11.6.5: Now Playing's Cycle pattern, and Settings' interval
    shell.now.set_cycle_seconds(30)
    qtbot.waitUntil(lambda: plate.property("cycleSeconds") == 30, timeout=WAIT)
    assert plate.property("cycle") and plate._plate.cycle.interval == 30.0
    shell.now.setCycle(False)
    qtbot.waitUntil(lambda: not plate.property("cycle"), timeout=WAIT)
    assert plate._plate.cycle is None
    card = find(window, "miniCard")
    where = plate._plate.place
    centre = plate.mapToItem(card, QPointF(where.cx, where.cy))
    assert (centre.x(), centre.y()) == pytest.approx((132, 108))  # the ring's place
    lay = ring._parts.lay
    whole = lay.start + lay.stub + lay.reach  # a full ray's end
    assert where.unit == pytest.approx(47) and where.unit < lay.radius < lay.start
    assert where.unit == pytest.approx(whole / 2, abs=1.5)  # half the whole's radius
    p.toggle()
    qtbot.waitUntil(lambda: plate.property("running") and ring.property("running"), timeout=WAIT)
    p.toggle()
    qtbot.waitUntil(lambda: not plate.property("running"), timeout=WAIT)
    others = tree.named(window.contentItem(), "miniCymatic")
    shell.mini.go({"mini": "radial_wave"})  # the other radial layouts have no plate
    settle(window, qtbot)
    assert the_radial(window).property("kind") == "wave"
    assert tree.named(window.contentItem(), "miniCymatic") == others


@pytest.mark.slow
def test_a_radial_layout_draws_only_while_it_is_exposed_and_playing(shell, qtbot):
    """R15.5: as the other layouts' visuals, the radial one stops when the window is hidden or
    minimized, or playback paused, and draws again once it can be seen and plays."""
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": "radial_scope"})
    window = shell.window
    settle(window, qtbot)
    qtbot.waitUntil(lambda: shell.mini.property("exposed"), timeout=WAIT)
    ring = the_radial(window)
    assert not ring.property("running")  # paused
    p.toggle()
    qtbot.waitUntil(lambda: ring.property("running"), timeout=WAIT)
    window.showMinimized()
    qtbot.waitUntil(lambda: not ring.property("running"), timeout=WAIT)
    window.showNormal()
    qtbot.waitUntil(lambda: ring.property("running"), timeout=WAIT)
    shell.mini.setLayout("disc")  # another layout: this one hidden
    qtbot.waitUntil(lambda: not ring.property("running"), timeout=WAIT)
    shell.mini.setLayout("radial_scope")
    qtbot.waitUntil(lambda: ring.property("running"), timeout=WAIT)
    p.toggle()
    qtbot.waitUntil(lambda: not ring.property("running"), timeout=WAIT)


@pytest.mark.slow
def test_move_in_its_menu_has_the_arrow_keys_move_it_until_enter(shell, qtbot):
    source = tree.qml("MiniPlayer.qml")
    assert 'onTriggered: miniWin.keysFor("move")' in tree.qml_item(source, "miniMove")
    assert 'text: qsTr("Move")' in tree.qml_item(source, "miniMove")
    shell.mini.go({"mini": "remote"})
    window = shell.window
    settle(window, qtbot)
    shell.mini._place((200, 200, 346, 76))
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    keys_for(window, "move")
    keyer = find(window, "miniKeyer")
    qtbot.waitUntil(lambda: keyer.hasActiveFocus(), timeout=WAIT)
    assert shell.mini.property("keying") == "move"
    card = lambda: miniplayer.card_of((window.x(), window.y(), window.width(), window.height()))  # noqa: E731
    QTest.keyClick(window, Qt.Key.Key_Right)
    assert card() == (210, 200, 346, 76)
    QTest.keyClick(window, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert card() == (210, 201, 346, 76)
    QTest.keyClick(window, Qt.Key.Key_Left)  # never a seek meanwhile
    assert card() == (200, 201, 346, 76) and shell.player.property("position") == 0
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert shell.mini.property("keying") == ""
    assert shell.mini._places["remote"] == (200, 201, 346, 76)
    QTest.keyClick(window, Qt.Key.Key_Up)  # ended: the arrows are the window's own again
    assert card() == (200, 201, 346, 76)


@pytest.mark.slow
def test_size_in_its_menu_has_the_arrow_keys_resize_it_within_its_limits_until_escape(shell, qtbot):
    source = tree.qml("MiniPlayer.qml")
    assert 'onTriggered: miniWin.keysFor("size")' in tree.qml_item(source, "miniSize")
    shell.mini.go({"mini": "cover"})
    window = shell.window
    settle(window, qtbot)
    shell.mini._place((100, 100, 300, 300))
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    keys_for(window, "size")
    keyer = find(window, "miniKeyer")
    qtbot.waitUntil(lambda: keyer.hasActiveFocus(), timeout=WAIT)
    card = lambda: miniplayer.card_of((window.x(), window.y(), window.width(), window.height()))  # noqa: E731
    QTest.keyClick(window, Qt.Key.Key_Right)
    QTest.keyClick(window, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    assert card() == (100, 100, 310, 299)
    for _ in range(12):
        QTest.keyClick(window, Qt.Key.Key_Left)
    assert card()[2] == layout_named("cover").least[0]  # held at its least
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert shell.mini.property("keying") == ""
    assert shell.kept[-1]["places"]["cover"] == {"x": 100, "y": 100, "w": 200, "h": 299}
    shell.mini.startKeys("nonesuch")  # neither: nothing
    shell.mini.key("left", False)
    shell.mini.endKeys()
    assert shell.mini.property("keying") == "" and card()[2] == 200


@pytest.mark.slow
def test_stay_on_top_is_the_pin_and_the_menus_on_by_default_and_kept(shell, qtbot):
    shell.mini.open()
    window = shell.window
    settle(window, qtbot)
    assert shell.mini.property("stayOnTop")
    assert window.flags() & Qt.WindowType.WindowStaysOnTopHint
    assert window.flags() & Qt.WindowType.FramelessWindowHint
    pin = find(window, "miniPin")
    # Qt's offscreen platform can't set all spaces: on top, and a click turns it off
    assert pin.property("icon") == "pinTop" and pin.property("tip") == "Pin: on top"
    click(window, pin)
    qtbot.waitUntil(lambda: not shell.mini.property("stayOnTop"), timeout=WAIT)
    assert not window.flags() & Qt.WindowType.WindowStaysOnTopHint
    assert shell.kept[-1] == {"stay_on_top": False}
    assert pin.property("icon") == "pin" and pin.property("tip") == "Pin: off"
    # the menu's (a Popup: read from its QML): On top, then All spaces where it can be set,
    # between lines after Size (M02)
    source = tree.qml("MiniPlayer.qml")
    entry = tree.qml_item(source, "miniStayOnTop")
    assert 'text: qsTr("On top")' in entry
    assert 'mark: miniWin.mini.stayOnTop ? "check" : ""' in entry
    assert "onTriggered: miniWin.mini.toggleStayOnTop()" in entry
    spaces = tree.qml_item(source, "miniAllSpaces")
    assert "text: miniWin.mini.allSpacesText" in spaces
    assert "visible: miniWin.mini.canAllSpaces" in spaces
    assert 'mark: miniWin.mini.allSpaces ? "check" : ""' in spaces
    assert "onTriggered: miniWin.mini.toggleAllSpaces()" in spaces
    menu = source[
        source.index('objectName: "miniSize"') : source.index('objectName: "miniFullSize"')
    ]
    assert menu.count("RaisedSeparator") == 2
    assert menu.index("RaisedSeparator") < menu.index('"miniStayOnTop"') < menu.index(
        '"miniAllSpaces"'
    ) < menu.rindex("RaisedSeparator")  # fmt: skip
    shell.mini.toggleStayOnTop()
    assert shell.mini.property("stayOnTop") and shell.kept[-1] == {"stay_on_top": True}


@pytest.mark.slow
def test_the_pin_shows_its_four_states_and_its_tooltip_where_all_spaces_can_be_set(shell, qtbot):
    stuck = []
    shell.mini._qpa, shell.mini._stick = "cocoa", lambda w, on: stuck.append(on)
    shell.mini.changed.emit()
    shell.mini.go({"mini": "remote"})
    window = shell.window
    settle(window, qtbot)
    pin = find(window, "miniPin")
    seen = []
    for _ in range(4):
        seen.append((pin.property("icon"), pin.property("tip"), pin.property("on")))
        click(window, pin)
    assert seen == [
        ("pinTopSpaces", "Pin: on top, all spaces", True), ("pinSpaces", "Pin: all spaces", True),
        ("pin", "Pin: off", False), ("pinTop", "Pin: on top", True),
    ]  # fmt: skip
    assert pin.property("icon") == "pinTopSpaces" and stuck[-1] is True
    assert shell.kept[-4:] == [{"stay_on_top": False}, {"all_spaces": False},
                               {"stay_on_top": True}, {"all_spaces": True}]  # fmt: skip
    assert pin.property("name") == "Pin: on top, all spaces"  # what a screen reader says


def inked(image, box):
    """The colour in `box` of `image` farthest from the colour at its corner: what is drawn
    there, where it covers a pixel whole."""
    x0, y0, w, h = (round(v) for v in box)
    under = image.pixelColor(x0, y0)

    def away(c):
        return sum(abs(a - b) for a, b in zip(c.getRgb()[:3], under.getRgb()[:3], strict=True))

    return max((image.pixelColor(x, y) for x in range(x0, x0 + w) for y in range(y0, y0 + h)),
               key=away)  # fmt: skip


def near(seen, colour, by=24):
    want = QColor(colour)
    return all(abs(a - b) <= by for a, b in zip(seen.getRgb()[:3], want.getRgb()[:3], strict=True))


@pytest.mark.slow
@pytest.mark.parametrize("name", [lay.name for lay in LAYOUTS])
def test_the_pin_is_drawn_in_the_accent_while_on_and_white_over_a_cover(shell, qtbot, name):
    """#148, M04: the pin drew black in its three states other than off, unseen on the dark
    layouts; it is the accent (accentHi, M04's) while on and muted while off, and over a cover
    (Cover, Card) white in all four."""
    shell.mini._qpa, shell.mini._stick = "cocoa", lambda w, on: None
    shell.mini.changed.emit()
    shell.mini.go({"mini": name, "miniHover": True})
    window = shell.window
    settle(window, qtbot)
    pin = tree.named(window.contentItem(), "miniPin", visible=True)[0]
    over = name in ("cover", "card")
    colours = {
        "accentHi": palettes.of(settings.PALETTE)["dark"]["accentHi"],
        "muted": "#99a0b2",
        "white": "#ffffff",
    }  # R6.2's, dark
    for _ in range(4):
        state = shell.mini.property("pin")
        at = pin.mapToScene(QPointF(0, 0))
        seen = inked(window.grabWindow(), (at.x(), at.y(), pin.width(), pin.height()))
        want = colours["white" if over else "muted" if state == "off" else "accentHi"]
        assert near(seen, want), (name, state, seen.name(), want)
        shell.mini.cyclePin()


@pytest.mark.slow
@pytest.mark.parametrize("name", ["cover", "card"])
def test_what_is_drawn_over_a_cover_is_white_in_the_light_theme_too(shell, qtbot, name):
    """#148, M01, M04: over a cover, on its dark pill or gradient, the pin, ×, Cover's title, its
    line and its controls are white in either theme; the light theme's text colour, near black,
    was drawn there and couldn't be seen."""
    shell.prefs.setTheme("light")
    shell.player.go({"queue": "Glass Harbor", "at": 1})  # its cover, a blue one, under them
    shell.mini._qpa, shell.mini._stick = "cocoa", lambda w, on: None
    shell.mini.changed.emit()
    shell.mini.go({"mini": name, "miniHover": True})
    window = shell.window
    settle(window, qtbot)
    for item_name in ("miniPin", "miniClose"):
        item = tree.named(window.contentItem(), item_name, visible=True)[0]
        at = item.mapToScene(QPointF(0, 0))
        seen = inked(window.grabWindow(), (at.x(), at.y(), item.width(), item.height()))
        assert near(seen, "#ffffff"), (name, item_name, seen.name())
    if name == "cover":
        layout_item = find(window, "miniCoverControls")
        texts = {i.objectName(): i for i in tree.walk(layout_item)}
        assert texts["miniTitle"].property("color") == QColor("#ffffff")
        line = texts["miniLine"].property("color")
        assert (line.red(), line.green(), line.blue()) == (255, 255, 255) and line.alphaF() < 1
        assert texts["miniPlayPause"].property("color") == QColor("#ffffff")
        for item_name in ("miniPrevious", "miniNext"):
            item = texts[item_name]
            at = item.mapToScene(QPointF(0, 0))
            seen = inked(window.grabWindow(), (at.x(), at.y(), item.width(), item.height()))
            assert near(seen, "#ffffff"), (item_name, seen.name())


@pytest.mark.slow
def test_shuffle_and_repeat_on_over_a_cover_are_the_dark_themes_accent_in_the_light_theme(
    shell, qtbot
):
    """#148: over Cover's dark gradient, shuffle and repeat while on took the light theme's
    accent, a dark purple, and could hardly be seen; they take the dark theme's (M01's accentHi)
    in either theme."""
    shell.prefs.setTheme("light")
    shell.player.go({"queue": "Glass Harbor", "at": 1})
    shell.player.toggleShuffle()
    shell.player.cycleRepeat()
    shell.mini.go({"mini": "cover", "miniHover": True})
    window = shell.window
    settle(window, qtbot)
    for name in ("miniShuffle", "miniRepeat"):
        item = tree.named(window.contentItem(), name, visible=True)[0]
        assert item.property("on"), name
        at = item.mapToScene(QPointF(0, 0))
        seen = inked(window.grabWindow(), (at.x(), at.y(), item.width(), item.height()))
        assert near(seen, palettes.of(settings.PALETTE)["dark"]["accentHi"]), (name, seen.name())


@pytest.mark.slow
def test_the_title_bars_pin_is_full_sizes_own_and_each_mode_takes_its_own(shell, qtbot):
    """#159: full size's pin, first in the row at the window's top right, steps full size's own;
    the mini player's pin its own; ⋮ has neither half."""
    window = shell.window
    settle(window, qtbot)
    header = tree.qml("ViewHeader.qml")
    menu = header[header.index('objectName: "moreMenu"') :]
    assert "fullStayOnTop" not in menu and "fullAllSpaces" not in menu
    buttons = find(window, "windowButtons")
    pin = find(window, "fullPin")
    assert buttons.property("mini") is shell.mini and pin.isVisible()
    assert pin.mapToScene(QPointF(0, 0)).x() > window.width() - 200  # at the top right

    def on_top():
        return bool(window.flags() & Qt.WindowType.WindowStaysOnTopHint)

    assert shell.mini.property("fullPin") == "off" and not on_top()  # off at full size
    click(window, pin)
    qtbot.waitUntil(on_top, timeout=WAIT)
    assert shell.kept_window[-1] == {"stay_on_top": True}
    assert shell.mini.property("stayOnTop") and not any("stay_on_top" in f for f in shell.kept)
    shell.mini.open()
    settle(window, qtbot)
    assert on_top()  # the mini player's own, on
    click(window, find(window, "miniPin"))
    qtbot.waitUntil(lambda: not on_top(), timeout=WAIT)
    assert shell.kept[-1] == {"stay_on_top": False} and shell.mini.property("fullStayOnTop")
    shell.mini.full()
    qtbot.waitUntil(on_top, timeout=WAIT)  # full size's own again
    shell.mini.open()
    qtbot.waitUntil(lambda: not on_top(), timeout=WAIT)
    shell.mini.full()
    shell.mini.toggleFullStayOnTop()
    qtbot.waitUntil(lambda: not on_top(), timeout=WAIT)
    assert shell.kept_window[-1] == {"stay_on_top": False}


@pytest.mark.slow
def test_moved_near_an_edge_it_snaps_there_and_its_place_is_kept(shell, qtbot):
    shell.mini._timer.setInterval(10)
    shell.mini.open()
    window = shell.window
    area = QGuiApplication.primaryScreen().availableGeometry()
    with qtbot.waitSignal(shell.mini.placeKept, timeout=WAIT):
        window.setPosition(QPoint(area.x() + 9 - MARGIN, area.y() + 120 - MARGIN))
    assert miniplayer.card_of((window.x(), window.y(), window.width(), window.height()))[:2] == (
        area.x(), area.y() + 120,
    )  # fmt: skip
    kept = shell.kept[-1]["places"]["card"]
    assert (kept["x"], kept["y"]) == (area.x(), area.y() + 120)
    assert shell.mini._places["card"][:2] == (area.x(), area.y() + 120)
    shell.mini.full()
    shell.mini.open()  # where it was left
    assert (window.x() + MARGIN, window.y() + MARGIN) == (area.x(), area.y() + 120)


@pytest.mark.slow
def test_its_layout_stay_on_top_and_places_are_kept_in_the_shared_settings(tmp_path, qapp, qtbot):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    path = settings.shared_path(env)
    settings.set_mini_player(path, str(tmp_path), "PC", layout="disc", stay_on_top=False,
                             places={"disc": {"x": 40, "y": 50, "w": 264, "h": 320}})  # fmt: skip
    settings.set_window(path, str(tmp_path), "PC", stay_on_top=True)  # full size's own
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine, keep=True)
    try:
        s.window.show()
        mini = s.mini
        assert mini.property("layout") == "disc" and not mini.property("stayOnTop")
        assert mini.property("fullStayOnTop")
        assert mini.window.flags() & Qt.WindowType.WindowStaysOnTopHint
        mini.toggleFullStayOnTop()
        qtbot.waitUntil(
            lambda: not settings.load(path, str(tmp_path)).window.stay_on_top, timeout=WAIT
        )
        mini.open()
        assert (mini.window.x() + MARGIN, mini.window.y() + MARGIN) == (40, 50)
        mini.setLayout("remote")
        mini.toggleStayOnTop()
        qtbot.waitUntil(
            lambda: (
                settings.load(path, str(tmp_path)).mini_player.layout == "remote"
                and settings.load(path, str(tmp_path)).mini_player.stay_on_top
            ),
            timeout=WAIT,
        )
        kept = settings.load(path, str(tmp_path)).mini_player.places
        assert kept["disc"] == (40, 50, 264, 320) and "remote" in kept
    finally:
        s.close()


@pytest.mark.slow
def test_the_wheel_changes_the_volume_and_its_keys_work_while_it_has_focus(shell, qtbot):
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    p.setVolume(0.5)
    shell.mini.go({"mini": "strip"})
    window = shell.window
    settle(window, qtbot)
    at = QPointF(window.width() / 2, window.height() / 2)
    wheel = QWheelEvent(at, window.mapToGlobal(at), QPoint(0, 0), QPoint(0, 240),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)  # fmt: skip
    QGuiApplication.sendEvent(window, wheel)
    assert p.property("volume") == pytest.approx(0.6)
    window.requestActivate()
    qtbot.waitUntil(lambda: QGuiApplication.focusWindow() is window, timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Right, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: p.property("title") == "Song 3", timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: p.property("title") == "Song 2", timeout=WAIT)
    QTest.keyClick(window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: not p.property("playing"), timeout=WAIT)


@pytest.mark.slow
def test_songs_dropped_on_it_are_added_to_the_queue_to_play_next(shell, qtbot):
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    from musikata import dragging as dnd
    from musikata.dragging import Carried

    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 0})
    third = p.queue.order[2].song
    shell.mini.go({"mini": "remote"})
    window = shell.window
    settle(window, qtbot)
    data = QMimeData()
    data.setData(dnd.MIME, dnd.encode(Carried((third,)), shell.music).encode())
    at = QPointF(window.width() / 2, window.height() / 2)
    copy, left = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton
    enter = QDragEnterEvent(at, copy, data, left, Qt.KeyboardModifier.NoModifier)
    QGuiApplication.sendEvent(window, enter)
    assert enter.isAccepted() and shell.dragging.property("target") == "queue:1"
    QGuiApplication.sendEvent(window, QDropEvent(at, copy, data, left,
                                                 Qt.KeyboardModifier.NoModifier))  # fmt: skip
    assert [e.song for e in p.queue.upcoming][0] == third


@pytest.mark.slow
def test_its_visuals_draw_only_while_it_is_exposed_and_playing(shell, qtbot):
    p = shell.player
    p.go({"queue": "Glass Harbor", "at": 1})
    shell.mini.go({"mini": "strip"})
    window = shell.window
    settle(window, qtbot)
    qtbot.waitUntil(lambda: shell.mini.property("exposed"), timeout=WAIT)
    bars = find(window, "miniSpectrum")
    assert bars.property("bars") == 10 and not bars.property("running")  # paused
    p.toggle()
    qtbot.waitUntil(lambda: bars.property("running"), timeout=WAIT)
    window.showMinimized()
    qtbot.waitUntil(lambda: not shell.mini.property("exposed"), timeout=WAIT)
    qtbot.waitUntil(lambda: not bars.property("running"), timeout=WAIT)
    window.showNormal()
    qtbot.waitUntil(lambda: bars.property("running"), timeout=WAIT)
    shell.mini.full()  # hidden
    qtbot.waitUntil(lambda: not bars.property("running"), timeout=WAIT)
    assert not shell.mini.property("exposed")
    assert p.property("playing")


def heard(recent, seconds=0.1):
    """`seconds` more of a loud 1 kHz tone heard, as the device's copies reach the analyzer's
    ring while a view wants them: the fake engine plays nothing."""
    start = recent._end
    t = (start + np.arange(round(seconds * 48_000))) / 48_000
    wave = (0.5 * np.sin(2 * np.pi * 1_000 * t)).astype(np.float32)
    recent.add(np.stack([wave, wave], axis=1), start)
    recent.hear(start + len(t))


@pytest.mark.slow
def test_opened_again_as_the_mini_player_the_layout_it_opens_in_draws_what_is_heard(
    tmp_path, qapp, qtbot
):
    # the owner's report (Dec 3, on a build before #144, the mini player a window of its own):
    # the spectrum of the layout it first opened in stayed still all session, while those chosen
    # later moved. That item, made as the window loaded, was handed a window wrapper PySide made
    # for that call alone and followed the window through a weak reference to it, which #144's
    # fix of the analyzer (spectrumitem, analyzeritem: `window()` asked each time) ended. Here,
    # the path it took: opened again in the mini player, its first layout and those after draw
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    path = settings.shared_path(env)
    settings.set_mini_player(path, str(tmp_path), "PC", layout="cover")
    settings.set_window(path, str(tmp_path), "PC", mode="mini")
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine, keep=True)
    try:
        songs(s.index, root)
        s.library.reload()
        s.mini.show()
        window, p = s.window, s.player
        settle(window, qtbot)
        p.go({"queue": "Glass Harbor", "at": 1})
        p.toggle()
        qtbot.waitUntil(lambda: s.mini.property("exposed") and p.property("playing"),
                        timeout=WAIT)  # fmt: skip
        recent = p.analyzer
        recent.start(48_000, 2)
        for layout, name in (("cover", "miniCoverSpectrum"), ("disc", "miniDisc"),
                             ("strip", "miniSpectrum"), ("analyzer", "miniAnalyzer"),
                             ("radial_wave", "miniRadial"),
                             ("cover", "miniCoverSpectrum")):  # fmt: skip
            s.mini.setLayout(layout)
            item = find(window, name)
            qtbot.waitUntil(lambda item=item: item.property("running"), timeout=WAIT)
            assert recent.on  # its samples wanted
            with qtbot.waitSignal(item.framed, timeout=WAIT):
                heard(recent)
            if name == "miniAnalyzer":  # a landscape, not levels
                continue

            def risen(item=item, name=name):
                heard(recent)
                levels = item._levels if name == "miniRadial" else item.property("levels")
                return max(levels) > 0.8

            qtbot.waitUntil(risen, timeout=WAIT)
    finally:
        s.close()


def test_an_expose_event_is_followed_and_others_pass_through(qapp):
    mini = miniplayer.MiniPlayer(Bridge(), areas=lambda: [SCREEN])
    window, other = QWindow(), QWindow()
    mini.attach(window)  # made in Python: its flags set directly (windows.set_flags)
    assert window.flags() == miniplayer.mode_flags(False, sys.platform, False)
    assert not mini.eventFilter(window, QEvent(QEvent.Type.Expose))
    assert not mini.eventFilter(other, QEvent(QEvent.Type.Expose))
    assert not mini.property("exposed")  # never shown
    mini.open()  # no song, nothing read: the mini player all the same
    assert mini.property("opened") and mini.property("words") == {}
    assert window.flags() & Qt.WindowType.FramelessWindowHint
    mini.detach()
    assert mini.property("opened") and mini.window is None  # as it was: nothing changed
    mini.full()  # no window: nothing
    assert mini.property("opened")
    mini.setLayout("strip")  # chosen while closed: kept, nothing placed
    assert mini.property("layout") == "strip"
