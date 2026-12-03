"""The cover of what's playing in the library's lists (R2.6.1, L20-playing-covers): the mini
player's Cover look (R15.3) on it, sized to the cover: the spectrum's bars along its foot and the
green progress line on its bottom edge. An album's tile, the album page's cover, Folders' tiles,
cards and list rows, Albums' list rows and a playlist's song rows each carry it (PlayingCover.qml).

How the bars and the line sit on a cover of a side is `shape`, a plain function: the mini player's
Cover is 300 pixels and its look is scaled from there, as many bars as the cover has room for up
to 28, none on a cover under 56 pixels, which has only the line. Whether the bars are shown at all
is Reduce motion's (R18.5): on, only the line (`only_line`). Match system, the default, shows them:
the system's own setting isn't read yet (#123), as resting.fade_ms has it.

The bars are one spectrum item a window (spectrumitem.CoverSpectrum, CoverBars.qml), lent to the
cover that shows them: a QML item of a Python type is never let go while its window lives (PySide
keeps its wrapper), so one made in every playing row a list makes would be kept for each."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

MINI_SIDE = 300  # the mini player's Cover, whose look every playing cover takes (R15.3)
MOST_BARS = 28  # the bars on a cover as large as it or larger (L20)
FEWEST_BARS = 4
LEAST_SIDE = 56  # bars on covers this size and up; a smaller one has only the line (R2.6.1)
NARROWEST = 3  # a bar's narrowest, in pixels: a cover with room for fewer has fewer bars
PAD, GAP = 14, 3  # the bars' inset from the cover's sides and their gap, at MINI_SIDE
FOOT = 8  # the bars' foot above the cover's bottom edge, at MINI_SIDE
THICK = 3  # the progress line's thickness, at MINI_SIDE
TALL = 0.3  # the bars' height, a share of the cover's (tints.STRIP: their shade's strip)
STUB = 2  # a bar's least height: paused, every bar is a stub (R2.6.1)


@dataclass(frozen=True)
class Shape:
    """How the bars and the line sit on a cover: `bars` of them (0: only the line), `pad` in
    from its sides and `gap` apart, `height` tall at most with their foot `foot` above its bottom
    edge, a bar at least `least` tall; the line `thick` along its bottom edge."""

    bars: int
    pad: float
    gap: float
    height: float
    foot: float
    least: float
    thick: float


def shape(side: float) -> Shape:
    """The bars and line on a cover `side` pixels square, the mini player's Cover's scaled to it
    (L20): its inset and gap, never under 3 and 1 pixels, and as many bars as fit at least
    NARROWEST wide, from FEWEST_BARS to MOST_BARS; none under LEAST_SIDE. The line is 2 pixels
    at least."""
    k = max(side, 0.0) / MINI_SIDE
    pad, gap = max(3.0, PAD * k), max(1.0, GAP * k)
    fit = int((side - 2 * pad + gap) / (NARROWEST + gap))
    bars = max(FEWEST_BARS, min(MOST_BARS, fit)) if side >= LEAST_SIDE else 0
    return Shape(
        bars=bars,
        pad=pad,
        gap=gap,
        height=side * TALL,
        foot=max(2.0, FOOT * k),
        least=STUB,
        thick=max(2.0, THICK * k),
    )


def only_line(motion: str) -> bool:
    """Whether a playing cover has only its line, no bars: Reduce motion on (R18.5)."""
    return motion == "on"


class PlayingCovers(QObject):
    """What QML asks of a playing cover (PlayingCover.qml): its `shape` by its side, and whether
    Reduce motion leaves it only the line (`still`)."""

    stillChanged = Signal()

    def __init__(self, motion: str = "system", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._motion = motion

    def set_motion(self, motion: str) -> None:
        """Reduce motion changed in Settings (R13.8, R18.5)."""
        if motion != self._motion:
            was = only_line(self._motion)
            self._motion = motion
            if only_line(motion) != was:
                self.stillChanged.emit()

    @Slot(float, result="QVariantMap")
    def shape(self, side: float) -> dict[str, float]:
        """`shape(side)` as QML reads it."""
        return asdict(shape(side))

    still = QtProperty(bool, lambda self: only_line(self._motion), notify=stillChanged)
