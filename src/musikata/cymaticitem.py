"""Cymatic's Qt Quick item (R11.6 to R11.6.4, A5.8): sand on a round plate shaken by what is
playing now, gathering on the still lines of the figure its strongest pitch class picks
(musikata_core.analysis.cymatic), fed as the 3D analyzer is (analyzeritem.py's `Paced`: the
analyzer's ring, R11.3.2's frame rate, and stopping when hidden, minimized or paused, the last frame
kept).

Now Playing's plate has no rim: the figure is 3/8 of its window's shorter side in radius, in the
interface's pixels, so at any Text size it is the same share of the window (R18.3), centred in
the item, which fills the view; the sand lives in a box the window's size round that centre, as
many grains as the window's area asks at the `sand` chosen (Fine, Medium or Coarse, R11.6.3), so
as the view grows into the room of the bar slid away (R11.4.2) it grows over sand already there.
The item clips what it draws to itself. With `disc`, the mini player's Radial cymatic (R15.3), the
plate is a disc filling the item's square, with its faint disc and thin rim, 2,000 grains shaken
tighter. With `cycle` (Cycle pattern, R11.6.5) its figures take turns, each held `cycleSeconds`,
counted from the frames it draws, starting at the figure on screen; unchecked, the music picks it
again (`cymatic.Plate.set_cycle`). Now Playing's and the mini player's are bound to the same
setting (NowPlayingView's `cycle` and `cycleSeconds`), each its own plate and count.

It builds its geometry for the scene graph as the radial analyzers do (radialitem.py): one geometry
node of triangles coloured per vertex (A5.3), the plate's glow then each grain a square, the
vertices made by the core in the node's own layout and copied in at once. Qt Quick's software
renderer draws no custom geometry, so there the glow is painted with `QPainter` and the grains put
into the image's pixels by the core (`cymatic.splat`), shown by one image node made at the first
render (`painted`)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QPointF, Qt, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QRadialGradient
from PySide6.QtQml import qmlRegisterType
from PySide6.QtQuick import (
    QQuickItem,
    QQuickWindow,
    QSGGeometry,
    QSGGeometryNode,
    QSGNode,
    QSGRendererInterface,
    QSGVertexColorMaterial,
)

from musikata_core.analysis import cymatic, radial

from .analyzeritem import Paced
from .radialitem import STOPS, rgb_of
from .scaling import ratio_of, scale_of
from .waveitem import attributes, fill, image_node


def _with_alpha(rgb: Sequence[int], alpha: float) -> QColor:
    colour = QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))
    colour.setAlphaF(min(1.0, max(0.0, alpha)))
    return colour


def painted(plate: cymatic.Plate, stops: list[QColor], size: tuple[int, int],
            ratio: float) -> QImage:  # fmt: skip
    """The frame painted into an image of `size` (in the item's pixels) at the display's pixel
    `ratio`, for Qt Quick's software renderer: the plate's glow as a radial gradient (the disc's
    with its rim), then the grains, each a square of whole pixels (`cymatic.splat`)."""
    width, height = (max(1, math.ceil(v * ratio)) for v in size)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    where = plate.place
    if where is None:
        return image
    rgb = rgb_of(stops)
    cyan, middle = (
        c[:3].tolist() for c in radial.colours(np.array([0.0, 0.5], np.float32), 1.0, rgb)
    )
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    centre = QPointF(where.cx, where.cy)
    if where.box is not None:
        reach = max(1e-3, cymatic.GLOW_REACH * size[1])
        glow = QRadialGradient(centre, reach)
        glow.setColorAt(0.0, _with_alpha(middle, cymatic.GLOW))
        glow.setColorAt(1.0, _with_alpha(middle, 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
    else:
        reach = where.unit
        glow = QRadialGradient(centre, reach)
        inner, mid, rim = cymatic.DISC_GLOW
        glow.setColorAt(0.0, _with_alpha(middle, inner))
        glow.setColorAt(cymatic.DISC_GLOW_AT, _with_alpha(middle, mid))
        glow.setColorAt(1.0, _with_alpha(cyan, rim))
        painter.setPen(QPen(_with_alpha((255, 255, 255), cymatic.RIM_ALPHA), cymatic.RIM_WIDTH))
    painter.setBrush(QBrush(glow))
    painter.drawEllipse(centre, reach, reach)
    grains = cymatic.splat(plate, size, ratio, rgb)
    shown = QImage(grains.data, width, height, width * 4,
                   QImage.Format.Format_RGBA8888_Premultiplied)  # fmt: skip
    shown.setDevicePixelRatio(ratio)
    painter.drawImage(QPointF(0, 0), shown)
    painter.end()
    return image


class Cymatic(Paced):
    """Cymatic as QML places it (`Cymatic` of `import MusiKata`): the sand (`Paced` feeding it what
    is heard) on a plate with no rim, or with `disc` the mini player's disc with its rim, its
    grains at the `sand` chosen (fine, medium or coarse), in the gradient of `colours` (R6.2's
    cyan, violet and pink). `figure` is the figure drawn, its pitch class (0 C to 11 B); with
    `cycle` the figures take turns, each `cycleSeconds` (R11.6.5)."""

    sandChanged = Signal()
    cycleChanged = Signal()  # cycle, cycleSeconds
    lookChanged = Signal()  # disc, colours
    figureChanged = Signal()

    def __init__(self, parent: QQuickItem | None = None) -> None:
        super().__init__(parent)
        self.setClip(True)
        self._disc = False
        self._sand = cymatic.SAND
        self._colours = list(STOPS)
        self._cycle = False
        self._every = cymatic.CYCLE
        self._plate = cymatic.Plate()
        self._vertices: NDArray[np.void] = np.zeros(0, cymatic.VERTEX)
        self.visibleChanged.connect(self._resized)  # laid out only once it is shown
        self.windowChanged.connect(self._let_go)

    # ---------- what QML sets ----------

    def _set_sand(self, sand: str) -> None:
        if sand in cymatic.SANDS and sand != self._sand:
            self._sand = sand
            self.sandChanged.emit()
            self._reshape()

    def _set_cycle(self, on: bool) -> None:
        if on != self._cycle:
            self._cycle = on
            self._plate.set_cycle(on, self._every)
            self.cycleChanged.emit()

    def _set_every(self, seconds: float) -> None:
        if seconds > 0 and seconds != self._every:
            self._every = float(seconds)
            self._plate.set_cycle(self._cycle, self._every)
            self.cycleChanged.emit()

    def _new_plate(self) -> cymatic.Plate:
        plate = cymatic.Plate(rim=self._disc)
        plate.set_cycle(self._cycle, self._every)
        return plate

    def _set_disc(self, disc: bool) -> None:
        if disc != self._disc:
            self._disc = disc
            self._plate = self._new_plate()
            self.lookChanged.emit()
            self._reshape()

    def _set_colours(self, colours: list[object]) -> None:
        found = [QColor(c) for c in colours or []] or list(STOPS)
        if [c.rgba() for c in found] != [c.rgba() for c in self._colours]:
            self._colours = found
            self.lookChanged.emit()
            self._reshape()

    sand = QtProperty(str, lambda self: self._sand, _set_sand, notify=sandChanged)
    disc = QtProperty(bool, lambda self: self._disc, _set_disc, notify=lookChanged)
    colours = QtProperty(list, lambda self: self._colours, _set_colours, notify=lookChanged)
    cycle = QtProperty(bool, lambda self: self._cycle, _set_cycle, notify=cycleChanged)
    cycleSeconds = QtProperty(float, lambda self: self._every, _set_every, notify=cycleChanged)
    figure = QtProperty(int, lambda self: self._plate.figure, notify=figureChanged)
    grains = QtProperty(int, lambda self: len(self._plate.sand), notify=figureChanged)

    # ---------- a frame ----------

    def _watch(self, window: QQuickWindow) -> None:
        """Its window's size, which the plate's and the sand's follow (R11.6)."""
        window.widthChanged.connect(self._resized)
        window.heightChanged.connect(self._resized)

    @Slot()
    def _resized(self) -> None:
        self._reshape()

    @Slot(QQuickWindow)
    def _let_go(self, window: QQuickWindow | None) -> None:
        """Its window gone: its sand and fields let go, as the item itself is kept as a husk while
        PySide keeps its wrapper (A1.3), a few megabytes each."""
        if window is None:
            self._plate = self._new_plate()
            self._vertices = np.zeros(0, cymatic.VERTEX)

    def _advance(self, levels: NDArray[np.float32], block: NDArray[np.float32] | None,
                 seconds: float) -> None:  # fmt: skip
        """The figure, the loudness and the sand moved on by the frame's time and what was
        heard."""
        figure = self._plate.figure
        self._plate.advance(levels, block, self._spectrum.rate, seconds)
        if self._plate.figure != figure:
            self.figureChanged.emit()

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"cymatic": 9} shows the sand settled on that figure (A's), as
        the mockups draw it, as a paused one stays; with "cymaticHeard", shaken as by music
        heard (N20: cymatic.HEARD)."""
        figure = step.get("cymatic")
        if isinstance(figure, int) and not isinstance(figure, bool):
            self._reshape()
            self._plate.hold(figure, *(cymatic.HEARD if step.get("cymaticHeard") is True else ()))
            self.figureChanged.emit()
            self._reshape()

    def _place(self) -> cymatic.Place:
        if self._disc:
            return cymatic.disc_place(self.width(), self.height())
        window = self.window()
        wide, high = self.width(), self.height()
        if window is not None:  # the window's, in the interface's pixels (R18.3)
            scale = scale_of(window)
            wide, high = window.width() / scale, window.height() / scale
        return cymatic.place(self.width(), self.height(), wide, high, self._sand)

    def _reshape(self) -> None:
        """The plate laid out at the item's size (its sand made as many grains as it holds), and
        its vertices, while it is shown; hidden (another visualization chosen, another layout),
        nothing, till it is shown again."""
        if not hasattr(self, "_plate"):  # Paced's own making, before this one's
            return
        if not self.isVisible():  # nothing is worked out for a plate no one sees (A5.5)
            return
        where = self._place()
        if where != self._plate.place:
            had = len(self._plate.sand)
            self._plate.set_place(where)
            if len(self._plate.sand) != had:
                self.figureChanged.emit()
        self._vertices = cymatic.vertices(self._plate, self.height(), rgb_of(self._colours))
        self.update()

    # ---------- the scene graph's sync (the render thread, the GUI thread waiting) ----------

    def updatePaintNode(self, old: QSGNode | None, data: object) -> QSGNode:  # noqa: N802
        window = self.window()
        if window is None:
            return old if old is not None else QSGNode()
        if window.rendererInterface().graphicsApi() == QSGRendererInterface.GraphicsApi.Software:
            size = (max(1, math.ceil(self.width())), max(1, math.ceil(self.height())))
            image = painted(self._plate, self._colours, size, ratio_of(window))
            return image_node(old, window, image, size)
        return self._geometry_node(old)

    def _geometry_node(self, old: QSGNode | None) -> QSGNode:
        """One geometry node: the glow and the grains, coloured per vertex."""
        node = old if isinstance(old, QSGGeometryNode) else None
        if node is None:
            node = QSGGeometryNode()
            geometry = QSGGeometry(attributes(), 0)
            geometry.setDrawingMode(QSGGeometry.DrawingMode.DrawTriangles)
            node.setGeometry(geometry)
            node.setFlag(QSGNode.Flag.OwnsGeometry, True)
            node.setMaterial(QSGVertexColorMaterial())
            node.setFlag(QSGNode.Flag.OwnsMaterial, True)
        fill(node, self._vertices)
        return node


_registered: list[bool] = []


def register() -> None:
    """Makes the item QML's `Cymatic` (`import MusiKata`), once a run."""
    if not _registered:
        # PySide's stub asks for the name as bytes; it takes str, and refuses bytes
        qmlRegisterType(Cymatic, "MusiKata", 1, 0, "Cymatic")  # type: ignore[call-overload]
        _registered.append(True)
