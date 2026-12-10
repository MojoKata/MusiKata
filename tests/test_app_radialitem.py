"""The radial analyzers' item (src/musikata/radialitem.py; R11.5 to R11.5.3, A5.3, A5.5, A5.7): a
frame as the geometry node's vertices and, for the software renderer, painted; and the item in a
window, its ring a fifth of the window's shorter side across and following it, drawing what is
heard round the ring of its kind, stopping when paused with the last frame kept, and when hidden.

The arithmetic is musikata_core.analysis.radial's (tests/test_analysis_radial.py); here the item
is drawn offscreen, where Qt Quick renders in software and the item gives an image node, and its
geometry node is built and read back directly, as the GPU's renderers would take it.

Why: these draw 60 times a second as the 3D analyzer does; one that never stops when nothing shows
it costs the battery for nothing (R11.3.2, R11.5.3), and a software renderer's picture that isn't
the GPU's shows the tour's screens and machines without a GPU something else."""

import ctypes

import numpy as np
import pytest
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickView, QSGGeometryNode
from waits import WAIT

from musikata import radialitem, scaling
from musikata_core.analysis import radial, spectrum
from musikata_core.audio.stream import Recent

GROUND = QColor("#0e0d18")
STOPS = list(radialitem.STOPS)


def still(kind="breath", bands=96, size=(1280.0, 712.0)):
    m = radial.Motion(kind)
    m.hold()
    levels = np.linspace(1.0, 0.1, bands).astype(np.float32)
    return radial.parts(levels, m, radial.place(*size, 160.0))


# ---------- a frame drawn ----------


def test_the_vertices_are_the_frames_triangles_premultiplied():
    frame = still()
    v = radialitem.vertices_of(frame, STOPS)
    xy, rgba = radial.vertices(frame, radialitem.rgb_of(STOPS))
    assert len(v) == len(xy) and len(v) % 3 == 0
    assert v["x"].tolist() == xy[:, 0].tolist() and v["y"].tolist() == xy[:, 1].tolist()
    ray = int(np.flatnonzero(rgba[:, 3] == round(radial.RAY_ALPHA * 255))[0])  # a ray's corner
    assert v["rgba"][ray, 3] == rgba[ray, 3]
    assert v["rgba"][ray, 0] == round(int(rgba[ray, 0]) * int(rgba[ray, 3]) / 255)  # premultiplied


def test_painted_the_rays_the_curve_the_glow_and_the_ring_are_drawn_and_the_corners_left():
    frame = still("breath")
    image = radialitem.painted(frame, STOPS, (1280, 712), 1.0)
    assert (image.width(), image.height()) == (1280, 712)
    lay = frame.lay
    first = frame.rays[0]  # the lowest band's, at the top, a full one: cyan
    on_ray = image.pixelColor(round(first[0]), round((first[1] + first[3]) / 2))
    assert on_ray.alpha() > 150 and on_ray.green() > on_ray.red()
    assert image.pixelColor(round(lay.cx), round(lay.cy)).alpha() > 0  # the middle's glow
    ring = frame.strokes[-1].points[0]  # the breath's ring, at the top
    assert image.pixelColor(round(ring[0]), round(ring[1])).alpha() > 200
    assert image.pixelColor(5, 5).alpha() == 0  # a corner: nothing
    retina = radialitem.painted(frame, STOPS, (1280, 712), 2.0)
    assert (retina.width(), retina.height(), retina.devicePixelRatio()) == (2560, 1424, 2.0)
    for kind in radial.KINDS:  # each kind paints
        assert not radialitem.painted(still(kind, 48), STOPS, (600, 400), 1.0).isNull()


# ---------- the item in a window ----------


class Playing(QObject):
    """The Player bridge as the item sees it: its analyzer's ring, holding a tone heard."""

    def __init__(self, hz=60.0):
        super().__init__()
        self.analyzer = Recent()
        self.analyzer.start(48_000, 2)
        self.hz = hz

    def sound(self):
        """A tenth of a second more heard, if the ring is wanted (as the device's copies are)."""
        recent = self.analyzer
        start = recent._end
        t = (start + np.arange(4_800)) / 48_000
        wave = (0.5 * np.sin(2 * np.pi * self.hz * t)).astype(np.float32)
        recent.add(np.stack([wave, wave], axis=1), start)
        recent.hear(start + 4_800)


@pytest.fixture
def view(qapp, qtbot):
    radialitem.register()
    v = QQuickView()
    v.setColor(GROUND)
    v.setSource(QUrl("data:text/plain,"))
    yield v
    v.close()


def shown(view, qtbot, player, kind="wave"):
    view.engine().rootContext().setContextProperty("thePlayer", player)
    qml = (
        "import QtQuick\nimport MusiKata\nRectangle { width: 500; height: 400; color: '#0e0d18'\n"
        "  property bool on: false\n"
        f"  Radial {{ objectName: 'r'; x: 10; y: 20; width: 480; height: 360; kind: '{kind}';"
        " player: thePlayer; playing: parent.on; bands: 48 } }"
    )
    view.setSource(QUrl("data:text/plain," + qml))
    view.show()
    qtbot.waitExposed(view, timeout=WAIT)
    return view.rootObject().findChild(radialitem.Radial, "r")


def test_its_ring_is_a_fifth_of_its_windows_shorter_side_and_follows_it(view, qtbot):
    item = shown(view, qtbot, Playing())
    assert item._parts.lay.radius * 2 == pytest.approx(400 / 5)
    assert (item._parts.lay.cx, item._parts.lay.cy) == (240.0, 180.0)  # in the item's middle
    view.resize(800, 600)  # the window resized: the ring follows it
    qtbot.waitUntil(lambda: item._parts.lay.radius * 2 == pytest.approx(600 / 5), timeout=WAIT)
    view.contentItem().setProperty(scaling.SCALE, 2.0)  # Text size at 200 % (R18.3)
    view.resize(800, 601)
    qtbot.waitUntil(lambda: item._parts.lay.radius * 2 == pytest.approx(601 / 5 / 2), timeout=WAIT)
    view.contentItem().setProperty(scaling.SCALE, 1.0)
    item.setProperty("across", 100.0)  # its own size (the mini player's)
    assert item._parts.lay.radius == 50.0 and item.property("across") == 100.0
    item.setProperty("edge", 4.0)
    lay = item._parts.lay
    assert lay.start + lay.stub + lay.reach == pytest.approx(180.0 - 4.0)
    item.setProperty("colours", [QColor("red"), QColor("blue")])
    assert [QColor(c).name() for c in item.property("colours")] == ["#ff0000", "#0000ff"]
    item.setProperty("colours", [])  # none: the gradient's own
    assert [QColor(c).name() for c in item.property("colours")] == [c.name() for c in STOPS]


@pytest.mark.slow
def test_playing_it_draws_what_is_heard_and_paused_it_stops_its_last_frame_kept(view, qtbot):
    player = Playing()
    item = shown(view, qtbot, player, "ripple")
    assert item.property("kind") == "ripple" and item.property("bands") == 48
    assert not item.property("running") and not player.analyzer.on  # paused: nothing copied
    view.rootObject().setProperty("on", True)
    assert item.property("running") and player.analyzer.on and item.property("fps") == 60
    player.sound()
    low = int(np.argmax(spectrum.band_edges(48, 48_000) > 60 * 4096 / 48_000)) - 1

    def heard():
        return item._levels[low] > 0.8 and item._motion.loud > 0.5

    qtbot.waitUntil(heard, timeout=WAIT)
    assert item._levels[-10:].max() < 0.3  # far above it, low
    image = view.grabWindow()
    x0, y0, x1, y1 = item._parts.rays[low]
    assert image.pixelColor(int(10 + (x0 + x1) / 2), int(20 + (y0 + y1) / 2)) != GROUND
    view.rootObject().setProperty("on", False)  # paused
    assert not item.property("running") and not player.analyzer.on
    kept = item._vertices.copy()
    with qtbot.assertNotEmitted(item.framed, wait=100):  # still: no frame comes
        pass
    assert np.array_equal(item._vertices, kept)  # the last frame stays
    view.rootObject().setProperty("on", True)
    item.setVisible(False)  # Now Playing closed, or another visualization chosen
    assert not item.property("running") and not player.analyzer.on
    item.setVisible(True)
    assert item.property("running")
    view.rootObject().setProperty("on", False)


def test_its_kind_bands_and_the_tours_still_moment_and_its_geometry_node(view, qtbot):
    item = shown(view, qtbot, Playing())
    with qtbot.waitSignal(item.kindChanged, timeout=WAIT):
        item.setProperty("kind", "scope")
    item.setProperty("kind", "spiral")  # not a kind: kept as it was
    assert item.property("kind") == "scope" and item._motion.kind == "scope"
    with qtbot.waitSignal(item.shapeChanged, timeout=WAIT):
        item.setProperty("bands", 128)
    assert len(item._levels) == 128 and item._spectrum.count == 128
    assert len(item._parts.rays) == 128
    item.go({})  # another step: left as it is
    assert not item._levels.any()
    item.go({"radial": True})  # the tour's (A1.6): generated levels round the sketch's moment
    assert item._levels.max() > 0.6 and item._motion.loud == pytest.approx(0.85)
    image = view.grabWindow()  # offscreen: the software renderer's image of it
    assert image.pixelColor(12, 22) == GROUND  # the item's corner: nothing drawn
    lay = item._parts.lay
    assert image.pixelColor(int(10 + lay.cx), int(20 + lay.cy)) != GROUND  # the middle's glow
    node = item._geometry_node(None)  # the GPU's: one node, built directly
    assert isinstance(node, QSGGeometryNode)
    geometry = node.geometry()
    assert geometry.vertexCount() == len(item._vertices)
    raw = ctypes.string_at(int(geometry.vertexData()), item._vertices.nbytes)
    assert raw == item._vertices.tobytes()
    assert item._geometry_node(node) is node
