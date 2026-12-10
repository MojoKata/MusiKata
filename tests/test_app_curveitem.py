"""The equalizer's curve item (src/musikata/curveitem.py; R19.2, R19.6): where each value falls,
the curve painted in the gradient over its shade with the dashed ones beside it, one image drawn
on the GUI thread and shown by one image node.

Why: the curve is what the user shapes the sound by. One drawn off by a few pixels puts a handle
beside its own curve; and many scene-graph nodes made Now Playing's frames slow in the software
renderer (waveitem.py), so the curve is one image whatever its points."""

import numpy as np
import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from waits import WAIT

from musikata import curveitem

COLOURS = {
    "from": QColor("#22d3ee"),
    "mid": QColor("#a78bfa"),
    "to": QColor("#f472b6"),
    "accent": QColor("#a78bfa"),
    "ownColour": QColor("#c4b5fd"),
    "compareColour": QColor("#eceef4"),
}


def test_values_fall_evenly_across_and_by_their_db_up_the_middle_held_just_past_the_span():
    rows = curveitem.points([12, 0, -12, -40], 300, 200, 10, 12, 12)
    assert rows[:, 0] == pytest.approx([10, 103.333, 196.667, 290], abs=1e-3)
    assert rows[:3, 1] == pytest.approx([12, 100, 188])
    assert rows[3, 1] == pytest.approx(100 + 88 * curveitem.OVERSHOOT)
    assert curveitem.points([], 300, 200, 10, 12, 12).shape == (0, 2)
    assert curveitem.points([3.0], 300, 200, 10, 12, 12)[0, 0] == 10  # one value: at the start


def test_the_curve_is_painted_in_the_gradient_over_its_shade_and_the_dashed_beside_it(qapp):
    size = (200, 100)
    flat = curveitem.points([6.0] * 50, *size, 0, 0, 12)  # +6 dB: a quarter of the way up
    dashed = curveitem.points([-6.0] * 50, *size, 0, 0, 12)
    image = curveitem.painted(size, 1.0, flat, 50, [(dashed, COLOURS["ownColour"])], COLOURS)
    assert (image.width(), image.height()) == size
    left, right = image.pixelColor(2, 25), image.pixelColor(197, 25)
    assert left.blue() > left.red() and right.red() > right.blue()  # cyan to pink
    shade = image.pixelColor(100, 40)  # between the curve and 0 dB
    assert 0 < shade.alpha() < 64
    assert image.pixelColor(100, 90).alpha() == 0  # under 0 dB, past the dashed line: nothing
    on_dashed = [image.pixelColor(x, 75).alpha() for x in range(0, 200)]
    assert max(on_dashed) > 100 and min(on_dashed) == 0  # dashed: drawn, with gaps
    hidpi = curveitem.painted(size, 2.0, flat, 50, [], COLOURS)
    assert (hidpi.width(), hidpi.height()) == (400, 200) and hidpi.devicePixelRatio() == 2
    empty = curveitem.painted(size, 1.0, np.zeros((0, 2)), 50, [], COLOURS)
    assert all(empty.pixelColor(x, y).alpha() == 0 for x in range(0, 200, 20) for y in (10, 50))


def test_the_item_paints_once_per_change_and_its_image_is_what_the_window_shows(qapp, qtbot):
    curveitem.register()
    engine = QQmlEngine()
    component = QQmlComponent(engine)
    component.setData(
        b"import QtQuick\nimport MusiKata\nWindow { width: 240; height: 120; visible: true;"
        b" EqCurve { objectName: 'curve'; anchors.fill: parent; span: 12;"
        b" lineFrom: 'red'; lineMid: 'red'; lineTo: 'red' } }",
        QUrl(),
    )
    window = component.create()
    assert window is not None, component.errors()
    try:
        item = window.findChild(curveitem.Curve, "curve")
        qtbot.waitUntil(lambda: item.width() == 240, timeout=WAIT)
        before = item.paints
        item.setProperty("values", [0.0, 12.0, 0.0])
        item.setProperty("values", [0.0, 12.0, 0.0])  # the same: not painted again
        item.setProperty("own", [3.0, 3.0])
        item.setProperty("compare", [-3.0, -3.0])
        item.setProperty("padX", 4.0)
        item.setProperty("padY", 4.0)
        item.setProperty("span", 12.0)  # the same: nothing
        item.setProperty("accent", QColor("blue"))
        assert item.paints == before + 6
        assert item.property("values") == [0.0, 12.0, 0.0] and item.property("padX") == 4.0
        assert item.property("accent") == QColor("blue")
        assert isinstance(window, QQuickWindow)
        shot = window.grabWindow()
        assert isinstance(shot, QImage)
        peak = shot.pixelColor(120, 4)  # +12 dB at the middle, padY from the top
        assert peak.red() > 150 and peak.blue() < 100
    finally:
        window.close()
        window.deleteLater()
