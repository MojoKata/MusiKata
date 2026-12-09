"""The radial analyzers' Qt Quick item (R11.5 to R11.5.3, A5.7): the spectrum of what is playing now
round a ring in the middle of the item (musikata_core.analysis.radial), the ring moving as its
`kind` says (breath, wave, scope or ripple, R11.5.2), fed as the 3D analyzer is (analyzeritem.py's
`Paced`: the analyzer's ring, R11.3.1's bands, R11.3.2's frame rate, and stopping when hidden,
minimized or paused, the last frame kept).

The ring is a fifth of its window's shorter side across (R11.5.1, `radial.ring_across`), in the
interface's pixels, so at any Text size it is the same share of the window (R18.3), followed as the
window is resized, unless `across` gives its size (the mini player's, R15.3); it is centred in the
item, and a full band's ray reaches `edge` pixels from the item's nearer edge (a share of its
shorter side by default), so as Now Playing's view grows into the room of the bar slid away
(R11.4.2) the ring keeps its size and its centre glides down with the view's middle.

It builds its geometry for the scene graph as the Disc does (discitem.py): one geometry node of
triangles coloured per vertex (A5.3), about 2,700 to 3,000 triangles a frame at 96 bands. Qt
Quick's software renderer draws no custom geometry, so there the same parts are painted into an
image shown by one image node made at the first render (`painted`): the glows as gradients and
polygons, the rays as round-ended lines, the curve and the ring as lines in their colours."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QPointF, Qt, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPolygonF, QRadialGradient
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

from musikata_core.analysis import radial

from .analyzeritem import Paced
from .scaling import ratio_of, scale_of
from .spectrumitem import generated
from .waveitem import VERTEX, attributes, fill, image_node, premultiplied

STOPS = (QColor("#22d3ee"), QColor("#a78bfa"), QColor("#f472b6"))  # R6.2's gradient, by default
BETWEEN_ALPHA = (radial.GLOW_IN + radial.GLOW_OUT) / 2  # the software renderer's one shade of it
PIECES = 32  # the software renderer's stretches of a ring's line, each in one colour


def rgb_of(colours: list[QColor]) -> list[radial.Rgb]:
    """Colours as the core's (r, g, b) rows."""
    return [(c.red(), c.green(), c.blue()) for c in colours]


def vertices_of(frame: radial.Parts, stops: list[QColor]) -> NDArray[np.void]:
    """The frame's triangles as the geometry node's vertices (VERTEX rows), their colours along
    the gradient of `stops`, premultiplied as the scene graph takes them."""
    xy, rgba = radial.vertices(frame, rgb_of(stops))
    out = np.zeros(len(xy), VERTEX)
    out["x"], out["y"] = xy[:, 0], xy[:, 1]
    if len(xy):
        out["rgba"] = premultiplied(rgba)
    return out


def _qcolour(rgba: NDArray[np.uint8]) -> QColor:
    r, g, b, a = (int(v) for v in rgba)
    return QColor(r, g, b, a)


def _line(painter: QPainter, points: NDArray[np.float32], colour: QColor, width: float) -> None:
    pen = QPen(colour, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(QPolygonF([QPointF(float(x), float(y)) for x, y in points]))


def painted(frame: radial.Parts, stops: list[QColor], size: tuple[int, int],
            ratio: float) -> QImage:  # fmt: skip
    """The frame painted into an image of `size` (in the item's pixels) at the display's pixel
    `ratio`, for Qt Quick's software renderer: the middle's glow as a radial gradient, the glow out
    to the curve a polygon a band, the rays round-ended, the curve a line a band in its colour,
    and each of the ring's strokes in PIECES lines."""
    width, height = (max(1, math.ceil(v * ratio)) for v in size)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    rgb = rgb_of(stops)
    lay = frame.lay
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    places = np.array([0.5, 0.0], np.float32)
    mid, start = (_qcolour(c) for c in radial.colours(places, frame.middle, rgb))
    start.setAlphaF(start.alphaF() / 2)
    glow = QRadialGradient(lay.cx, lay.cy, max(1e-3, lay.radius * radial.MIDDLE))
    glow.setColorAt(0.0, mid)
    glow.setColorAt(0.5, start)
    glow.setColorAt(1.0, QColor(start.red(), start.green(), start.blue(), 0))
    painter.setBrush(QBrush(glow))
    painter.drawEllipse(QPointF(lay.cx, lay.cy), lay.radius * radial.MIDDLE,
                        lay.radius * radial.MIDDLE)  # fmt: skip
    count = len(frame.rays)
    sub = radial.per_stretch(count) if count else 1
    shades = radial.colours(frame.ray_places, BETWEEN_ALPHA, rgb)
    for i in range(count):
        stretch = frame.curve[i * sub : (i + 1) * sub + 1]
        if i == count - 1:
            stretch = np.concatenate([stretch, frame.curve[:1]])
        a = np.arctan2(stretch[:, 1] - lay.cy, stretch[:, 0] - lay.cx)
        inner = np.stack([lay.cx + lay.radius * np.cos(a), lay.cy + lay.radius * np.sin(a)], 1)
        outline = [*stretch.tolist(), *inner[::-1].tolist()]
        painter.setBrush(QBrush(_qcolour(shades[i])))
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in outline]))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for line, colour in zip(frame.rays, radial.colours(frame.ray_places, radial.RAY_ALPHA, rgb),
                            strict=True):  # fmt: skip
        _line(painter, line.reshape(2, 2), _qcolour(colour), frame.ray_width)
    curve_colours = radial.colours(frame.ray_places, 1.0, rgb)
    for i in range(count):
        stretch = frame.curve[i * sub : (i + 1) * sub + 1]
        if i == count - 1:
            stretch = np.concatenate([stretch, frame.curve[:1]])
        _line(painter, stretch, _qcolour(curve_colours[i]), radial.CURVE_WIDTH * lay.k)
    for stroke in frame.strokes:
        points = np.concatenate([stroke.points, stroke.points[:1]])
        step = max(1, math.ceil(len(stroke.points) / PIECES))
        for at in range(0, len(stroke.points), step):
            colour = radial.colours(stroke.places[at : at + 1], stroke.alpha, rgb)[0]
            _line(painter, points[at : at + step + 1], _qcolour(colour), stroke.width)
    painter.end()
    return image


class Radial(Paced):
    """A radial analyzer as QML places it (`Radial` of `import MusiKata`): the spectrum (`Paced`)
    round a ring of its `kind` (R11.5.2; "plate", no ring, round Radial cymatic's sand plate,
    R15.3), `across` pixels across or a fifth of its window's
    shorter side when 0 (R11.5.1), its full rays `edge` pixels from the item's edge or a share of
    its shorter side when negative, in the gradient of `colours` (R6.2's cyan, violet and pink)."""

    kindChanged = Signal()
    lookChanged = Signal()  # across, edge, colours

    def __init__(self, parent: QQuickItem | None = None) -> None:
        super().__init__(parent)
        self._motion = radial.Motion()
        self._levels = np.zeros(self._bands, np.float32)
        self._across = 0.0
        self._edge = -1.0
        self._colours = list(STOPS)
        self._parts = radial.parts(self._levels, self._motion, radial.place(0, 0, 0))
        self._vertices = np.zeros(0, VERTEX)

    # ---------- what QML sets ----------

    def _set_kind(self, kind: str) -> None:
        if kind in (*radial.KINDS, radial.PLATE) and kind != self._motion.kind:
            self._motion.kind = kind
            self.kindChanged.emit()
            self._reshape()

    def _set_across(self, across: float) -> None:
        if across != self._across:
            self._across = across
            self.lookChanged.emit()
            self._reshape()

    def _set_edge(self, edge: float) -> None:
        if edge != self._edge:
            self._edge = edge
            self.lookChanged.emit()
            self._reshape()

    def _set_colours(self, colours: list[object]) -> None:
        found = [QColor(c) for c in colours or []] or list(STOPS)
        if [c.rgba() for c in found] != [c.rgba() for c in self._colours]:
            self._colours = found
            self.lookChanged.emit()
            self._reshape()

    def _renew(self) -> None:
        """New bands: their levels from nothing."""
        self._levels = np.zeros(self._bands, np.float32)
        super()._renew()

    kind = QtProperty(str, lambda self: self._motion.kind, _set_kind, notify=kindChanged)
    across = QtProperty(float, lambda self: self._across, _set_across, notify=lookChanged)
    edge = QtProperty(float, lambda self: self._edge, _set_edge, notify=lookChanged)
    colours = QtProperty(list, lambda self: self._colours, _set_colours, notify=lookChanged)

    # ---------- a frame ----------

    def _watch(self, window: QQuickWindow) -> None:
        """Its window's size, which the ring's follows (R11.5.1)."""
        window.widthChanged.connect(self._resized)
        window.heightChanged.connect(self._resized)

    @Slot()
    def _resized(self) -> None:
        self._reshape()

    def _advance(self, levels: NDArray[np.float32], block: NDArray[np.float32] | None,
                 seconds: float) -> None:  # fmt: skip
        """The bands' levels, and the ring moved on by the frame's time and what was heard."""
        self._levels = levels
        self._motion.advance(levels, block, self._spectrum.rate, seconds)

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"radial": True} shows generated levels round a still moment of
        the ring as the sketch draws it (`Motion.hold`), as a paused one stays."""
        if step.get("radial"):
            self._levels = generated(self._bands)
            self._motion.hold()
            self._reshape()

    def _layout(self) -> radial.Layout:
        across = self._across
        if across <= 0:  # the window's, in the interface's pixels (R18.3: Text size scales them)
            window = self.window()
            if window is not None:
                across = radial.ring_across(window.width(), window.height()) / scale_of(window)
        edge = self._edge if self._edge >= 0 else None
        return radial.place(self.width(), self.height(), across, edge)

    def _reshape(self) -> None:
        """The frame laid out at the item's size, and its vertices."""
        if not hasattr(self, "_motion"):  # Paced's own making, before this one's
            return
        self._parts = radial.parts(self._levels, self._motion, self._layout())
        self._vertices = vertices_of(self._parts, self._colours)
        self.update()

    # ---------- the scene graph's sync (the render thread, the GUI thread waiting) ----------

    def updatePaintNode(self, old: QSGNode | None, data: object) -> QSGNode:  # noqa: N802
        window = self.window()
        if window is None:
            return old if old is not None else QSGNode()
        if window.rendererInterface().graphicsApi() == QSGRendererInterface.GraphicsApi.Software:
            size = (max(1, math.ceil(self.width())), max(1, math.ceil(self.height())))
            image = painted(self._parts, self._colours, size, ratio_of(window))
            return image_node(old, window, image, size)
        return self._geometry_node(old)

    def _geometry_node(self, old: QSGNode | None) -> QSGNode:
        """One geometry node: the triangles, coloured per vertex."""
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
    """Makes the item QML's `Radial` (`import MusiKata`), once a run."""
    if not _registered:
        # PySide's stub asks for the name as bytes; it takes str, and refuses bytes
        qmlRegisterType(Radial, "MusiKata", 1, 0, "Radial")  # type: ignore[call-overload]
        _registered.append(True)
