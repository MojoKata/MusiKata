"""The equalizer's curve as a Qt Quick item (R19.2, N05, N06): the preset's response, its dB at
evenly spread points (equalizer.py's, from the presets' own functions, never worked out here),
drawn as a line in the gradient (cyan to violet to pink, as the mockups draw it) over a shade down
to 0 dB; and, dashed, the selected band's own curve (N05) or the ten sliders' that would replace
it (R19.6).

It is drawn as one image, painted with `QPainter` on the GUI thread when the curve, the size or a
colour changes, and shown by one image node (waveitem.py's `image_node`): slice 8 learned that
Qt Quick's software renderer, offscreen and where there is no GPU, is slow with many nodes, and
one image is drawn the same by every renderer. The render thread only takes the image.

Where the points fall (`points`) is plain arithmetic, tested without a window."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtQml import qmlRegisterType
from PySide6.QtQuick import QQuickItem, QSGNode

from .waveitem import image_node

OVERSHOOT = 1.1  # how far past the span a curve is drawn before it is cut off by the edge
SHADE_ALPHA = 0.12  # the shade under the curve, as N05 draws it
LINE = 2.4  # the curve's width, and the dashed ones'
DASHED = 1.4


def points(
    values: Sequence[float], width: float, height: float, pad_x: float, pad_y: float, span: float
) -> np.ndarray:
    """Where each of `values` (dB, evenly spread across) falls in an item `width` × `height`: x
    from `pad_x` to `width` − `pad_x`, y from +`span` dB at `pad_y` to −`span` at `height` −
    `pad_y`, 0 dB in the middle; a value past the span held a little beyond it. Rows of (x, y)."""
    n = len(values)
    if n == 0:
        return np.zeros((0, 2))
    v = np.clip(np.asarray(values, np.float64), -span * OVERSHOOT, span * OVERSHOOT)
    xs = pad_x + np.arange(n) / max(1, n - 1) * (width - 2 * pad_x)
    ys = height / 2 - v / span * (height / 2 - pad_y)
    return np.stack([xs, ys], axis=1)


def _path(rows: np.ndarray) -> QPainterPath:
    path = QPainterPath(QPointF(float(rows[0, 0]), float(rows[0, 1])))
    for x, y in rows[1:]:
        path.lineTo(float(x), float(y))
    return path


def painted(
    size: tuple[int, int],
    ratio: float,
    curve: np.ndarray,
    zero: float,
    dashed: Sequence[tuple[np.ndarray, QColor]],
    colours: dict[str, QColor],
) -> QImage:
    """The curve (rows of `points`) painted in an image of `size` at the display's pixel `ratio`:
    the shade between it and the 0 dB line at `zero`, the line in the gradient, and each of
    `dashed` dashed in its colour; the rest transparent."""
    width, height = (max(1, math.ceil(v * ratio)) for v in size)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setClipRect(QRectF(0, 0, size[0], size[1]))
    for rows, colour in dashed:
        if len(rows) > 1:
            pen = QPen(colour, DASHED, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(_path(rows))
    if len(curve) > 1:
        shade = _path(curve)
        shade.lineTo(float(curve[-1, 0]), zero)
        shade.lineTo(float(curve[0, 0]), zero)
        shade.closeSubpath()
        fill = QColor(colours["accent"])
        fill.setAlphaF(SHADE_ALPHA)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPath(shade)
        gradient = QLinearGradient(float(curve[0, 0]), 0, float(curve[-1, 0]), 0)
        gradient.setColorAt(0, colours["from"])
        gradient.setColorAt(0.5, colours["mid"])
        gradient.setColorAt(1, colours["to"])
        pen = QPen(gradient, LINE)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(_path(curve))
    painter.end()
    return image


def _colour(name: str, notify: Signal, signal: str) -> Any:
    def get(self: Curve) -> QColor:
        return self._colours[name]

    def set_(self: Curve, colour: QColor) -> None:
        if QColor(colour) != self._colours[name]:
            self._colours[name] = QColor(colour)
            self._repaint()
            getattr(self, signal).emit()

    return QtProperty(QColor, get, set_, notify=notify)


def _number(name: str, notify: Signal, signal: str) -> Any:
    def get(self: Curve) -> float:
        return float(self._numbers[name])

    def set_(self: Curve, value: float) -> None:
        if value != self._numbers[name]:
            self._numbers[name] = float(value)
            self._repaint()
            getattr(self, signal).emit()

    return QtProperty(float, get, set_, notify=notify)


def _values(name: str, notify: Signal, signal: str) -> Any:
    def get(self: Curve) -> list[float]:
        return list(self._values[name])

    def set_(self: Curve, values: list[float]) -> None:
        values = [float(v) for v in values]
        if values != self._values[name]:
            self._values[name] = values
            self._repaint()
            getattr(self, signal).emit()

    return QtProperty(list, get, set_, notify=notify)


class Curve(QQuickItem):
    """The curve as QML places it (`EqCurve` of `import MusiKata`): `values` (dB across it, evenly
    spread), `own` and `compare` dashed (empty: none), from `padX` to the width less it, `span`
    dB from the middle to `padY` from the top; drawn in `from`, `mid` and `to`, shaded in
    `accent`, the dashed ones in `ownColour` and `compareColour`."""

    curveChanged = Signal()
    lookChanged = Signal()

    def __init__(self, parent: QQuickItem | None = None) -> None:
        super().__init__(parent)
        self.setFlag(QQuickItem.Flag.ItemHasContents, True)
        self._values: dict[str, list[float]] = {"values": [], "own": [], "compare": []}
        self._numbers = {"padX": 0.0, "padY": 0.0, "span": 12.0}
        self._colours = {
            "from": QColor("#22d3ee"),
            "mid": QColor("#a78bfa"),
            "to": QColor("#f472b6"),
            "accent": QColor("#a78bfa"),
            "ownColour": QColor("#c4b5fd"),
            "compareColour": QColor("#eceef4"),
        }
        self._image = QImage()
        self.paints = 0  # how many times it was painted, for the tests
        self.windowChanged.connect(self._shown)

    values = _values("values", curveChanged, "curveChanged")
    own = _values("own", curveChanged, "curveChanged")
    compare = _values("compare", curveChanged, "curveChanged")
    padX = _number("padX", lookChanged, "lookChanged")
    padY = _number("padY", lookChanged, "lookChanged")
    span = _number("span", lookChanged, "lookChanged")
    lineFrom = _colour("from", lookChanged, "lookChanged")
    lineMid = _colour("mid", lookChanged, "lookChanged")
    lineTo = _colour("to", lookChanged, "lookChanged")
    accent = _colour("accent", lookChanged, "lookChanged")
    ownColour = _colour("ownColour", lookChanged, "lookChanged")
    compareColour = _colour("compareColour", lookChanged, "lookChanged")

    def geometryChange(self, new: QRectF | QRect, old: QRectF | QRect) -> None:  # noqa: N802
        super().geometryChange(new, old)
        if new.size() != old.size():
            self._repaint()

    def _shown(self, window: object) -> None:
        if window is not None:
            self._repaint()  # at its window's pixel ratio

    def _size(self) -> tuple[int, int]:
        return max(1, math.ceil(self.width())), max(1, math.ceil(self.height()))

    def _repaint(self) -> None:
        """The image anew, on the GUI thread, then shown at the next frame."""
        w, h = float(self.width()), float(self.height())
        pad_x, pad_y, span = (self._numbers[k] for k in ("padX", "padY", "span"))

        def at(values: list[float]) -> np.ndarray:
            return points(values, w, h, pad_x, pad_y, span)

        window = self.window()
        ratio = window.effectiveDevicePixelRatio() if window is not None else 1.0
        dashed = [(at(self._values["own"]), self._colours["ownColour"]),
                  (at(self._values["compare"]), self._colours["compareColour"])]  # fmt: skip
        self._image = painted(self._size(), ratio, at(self._values["values"]), h / 2, dashed,
                              self._colours)  # fmt: skip
        self.paints += 1
        self.update()

    def updatePaintNode(self, old: QSGNode | None, data: object) -> QSGNode:  # noqa: N802
        window = self.window()
        if window is None or self._image.isNull():
            return old if old is not None else QSGNode()
        return image_node(old, window, self._image, self._size())


_registered: list[bool] = []


def register() -> None:
    """Makes the item QML's `EqCurve` (`import MusiKata`), once a run."""
    if not _registered:
        qmlRegisterType(Curve, "MusiKata", 1, 0, "EqCurve")  # type: ignore[call-overload]
        _registered.append(True)
