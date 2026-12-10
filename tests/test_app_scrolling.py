"""Smooth scrolling by the wheel (R6.13, R18.5): the rule from a notch's time and delta to the
target and the glide's place at a time, on a fake clock (musikata.scrolling); SmoothWheel.qml
feeding it a view's wheel events and frames; and every scrolling view of the window having one."""

import os
import re

import pytest
import tree
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QWheelEvent
from waits import WAIT

from musikata import scrolling
from musikata.scrolling import (
    GLIDE_MS,
    STEP,
    Bounds,
    Glide,
    Scrolling,
    boost,
    bounds,
    eased,
    frame,
    glide_of,
    instant_of,
    overflows,
    passed,
    place_at,
    precise,
    ticked,
)

ROOM = Bounds(0.0, 5000.0)
DOWN, UP = -120, 120  # a notch down the list and up, as Qt's angleDelta.y gives them


def run(times, angle=DOWN, room=ROOM):
    """The glide after a notch at each of `times` (ms), the view following it frame by frame (a
    frame just before each notch): the target after each."""
    g, targets = Glide(), []
    for t in times:
        g = follow(g, t)
        g = ticked(g, t, angle, g.shown, room)
        targets.append(g.target)
    return g, targets


def follow(g, t):
    """`g` after a frame at `t`, the view where it last put it."""
    return frame(g, t, g.shown)[0]


# ---------- the rule ----------


def test_a_notch_moves_the_target_a_step_and_the_view_glides_there_easing_out():
    """R6.13: a notch moves the target by Chrome's step; the view glides there in GLIDE_MS,
    quick at first and settling, and is there at the end."""
    g = ticked(Glide(), 1000.0, DOWN, 0.0, ROOM)
    assert (g.start, g.target, g.length) == (0.0, STEP, GLIDE_MS) and STEP == 100.0
    assert GLIDE_MS == 120.0
    places = [place_at(g, 1000.0 + t) for t in range(0, 121, 10)]
    assert places[0] == 0.0 and places[-1] == STEP
    assert places == sorted(places)  # always onward
    assert place_at(g, 1000.0 + GLIDE_MS / 2) > STEP / 2  # eased out: most of the way by half time
    assert place_at(g, 5000.0) == STEP
    assert (eased(0.0), eased(0.5), eased(1.0), eased(2.0)) == (0.0, 0.875, 1.0, 1.0)
    up = ticked(Glide(), 0.0, UP, 500.0, ROOM)
    assert up.target == 400.0  # a notch up moves it back up the list


def test_a_notch_mid_glide_moves_the_target_on_from_where_it_was_going():
    """R6.13: the motion stays one: the second notch's target is the first's plus a step, and the
    new glide starts where the view is."""
    g = follow(ticked(Glide(), 0.0, DOWN, 0.0, ROOM), 100.0)
    at = g.shown  # 100 ms in: still on the way, and a pause past a run
    assert 0 < at < STEP
    g2 = ticked(g, 100.0, DOWN, at, ROOM)
    assert g2.start == at and g2.target == 2 * STEP and g2.began == 100.0
    assert place_at(g2, 100.0) == at  # no jump


def test_notches_close_together_move_further_up_to_a_ceiling():
    """R6.13: notches within Firefox's 80 ms of each other are a run: from the third each moves
    count × 5 / 10 steps, up to 4 steps a notch."""
    _, targets = run([i * 20.0 for i in range(10)])
    steps = [b - a for a, b in zip([0.0, *targets], targets, strict=False)]
    assert steps == [100, 100, 150, 200, 250, 300, 350, 400, 400, 400]
    assert [boost(c) for c in (1, 2, 3, 4, 8, 20)] == [1.0, 1.0, 1.5, 2.0, 4.0, 4.0]


def test_a_notch_after_a_pause_or_the_other_way_starts_a_new_run():
    """R6.13: a notch 81 ms after the last, or the other way, moves a step again."""
    _, slow = run([0.0, 81.0, 162.0, 243.0])
    assert slow == [100.0, 200.0, 300.0, 400.0]
    g, _ = run([0.0, 20.0, 40.0, 60.0])  # a run, at 2 steps a notch by now
    g = follow(g, 80.0)
    back = ticked(g, 80.0, UP, g.shown, ROOM)
    assert back.target == g.target - STEP and back.count == 1


def test_a_high_resolution_wheels_parts_of_a_notch_count_as_their_part():
    """R6.13: an eighth of a notch moves an eighth of a step, and is in a run only within an eighth
    of 80 ms of the last: a fine wheel turned slowly doesn't speed up, turned fast it does."""
    g = ticked(Glide(), 0.0, -15, 0.0, ROOM)
    assert g.target == STEP / 8 and g.count == 1 / 8
    _, slow = run([i * 15.0 for i in range(40)], angle=-15)
    assert slow[-1] == pytest.approx(40 * STEP / 8)  # five notches, a step each
    _, fast = run([i * 5.0 for i in range(40)], angle=-15)  # a notch each 40 ms
    assert fast[-1] == pytest.approx(712.5)  # sped up from the third notch: 2.5 steps by the fifth


def test_the_target_stays_within_the_views_bounds_its_margins_and_origin_included():
    """R6.13: from originY less the top margin to the content's end and the bottom margin, as
    Folders' own wheel kept to; a view whose content fits has nothing to scroll."""
    room = bounds(origin=-50.0, top=8.0, bottom=80.0, content=1000.0, height=400.0)
    assert (room.low, room.high) == (-58.0, 630.0)
    assert ticked(Glide(), 0.0, UP, -40.0, room).target == -58.0
    assert ticked(Glide(), 0.0, DOWN, 600.0, room).target == 630.0
    fits = bounds(0.0, 0.0, 0.0, 300.0, 400.0)
    assert fits.low == fits.high == 0.0
    assert not overflows(300.0, 0.0, 0.0, 400.0) and not overflows(400.0, 0.0, 0.0, 400.0)
    assert overflows(380.0, 8.0, 80.0, 400.0)


def test_at_its_end_a_notch_leaves_the_view_where_it_is():
    """R6.13: at the end of the list a notch further moves nothing and begins no glide."""
    g = ticked(Glide(), 0.0, DOWN, 5000.0, ROOM)
    assert g.target == 5000.0 and g.length == 0 and g.shown == 5000.0


def test_a_touchpads_pixels_move_the_view_at_once_with_no_glide_and_no_speed_up():
    """R6.13: pixels with a scroll phase (a macOS trackpad's) are the content's move; a wheel
    mouse on macOS sends pixels too, with no phase, and glides."""
    assert precise(-12.0, 2) and precise(3.0, 4)  # ScrollUpdate, ScrollMomentum
    assert not precise(-12.0, 0) and not precise(0.0, 1)  # a wheel mouse's; ScrollBegin's none
    g = passed(1000.0, -12.0, 300.0, ROOM)
    assert (g.target, g.length, g.shown) == (312.0, 0.0, 312.0)
    assert passed(0.0, 50.0, 20.0, ROOM).target == 0.0


def test_reduce_motion_on_makes_each_move_at_once():
    """R18.5: with Reduce motion on, the wheel's move has no glide; Match system and Off glide (the
    system's own setting isn't read yet, #123)."""
    g = ticked(Glide(), 0.0, DOWN, 0.0, ROOM, instant=True)
    assert (g.target, g.length, g.shown) == (STEP, 0.0, STEP)
    assert place_at(g, 0.0) == STEP
    assert instant_of("on") and not instant_of("system") and not instant_of("off")


def test_a_view_moved_by_something_else_mid_glide_is_left_where_that_put_it():
    """R6.13: a key, the scroll bar or a drag moving the view mid-glide ends the glide there, and
    the next notch moves on from where the view is."""
    g = ticked(Glide(), 0.0, DOWN, 0.0, ROOM)
    g, y, going = frame(g, 30.0, 0.0)
    assert y == g.shown and 0 < y < STEP and going
    g2, y2, going2 = frame(g, 60.0, 900.0)  # the scroll bar dragged meanwhile
    assert y2 is None and not going2 and g2.target == 900.0
    assert ticked(g, 60.0, DOWN, 900.0, ROOM).target == 900.0 + STEP
    done, y3, going3 = frame(ticked(Glide(), 0.0, DOWN, 0.0, ROOM), 500.0, 0.0)
    assert y3 == STEP and not going3 and done.shown == STEP


def test_a_glide_is_kept_as_a_plain_map_and_read_back():
    """SmoothWheel keeps each view's glide as QML's map: an empty one is none yet."""
    g = ticked(Glide(), 12.0, DOWN, 0.0, ROOM)
    from dataclasses import asdict

    assert glide_of(asdict(g)) == g
    assert glide_of({}) == Glide()
    assert glide_of({**asdict(g), "y": 3.0, "running": True}) == g  # what QML is told too


# ---------- the bridge, on a fake clock ----------


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


VIEW = {"y": 0.0, "origin": 0.0, "top": 0.0, "bottom": 0.0, "content": 2000.0, "height": 400.0}


def notch(angle=DOWN, pixels=0.0, phase=0):
    return {"angle": angle, "pixels": pixels, "phase": phase}


def test_the_bridge_glides_a_view_frame_by_frame_on_its_clock():
    """R6.13: a notch begins a glide (nothing put yet, frames to follow); each frame says where
    the view goes, until it is there."""
    clock = Clock()
    s = Scrolling(clock=clock)
    g = s.tick({}, notch(), VIEW)
    assert g["y"] is None and g["running"] and not g["onward"] and g["target"] == STEP
    clock.t = 0.06
    g = s.at(g, 0.0)
    assert g["y"] == pytest.approx(87.5) and g["running"]
    clock.t = 0.2
    g = s.at(g, g["y"])
    assert g["y"] == STEP and not g["running"]


def test_at_its_end_a_view_passes_the_wheel_on_to_the_view_it_is_inside():
    """R6.13: a notch a view can't take (at its end that way) is for the view outside it, as Qt's
    own wheel goes on; one it takes, or no move at all, isn't."""
    s = Scrolling(clock=Clock())
    assert s.tick({}, notch(UP), VIEW)["onward"]  # at the top already
    assert not s.tick({}, notch(DOWN), VIEW)["onward"]
    assert not s.tick({}, notch(0), VIEW)["onward"]
    end = {**VIEW, "y": 1600.0}
    assert s.tick({}, notch(DOWN), end)["onward"]
    assert s.tick({}, notch(0, pixels=-5.0, phase=2), end)["onward"]  # a touchpad's too
    touch = s.tick({}, notch(0, pixels=-5.0, phase=2), VIEW)
    assert touch["y"] == 5.0 and not touch["running"] and not touch["onward"]


def test_with_reduce_motion_on_the_bridge_puts_the_view_there_at_once():
    """R18.5, R6.13: on, the notch's place is given at once, with no frames; changed in Settings,
    at once, `instant` saying so."""
    s = Scrolling(motion="system", clock=Clock())
    seen = []
    s.changed.connect(lambda: seen.append(s.property("instant")))
    s.set_motion("on")
    s.set_motion("on")
    assert seen == [True]
    g = s.tick({}, notch(), VIEW)
    assert g["y"] == STEP and not g["running"]
    s.set_motion("off")
    assert seen == [True, False] and s.tick({}, notch(), VIEW)["running"]


def test_the_bridge_says_whether_it_is_on_and_whether_a_view_has_anything_to_scroll():
    """R6.13: Smooth scrolling switched off reaches every view at once."""
    s = Scrolling(clock=Clock())
    seen = []
    s.changed.connect(lambda: seen.append(s.property("on")))
    assert s.property("on")
    s.set_on(False)
    s.set_on(False)
    assert seen == [False]
    assert s.scrolls(500.0, 0.0, 80.0, 400.0) and not s.scrolls(300.0, 0.0, 0.0, 400.0)


def test_the_numbers_are_in_one_place_each_with_where_it_came_from():
    """#155: the owner tunes them in musikata.scrolling, each named beside its source."""
    with open(scrolling.__file__, encoding="utf-8") as f:
        text = f.read()
    numbers = text[text.index("# ---------- the numbers") : text.index("@dataclass")]
    for name in ("STEP", "GLIDE_MS", "SERIES_MS", "BOOST_START", "BOOST_FACTOR", "BOOST_MOST"):
        assert re.search(rf"^{name} = ", numbers, re.M), name
    for source in ("kScrollbarPixelsPerLine", "durationMinMS", "scroll_series_timeout",
                   "mousewheel.acceleration.start", "ComputeAcceleratedWheelDelta"):  # fmt: skip
        assert source in numbers, source


# ---------- SmoothWheel.qml ----------

VIEWS = """
import QtQuick
import "."
Window {
    width: 300; height: 400
    property var wheel: null
    Binding { target: Theme; property: "wheel"; value: wheel }
    property int dials: 0
    Flickable {
        objectName: "outer"
        width: 300; height: 400; contentHeight: 1000
        boundsBehavior: Flickable.StopAtBounds
        SmoothWheel { objectName: "outerWheel" }
        MouseArea {  // a control of the content's that takes the wheel itself, as a band's handle
            y: 250; width: 300; height: 40
            onWheel: (event) => dials++
        }
        ListView {
            objectName: "inner"
            width: 300; height: 200
            model: 100
            boundsBehavior: Flickable.StopAtBounds
            delegate: Item { width: 300; height: 20 }
            SmoothWheel { objectName: "innerWheel" }
        }
    }
}
"""


@pytest.fixture
def views(qapp, qtbot):
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(VIEWS.encode(), QUrl.fromLocalFile(os.path.join(tree.QML, "WheelTest.qml")))
    w = component.create()
    assert w is not None, component.errorString()
    clock = Clock()
    bridge = Scrolling(clock=clock)
    w.setProperty("wheel", bridge)
    w.show()
    qtbot.waitExposed(w, timeout=WAIT)
    yield w, bridge, clock
    w.close()
    w.deleteLater()
    engine.deleteLater()


def item(w, name):
    from PySide6.QtCore import QObject

    found = w.findChild(QObject, name)
    assert found is not None, name
    return found


def wheel(w, angle, pixels=0, phase=Qt.ScrollPhase.NoScrollPhase,
          modifiers=Qt.KeyboardModifier.NoModifier, at=None):  # fmt: skip
    at = at if at is not None else QPointF(150, 50)
    event = QWheelEvent(at, w.mapToGlobal(at), QPoint(0, pixels), QPoint(0, angle),
                        Qt.MouseButton.NoButton, modifiers, phase, False)  # fmt: skip
    QGuiApplication.sendEvent(w, event)


@pytest.mark.slow
def test_a_notch_over_a_view_glides_it_frame_by_frame_to_a_step_further(views, qtbot):
    """R6.13: the view follows the bridge's glide on its clock, a frame at a time."""
    w, _bridge, clock = views
    inner = item(w, "inner")
    qtbot.waitUntil(lambda: item(w, "innerWheel").property("enabled"), timeout=WAIT)
    wheel(w, DOWN)
    clock.t = 0.06
    qtbot.waitUntil(lambda: inner.property("contentY") == pytest.approx(87.5), timeout=WAIT)
    clock.t = 1.0
    qtbot.waitUntil(lambda: inner.property("contentY") == STEP, timeout=WAIT)
    assert item(w, "outer").property("contentY") == 0


@pytest.mark.slow
def test_at_its_end_the_inner_view_passes_the_wheel_to_the_view_it_is_in(views, qtbot):
    """R6.13: the inner list at its top, a notch up scrolls the page it is on, as Qt's own wheel
    does."""
    w, _bridge, clock = views
    outer = item(w, "outer")
    outer.setProperty("contentY", 300.0)
    clock.t = 5.0
    qtbot.waitUntil(lambda: item(w, "innerWheel").property("enabled"), timeout=WAIT)
    wheel(w, UP, at=QPointF(150, 20))  # over the inner list, at its top
    clock.t = 10.0
    qtbot.waitUntil(lambda: outer.property("contentY") == 200.0, timeout=WAIT)
    assert item(w, "inner").property("contentY") == 0


@pytest.mark.slow
def test_the_contents_own_wheel_users_come_first_and_the_rest_of_the_view_is_the_glides(
    views, qtbot
):
    """R6.13: a control in the content that takes the wheel (an equalizer band's handle) keeps
    it; anywhere else on the view, the blank between the content's items too, the wheel glides
    the view."""
    w, _bridge, clock = views
    outer = item(w, "outer")
    qtbot.waitUntil(lambda: item(w, "outerWheel").property("enabled"), timeout=WAIT)
    wheel(w, DOWN, at=QPointF(150, 270))
    assert w.property("dials") == 1 and outer.property("contentY") == 0
    wheel(w, DOWN, at=QPointF(150, 350))  # the blank under the control
    clock.t = 1.0
    qtbot.waitUntil(lambda: outer.property("contentY") == STEP, timeout=WAIT)
    assert w.property("dials") == 1


@pytest.mark.slow
def test_a_touchpad_moves_the_view_by_its_pixels_at_once(views, qtbot):
    """R6.13: a trackpad's pixels with their phase: the content moves by them, no glide."""
    w, _bridge, _clock = views
    qtbot.waitUntil(lambda: item(w, "innerWheel").property("enabled"), timeout=WAIT)
    wheel(w, -24, pixels=-12, phase=Qt.ScrollPhase.ScrollUpdate)
    assert item(w, "inner").property("contentY") == 12.0


@pytest.mark.slow
def test_off_or_with_a_key_held_the_wheel_is_left_to_the_views_own_handling(views, qtbot):
    """R6.13: Smooth scrolling off disables every SmoothWheel at once; on, a key held (Shift's
    table across, Ctrl's) isn't its."""
    w, bridge, _clock = views
    wheel_item = item(w, "innerWheel")
    qtbot.waitUntil(lambda: wheel_item.property("enabled"), timeout=WAIT)
    assert wheel_item.property("acceptedModifiers") == 0  # Qt.NoModifier
    bridge.set_on(False)
    assert not wheel_item.property("enabled") and not item(w, "outerWheel").property("enabled")
    bridge.set_on(True)
    assert wheel_item.property("enabled")


@pytest.mark.slow
def test_a_view_whose_content_fits_leaves_the_wheel_alone(views, qtbot):
    """R6.13: nothing to scroll, no SmoothWheel: the wheel goes on to the view outside, as Qt's
    own does."""
    w, _bridge, _clock = views
    inner = item(w, "inner")
    inner.setProperty("model", 3)
    qtbot.waitUntil(lambda: not item(w, "innerWheel").property("enabled"), timeout=WAIT)
    assert item(w, "outerWheel").property("enabled")


TEXT_BOX = """
import QtQuick
import QtQuick.Controls.Basic
import "."
Window {
    width: 300; height: 300
    property var wheel: null
    Binding { target: Theme; property: "wheel"; value: wheel }
    property real scrolled: box.contentItem.contentY
    property real tall: box.contentHeight
    ScrollView {
        id: box
        width: 300; height: 200
        TextArea { text: Array(100).join("a line\\n") }
    }
    SmoothWheel { objectName: "boxWheel"; view: box.contentItem; over: true }
}
"""


@pytest.mark.slow
def test_a_text_boxs_scroll_view_glides_by_the_wheel_and_keeps_its_contents_size(qapp, qtbot):
    """R6.13: the Genre list's and the lyrics editor's text boxes: the SmoothWheel beside the
    ScrollView, over its text, which takes the wheel itself; the ScrollView still sizes its
    content by the text."""
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(TEXT_BOX.encode(), QUrl.fromLocalFile(os.path.join(tree.QML, "BoxTest.qml")))
    w = component.create()
    assert w is not None, component.errorString()
    clock = Clock()
    bridge = Scrolling(clock=clock)  # held: the window's var doesn't keep it
    w.setProperty("wheel", bridge)
    try:
        w.show()
        qtbot.waitExposed(w, timeout=WAIT)
        qtbot.waitUntil(lambda: item(w, "boxWheel").property("enabled"), timeout=WAIT)
        assert w.property("tall") > 1000
        wheel(w, DOWN, at=QPointF(150, 100))
        clock.t = 1.0
        qtbot.waitUntil(lambda: w.property("scrolled") == STEP, timeout=WAIT)
    finally:
        w.close()
        w.deleteLater()
        engine.deleteLater()


# ---------- every view of the window ----------

SCROLLING = ("Flickable", "ListView", "GridView", "ScrollView")
# (file, id): views that take no SmoothWheel, and why
LEFT_OUT = {
    ("AlbumArtDialog.qml", "cards"): "a row across: the wheel's glide is down the page",
    ("AlbumsView.qml", "chips"): "a row of genre chips across: the wheel's glide is down the page",
    ("AttentionView.qml", "chips"): "its chips across, as Albums' genre chips (#156)",
    ("Sidebar.qml", "playlistsList"): "not scrolled itself: the sidebar scrolls (sideScroll)",
}


def test_every_scrolling_view_has_a_smooth_wheel():
    """R6.13: every list, grid, page, panel and dialog that scrolls down glides by the wheel; the
    ones that don't are named here with why. A ScrollView's (a text box's) is beside it, given its
    Flickable and over the text."""
    missing, left = [], set()
    for path in sorted(os.listdir(tree.QML)):
        if not path.endswith(".qml"):
            continue
        for obj in tree.objects(tree.qml(path)):
            if obj.type not in SCROLLING:
                continue
            found = re.search(r"^\s*id:\s*(\w+)", obj.own, re.M)
            key = (path, found.group(1) if found else f"line {obj.line}")
            has = any(c.type == "SmoothWheel" for c in obj.children)
            if obj.type == "ScrollView":  # beside it, over its text box
                assert not has, key
                beside = obj.parent.children if obj.parent is not None else []
                has = found is not None and any(
                    c.type == "SmoothWheel"
                    and c.bound("view")
                    and c.bound("over")
                    and f"{found.group(1)}.contentItem" in c.own
                    for c in beside
                )
            if key in LEFT_OUT:
                assert not has, key
                left.add(key)
            elif not has:
                missing.append(key)
    assert missing == []
    assert left == set(LEFT_OUT)
