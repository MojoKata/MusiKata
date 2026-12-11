"""Cymatic's item (src/musikata/cymaticitem.py; R11.6 to R11.6.4, R15.3, A5.3, A5.5, A5.8): a frame
painted for the software renderer, and the item in a window: its figure 3/8 of the window's shorter
side in radius and following it, its sand from the window's area at the sand chosen, drawing what is
heard, the figure following the pitch, or taking turns with Cycle pattern (R11.6.5), stopping when
paused with the last frame kept, and when hidden; the mini player's disc; the tour's still moment
and the geometry node.

The arithmetic is musikata_core.analysis.cymatic's (tests/test_analysis_cymatic.py); here the item
is drawn offscreen, where Qt Quick renders in software and the item gives an image node, and its
geometry node is built and read back directly, as the GPU's renderers would take it.

Why: it draws 60 times a second as the 3D analyzer does; one that never stops when nothing shows it
costs the battery for nothing (R11.3.2, R11.6.4), and a software renderer's picture that isn't the
GPU's shows the tour's screens and machines without a GPU something else."""

import ctypes

import numpy as np
import pytest
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QColor
from PySide6.QtQuick import QQuickView, QSGGeometryNode
from waits import WAIT

from musikata import cymaticitem, radialitem, scaling
from musikata_core.analysis import cymatic
from musikata_core.audio.stream import Recent

GROUND = QColor("#0e0d18")
STOPS = list(radialitem.STOPS)


def held(figure=9, rim=False, size=(320, 200)):
    plate = cymatic.Plate(rim=rim)
    plate.set_place(cymatic.disc_place(*size) if rim else cymatic.place(*size, *size))
    plate.hold(figure)
    return plate


# ---------- a frame painted ----------


def test_painted_the_glow_and_the_grains_are_drawn_where_they_lie():
    plate = held()
    image = cymaticitem.painted(plate, STOPS, (320, 200), 1.0)
    assert (image.width(), image.height()) == (320, 200)
    assert image.pixelColor(160, 100).alpha() > 0  # the glow at the centre
    where, points = plate.place, plate.sand.points
    lit = 0
    for x, y in points[:200]:
        px, py = round(where.cx + x * where.unit), round(where.cy + y * where.unit)
        if 1 <= px < 319 and 1 <= py < 199:
            lit += image.pixelColor(px, py).alpha() > image.pixelColor(160, 100).alpha()
    assert lit > 150  # most grains brighter than the glow under them
    retina = cymaticitem.painted(plate, STOPS, (320, 200), 2.0)
    assert (retina.width(), retina.height(), retina.devicePixelRatio()) == (640, 400, 2.0)
    disc = cymaticitem.painted(held(3, True, (96, 96)), STOPS, (96, 96), 1.0)
    assert disc.pixelColor(48, 0).alpha() > 0  # the rim, at the top
    assert disc.pixelColor(2, 2).alpha() == 0  # outside the disc: nothing
    nothing = cymaticitem.painted(cymatic.Plate(), STOPS, (40, 30), 1.0)
    assert nothing.pixelColor(20, 15).alpha() == 0  # no place yet: nothing drawn


# ---------- the item in a window ----------


class Playing(QObject):
    """The Player bridge as the item sees it: its analyzer's ring, holding a tone heard."""

    def __init__(self, hz=440.0):
        super().__init__()
        self.analyzer = Recent()
        self.analyzer.start(48_000, 2)
        self.hz = hz

    def sound(self):
        """A tenth of a second more heard (as the device's copies are)."""
        recent = self.analyzer
        start = recent._end
        t = (start + np.arange(4_800)) / 48_000
        wave = (0.5 * np.sin(2 * np.pi * self.hz * t)).astype(np.float32)
        recent.add(np.stack([wave, wave], axis=1), start)
        recent.hear(start + 4_800)


@pytest.fixture
def view(qapp, qtbot):
    cymaticitem.register()
    v = QQuickView()
    v.setColor(GROUND)
    v.setSource(QUrl("data:text/plain,"))
    yield v
    v.close()


def shown(view, qtbot, player, disc=False):
    view.engine().rootContext().setContextProperty("thePlayer", player)
    qml = (
        "import QtQuick\nimport MusiKata\nRectangle { width: 500; height: 400; color: '#0e0d18'\n"
        "  property bool on: false\n"
        "  Cymatic { objectName: 'c'; x: 10; y: 20; width: 480; height: 360;"
        f" disc: {'true' if disc else 'false'}; player: thePlayer; playing: parent.on }} }}"
    )
    view.setSource(QUrl("data:text/plain," + qml))
    view.show()
    qtbot.waitExposed(view, timeout=WAIT)
    return view.rootObject().findChild(cymaticitem.Cymatic, "c")


def test_its_figure_follows_its_windows_shorter_side_and_its_sand_the_windows_area(view, qtbot):
    item = shown(view, qtbot, Playing())
    where = item._plate.place
    assert where.unit == pytest.approx(0.375 * 400) and (where.cx, where.cy) == (240.0, 180.0)
    assert item.property("grains") == cymatic.grain_count(500, 400) == len(item._plate.sand)
    assert item.clip()  # the sand's box is the window's: the item keeps it to itself
    view.resize(800, 600)  # the window resized: the figure and the sand follow it
    qtbot.waitUntil(lambda: item._plate.place.unit == pytest.approx(0.375 * 600), timeout=WAIT)
    assert len(item._plate.sand) == cymatic.grain_count(800, 600)
    view.contentItem().setProperty(scaling.SCALE, 2.0)  # Text size at 200 % (R18.3)
    view.resize(800, 601)
    qtbot.waitUntil(lambda: item._plate.place.unit == pytest.approx(0.375 * 601 / 2), timeout=WAIT)
    view.contentItem().setProperty(scaling.SCALE, 1.0)
    with qtbot.waitSignal(item.sandChanged, timeout=WAIT):
        item.setProperty("sand", "fine")
    item.setProperty("sand", "gravel")  # not a sand: kept as it was
    assert item.property("sand") == "fine"
    assert len(item._plate.sand) == cymatic.grain_count(800, 601, "fine")
    item.setProperty("colours", [QColor("red"), QColor("blue")])
    assert [QColor(c).name() for c in item.property("colours")] == ["#ff0000", "#0000ff"]
    item.setProperty("colours", [])  # none: the gradient's own
    assert [QColor(c).name() for c in item.property("colours")] == [c.name() for c in STOPS]


def test_the_mini_players_disc_fills_its_square_with_2000_grains(view, qtbot):
    item = shown(view, qtbot, Playing(), disc=True)
    assert item.property("disc") and item._plate.rim
    where = item._plate.place
    assert (where.cx, where.cy, where.unit, where.box) == (240.0, 180.0, 180.0, None)
    assert len(item._plate.sand) == 2000
    item.setProperty("disc", False)  # back to Now Playing's: a new plate, rimless
    assert not item._plate.rim and item._plate.place.box is not None


@pytest.mark.slow
def test_playing_it_draws_what_is_heard_and_paused_it_stops_its_last_frame_kept(view, qtbot):
    player = Playing(440.0)  # A
    item = shown(view, qtbot, player)
    assert not item.property("running") and not player.analyzer.on  # paused: nothing copied
    assert item.property("figure") == 0  # C, the simplest, until a pitch leads
    view.rootObject().setProperty("on", True)
    assert item.property("running") and player.analyzer.on and item.property("fps") == 60

    def heard():
        player.sound()
        return item.property("figure") == 9 and item._plate.loud > 0.5

    qtbot.waitUntil(heard, timeout=WAIT)  # the figure follows the pitch heard (R11.6.1)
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


@pytest.mark.slow
def test_cycling_its_figures_take_turns_from_the_one_on_screen_as_it_draws(view, qtbot):
    """R11.6.5: checked, the figures take turns from the one on screen, up, each held its
    interval, whatever is heard; paused, the count stops; unchecked, the music picks it again from
    the figure on screen; a new plate (the disc, a window gone) keeps the choice."""
    player = Playing(440.0)  # A heard: the music would pick 9
    item = shown(view, qtbot, player)
    item.go({"cymatic": 4})  # the figure on screen: E
    assert not item.property("cycle") and item.property("cycleSeconds") == cymatic.CYCLE
    with qtbot.waitSignal(item.cycleChanged, timeout=WAIT):
        item.setProperty("cycleSeconds", 0.2)
    item.setProperty("cycleSeconds", 0)  # no interval: kept as it was
    with qtbot.waitSignal(item.cycleChanged, timeout=WAIT):
        item.setProperty("cycle", True)
    assert item._plate.cycle.figure == 4 and item._plate.cycle.interval == 0.2
    view.rootObject().setProperty("on", True)
    seen = [4]

    def turned():
        player.sound()
        figure = item.property("figure")
        if figure != seen[-1]:
            seen.append(figure)
        return len(seen) >= 3

    qtbot.waitUntil(turned, timeout=WAIT)
    assert seen[:3] == [4, 5, 6]  # up from E, a turn each interval, not the A heard
    view.rootObject().setProperty("on", False)  # paused: the count stops
    figure = item.property("figure")
    with qtbot.assertNotEmitted(item.figureChanged, wait=300):  # longer than an interval
        pass
    assert item.property("figure") == figure
    item.setProperty("cycleSeconds", 10)  # a new interval: the cycle keeps its figure
    assert item._plate.cycle.interval == 10.0 and item.property("figure") == figure
    item.setProperty("cycle", False)  # unchecked: the music picks it, from the figure on screen
    assert item._plate.cycle is None and item._plate.leader.figure == figure
    item.setProperty("cycle", True)
    item.setProperty("disc", True)  # the mini player's plate: cycling too, at the same interval
    assert item._plate.rim and item._plate.cycle.interval == 10.0
    item.setParentItem(None)  # its window gone: the new plate keeps the choice
    qtbot.waitUntil(lambda: item._plate.place is None, timeout=WAIT)
    assert item._plate.cycle is not None and item._plate.cycle.interval == 10.0


def test_the_tours_still_moment_and_its_geometry_node(view, qtbot):
    item = shown(view, qtbot, Playing())
    item.go({})  # another step: left as it is
    item.go({"cymatic": True})  # not a figure: left as it is
    assert item.property("figure") == 0
    with qtbot.waitSignal(item.figureChanged, timeout=WAIT):
        item.go({"cymatic": 7})  # the tour's (A1.6): the sand settled on G's lines
    assert item.property("figure") == 7 and item._plate.loud == pytest.approx(0.7)
    item.go({"cymatic": 9, "cymaticHeard": True})  # N20: as if music were heard
    assert item.property("figure") == 9 and (item._plate.loud, item._plate.kick) == cymatic.HEARD
    image = view.grabWindow()  # offscreen: the software renderer's image of it
    assert image.pixelColor(250, 200) != GROUND  # the glow at its middle
    node = item._geometry_node(None)  # the GPU's: one node, built directly
    assert isinstance(node, QSGGeometryNode)
    geometry = node.geometry()
    assert geometry.vertexCount() == len(item._vertices)
    assert geometry.vertexCount() == 3 * cymatic.STEPS_ROUND + 6 * len(item._plate.sand)
    raw = ctypes.string_at(int(geometry.vertexData()), item._vertices.nbytes)
    assert raw == item._vertices.tobytes()
    assert item._geometry_node(node) is node


def test_hidden_it_works_nothing_out_and_its_window_gone_it_lets_go_of_its_sand(view, qtbot):
    # every window has Now Playing's Cymatic made, hidden till it is chosen (A5.5): it lays out
    # no sand till then, and a closed window's husk keeps none (A1.3)
    view.engine().rootContext().setContextProperty("thePlayer", Playing())
    qml = (
        "import QtQuick\nimport MusiKata\nRectangle { width: 500; height: 400\n"
        "  Cymatic { objectName: 'c'; anchors.fill: parent; visible: false; player: thePlayer } }"
    )
    view.setSource(QUrl("data:text/plain," + qml))
    view.show()
    qtbot.waitExposed(view, timeout=WAIT)
    item = view.rootObject().findChild(cymaticitem.Cymatic, "c")
    view.resize(600, 450)
    qtbot.waitUntil(lambda: view.width() == 600, timeout=WAIT)  # the window resized
    assert item._plate.place is None and len(item._plate.sand) == 0
    item.setVisible(True)  # chosen: laid out at once
    assert item._plate.place is not None and len(item._plate.sand) == cymatic.grain_count(600, 450)
    assert item._plate.place.cx == 250.0  # its own width, the window's for its sand
    item._let_go(view)  # still its window: kept
    assert len(item._plate.sand)
    item.setParentItem(None)  # out of the window, as when the window goes
    qtbot.waitUntil(lambda: item._plate.place is None, timeout=WAIT)
    assert len(item._vertices) == 0
