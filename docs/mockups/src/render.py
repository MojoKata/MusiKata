"""Draws the MusiKata design mockups as 256-colour PNGs, dark theme.

    python docs/mockups/src/render.py [name-filter ...]

Needs PySide6 (QPainter, run offscreen) and Pillow (the 256-colour quantizing). Each screen is
drawn at 1280 x 800 and saved at twice its pixels to docs/mockups/<name>.png. The colours are
the design tokens of the requirements' R6.2 (THEME below); the music, artists and albums are
made up, and the album art is drawn from a seed. What each screen shows is in
docs/mockups/README.md.
"""

import io
import math
import os
import random
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

OUT = Path(__file__).resolve().parents[1]
# the .dmg's window (X06) is drawn by the build's own script, so the mockup shows what is built
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
# the colour palettes (R6.2.3) are the app's own
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
W, H, SCALE = 1280, 800, 2
SANS, MONO = "Noto Sans", "Noto Sans Mono"

# Design tokens, dark (R6.2). Light is derived later; dark is the design target. The colours that are a
# palette's are Neon's, the look before the palettes; the screens of EMBER are drawn in the default's
C = {
    "bg": "#0e1014", "side": "#12151b", "surface": "#171a21", "raised": "#1e222b", "hover": "#252a35",
    "sel": "#2a2550", "border": "#232731", "borderStrong": "#323744", "text": "#eceef4", "muted": "#99a0b2",
    "faint": "#838a9d", "accent": "#a78bfa", "accentHi": "#c4b5fd", "accentSoft": "#2b2450",
    "cyan": "#22d3ee", "pink": "#f472b6", "ok": "#34d399", "okSoft": "#123629", "warn": "#fbbf24",
    "warnSoft": "#3a2e12", "err": "#fb7185", "errSoft": "#3d1a22", "star": "#fbbf24", "input": "#0f1217",
    "progress": "#4ade80",
    "alarm": "#e5383b",  # the bold red "!" of the .dmg's help file (X06)
    "scrim": "#05060a", "primaryA": "#6d28d9", "primaryB": "#7c3aed", "primaryInk": "#ffffff",
    "icon0": "#22d3ee", "icon1": "#a78bfa", "icon2": "#f472b6",  # MusiKata's icon
}
EMBER = ("G01", "S05", "X06")  # the palettes' picker and what #218 changed


def wear(name):
    """Every colour drawn from here on as the palette `name` has it in the dark theme (R6.2.3)."""
    from musikata import palettes
    own = palettes.of(name)
    C.update({k: own["dark"][k] for k in palettes.TOKENS})
    C.update({f"icon{i}": c for i, c in enumerate(own["icon"])})


SIDE_W, BAR_H, PANEL_W, HEAD_H = 232, 88, 344, 64
ICONS_W = 64  # the sidebar narrowed to its icons (R6.3)
# Every grid the Finder way (#148): each kind its one tile size, as many columns as fit the view (its
# width less 28 at the left and 10 for the scroll bar), the room left over at the row's end, as
# musikata.narrow.GRIDS lays them out: a tile's width and height (its name and line under it
# included), and the room across and down between two
GRIDS = {"small": (150, 206, 18, 22), "large": (220, 280, 24, 22), "cards": (300, 96, 16, 16),
         "genres": (220, 112, 16, 16)}


def grid(view_w, kind):
    """A grid of `kind` in a view `view_w` wide: its columns, tile width and height, and the pitch
    across and down from one tile to the next."""
    w, h, gx, gy = GRIDS[kind]
    return max(1, int((view_w - 38) // (w + gx))), w, h, w + gx, h + gy

# ------------------------------------------------------------------ made-up library
ALBUMS = [
    # artist, album, year, genre, seed, tracks
    ("Lumen Drift", "Glass Harbor", 2019, "Electronic", 11, 10),
    ("The Paper Lanterns", "Northbound Static", 2021, "Indie Rock", 23, 12),
    ("Mara Okafor", "Salt & Ember", 2018, "Soul", 37, 11),
    ("Kestrel Union", "Low Orbit", 2022, "Synthwave", 41, 9),
    ("Cedar & Vale", "Quiet Acres", 2017, "Folk", 53, 13),
    ("Orbital Fern", "Spore Theory", 2020, "Ambient", 67, 8),
    ("Juniper Sixes", "Velvet Hours", 2016, "Jazz", 71, 10),
    ("Hollow Coast", "Breakwater", 2023, "Alternative", 83, 11),
    ("Nadia Reyes Trio", "Blue Hour Sessions", 2015, "Jazz", 97, 7),
    ("Static Bloom", "Neon Fieldwork", 2024, "Electronic", 101, 12),
    ("Ironwood Choir", "Hymns for Machines", 2019, "Classical", 113, 14),
    ("Ghost Meridian", "Afterlight", 2021, "Post-Rock", 127, 6),
    ("Lumen Drift", "Tide Tables", 2022, "Electronic", 131, 9),
    ("Saffron Avenue", "Paper Moons", 2014, "Pop", 139, 12),
    ("Mara Okafor", "Kindling", 2015, None, 149, 10),
]
GLASS = ["Tidewater", "Glass Harbor", "Small Hours", "Signal Fires", "Undertow", "Parallax",
         "Lowlight", "Salt in the Wires", "Breakers", "Harbor Lights (Reprise)"]
GLASS_LEN = ["4:02", "5:11", "3:47", "4:18", "6:03", "3:55", "4:40", "5:26", "3:12", "2:58"]
GLASS_RATE = [4, 5, 3, 5, 4, 3, 0, 4, 3, 4]
# Hymns for Machines, on two discs of seven (R2.6.3), as the demo library has it: disc, track, title,
# rating, time
HYMNS = [(1 + i // 7, 1 + i % 7, title, rate, length) for i, (title, rate, length) in enumerate([
    ("Fern Drift", 5, "4:12"), ("Static Fern", 4, "3:58"), ("Iron Fern", 0, "5:20"), ("Dawn Silver", 3, "4:44"),
    ("Quiet Meridian", 0, "6:31"), ("Lantern Tide", 5, "3:27"), ("Night Dawn", 5, "4:05"),
    ("Harbor Night", 4, "5:02"), ("Atlas Arc", 3, "3:49"), ("Amber Meridian", 3, "4:36"),
    ("Night Static", 0, "3:15"), ("Salt Night", 5, "4:58"), ("Salt Cinder", 0, "3:41"),
    ("Cinder Night", 3, "5:17")])]
HYMNS_PLAYS = [12, 9, 4, 7, 3, 15, 11, 8, 5, 6, 2, 10, 1, 4]


def disc_heading(p, x, y, words):
    """A disc's heading over its first song (R2.6.3), as the queue's group headings (#161): its words
    in the faint small capitals, 28 high."""
    text(p, x + 10, y + 7, words.upper(), 11, "faint", 700, h=16)
    return 28


# ------------------------------------------------------------------ painting helpers
def col(name_or_hex, alpha=None):
    c = QColor(name_or_hex) if isinstance(name_or_hex, QColor) else QColor(C.get(name_or_hex, name_or_hex))
    if alpha is not None:
        c.setAlphaF(alpha)
    return c


def font(size, weight=400, mono=False):
    f = QFont(MONO if mono else SANS)
    f.setPixelSize(int(size))
    f.setWeight(QFont.Weight(weight))
    return f


def text(p, x, y, s, size=13, color="text", weight=400, w=2000, h=None, align="left", mono=False, middle=False):
    """Text in the box (x, y, w, h), centred vertically, cut at its end to fit (in its middle when
    `middle`); returns its drawn width."""
    f = font(size, weight, mono)
    p.setFont(f)
    p.setPen(col(color))
    fm = QFontMetricsF(f)
    s = fm.elidedText(s, Qt.ElideMiddle if middle else Qt.ElideRight, w)
    h = h or size * 1.5
    a = {"left": Qt.AlignLeft, "right": Qt.AlignRight, "center": Qt.AlignHCenter}[align]
    p.drawText(QRectF(x, y, w, h), a | Qt.AlignVCenter, s)
    return fm.horizontalAdvance(s)


def tw(s, size=13, weight=400, mono=False):
    return QFontMetricsF(font(size, weight, mono)).horizontalAdvance(s)


def rect(p, x, y, w, h, r=0, fill=None, stroke=None, sw=1.0, dash=None):
    p.setBrush(QBrush(fill if isinstance(fill, (QColor, QLinearGradient, QRadialGradient)) else col(fill))
               if fill else Qt.NoBrush)
    if stroke:
        pen = QPen(col(stroke) if isinstance(stroke, str) else stroke, sw)
        if dash:
            pen.setDashPattern(dash)
        p.setPen(pen)
    else:
        p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def line(p, x1, y1, x2, y2, color="border", w=1.0):
    p.setPen(QPen(col(color), w))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def shadow(p, x, y, w, h, r, depth=18):
    for i in range(depth, 0, -2):
        rect(p, x - i * 0.5, y - i * 0.3 + 6, w + i, h + i, r + i * 0.5, col("#000000", 0.035))


def grad(x1, y1, x2, y2, stops):
    g = QLinearGradient(x1, y1, x2, y2)
    for o, c in stops:
        g.setColorAt(o, col(c) if isinstance(c, str) else c)
    return g


# ------------------------------------------------------------------ icons (stroked, 20-px grid)
def icon(p, name, cx, cy, size=18, color="muted", sw=1.7):
    s = size / 20.0
    pen = QPen(col(color), sw, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.save()
    p.translate(cx - 10 * s, cy - 10 * s)
    p.scale(s, s)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    P = QPointF

    def poly(pts, fill=False):
        if fill:
            p.setBrush(col(color))
        p.drawPolygon(QPolygonF([P(a, b) for a, b in pts]))
        p.setBrush(Qt.NoBrush)

    def path(d):
        p.drawPath(d)

    if name == "play":
        p.setPen(Qt.NoPen)
        poly([(6, 3.5), (16.5, 10), (6, 16.5)], True)
    elif name == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(col(color))
        p.drawRoundedRect(QRectF(5, 3.5, 3.6, 13), 1, 1)
        p.drawRoundedRect(QRectF(11.4, 3.5, 3.6, 13), 1, 1)
    elif name in ("next", "prev"):
        if name == "prev":
            p.translate(20, 0)
            p.scale(-1, 1)
        p.setBrush(col(color))
        p.setPen(Qt.NoPen)
        poly([(4, 4), (13, 10), (4, 16)], True)
        p.drawRoundedRect(QRectF(13.5, 4, 2.6, 12), 1, 1)
    elif name == "shuffle":
        d = QPainterPath(P(3, 6)); d.lineTo(6, 6); d.cubicTo(11, 6, 10, 14, 15, 14); d.lineTo(17, 14); path(d)
        d = QPainterPath(P(3, 14)); d.lineTo(6, 14); d.cubicTo(11, 14, 10, 6, 15, 6); d.lineTo(17, 6); path(d)
        p.drawPolyline(QPolygonF([P(14.5, 3.5), P(17, 6), P(14.5, 8.5)]))
        p.drawPolyline(QPolygonF([P(14.5, 11.5), P(17, 14), P(14.5, 16.5)]))
    elif name == "repeat":
        d = QPainterPath(P(5, 9)); d.lineTo(5, 7.5); d.quadTo(5, 5.5, 7, 5.5); d.lineTo(16, 5.5); path(d)
        d = QPainterPath(P(15, 11)); d.lineTo(15, 12.5); d.quadTo(15, 14.5, 13, 14.5); d.lineTo(4, 14.5); path(d)
        p.drawPolyline(QPolygonF([P(13.5, 3), P(16, 5.5), P(13.5, 8)]))
        p.drawPolyline(QPolygonF([P(6.5, 12), P(4, 14.5), P(6.5, 17)]))
    elif name == "search":
        p.drawEllipse(P(8.8, 8.8), 5.3, 5.3)
        p.drawLine(P(12.8, 12.8), P(16.5, 16.5))
    elif name == "grid":
        for gx, gy in ((3.5, 3.5), (11, 3.5), (3.5, 11), (11, 11)):
            p.drawRoundedRect(QRectF(gx, gy, 5.5, 5.5), 1.4, 1.4)
    elif name == "popout":   # the mini player, in a window of its own (R15)
        p.drawPolyline(QPolygonF([P(9, 4), P(4, 4), P(4, 16), P(16, 16), P(16, 11)]))
        p.drawLine(P(10, 10), P(16.5, 3.5))
        p.drawPolyline(QPolygonF([P(11.5, 3.5), P(16.5, 3.5), P(16.5, 8.5)]))
    elif name.startswith("pin"):   # Stay on top and all Spaces (R15.2, #146): `pin_<state>`, PIN_STATES
        top, spaces = name in ("pin_top", "pin_top_spaces"), name in ("pin_spaces", "pin_top_spaces")
        if spaces:   # the pin up and to the left, the stack badge at its foot on the right
            p.translate(-2.5, -1)
        poly([(7, 2.5), (13, 2.5), (12, 8), (15, 11.5), (5, 11.5), (8, 8)], fill=top)
        p.drawLine(P(10, 11.5), P(10, 17.5))
        if spaces:   # two Spaces stacked, the one behind up and to the right, a gap between them
            p.translate(2.5, 1)
            p.setPen(Qt.NoPen)
            p.setBrush(col(color))
            p.drawRoundedRect(QRectF(13.4, 10.6, 5.6, 3.4), 0.9, 0.9)
            p.drawRoundedRect(QRectF(11.4, 15.2, 5.6, 3.4), 0.9, 0.9)
            p.setBrush(Qt.NoBrush)
    elif name == "move4":   # the mini player's Move, by the keys (R15.2, R18.2)
        p.drawLine(P(10, 2.5), P(10, 17.5)); p.drawLine(P(2.5, 10), P(17.5, 10))
        for a in ((7.5, 5, 10, 2.5, 12.5, 5), (7.5, 15, 10, 17.5, 12.5, 15),
                  (5, 7.5, 2.5, 10, 5, 12.5), (15, 7.5, 17.5, 10, 15, 12.5)):
            p.drawPolyline(QPolygonF([P(a[0], a[1]), P(a[2], a[3]), P(a[4], a[5])]))
    elif name == "resize":   # and its Size
        p.drawLine(P(4.5, 15.5), P(15.5, 4.5))
        p.drawPolyline(QPolygonF([P(10, 4.5), P(15.5, 4.5), P(15.5, 10)]))
        p.drawPolyline(QPolygonF([P(4.5, 10), P(4.5, 15.5), P(10, 15.5)]))
    elif name == "nowave":
        for i, hh in enumerate((4, 9, 13, 7, 11, 5)):
            xx = 3 + i * 2.8
            p.drawLine(P(xx, 10 - hh / 2), P(xx, 10 + hh / 2))
        p.drawLine(P(3, 17), P(17, 3))
    elif name == "globe":   # online lookups (R16)
        p.drawEllipse(P(10, 10), 7, 7)
        p.drawEllipse(P(10, 10), 3, 7)
        p.drawLine(P(3, 10), P(17, 10))
    elif name == "lyrics":   # a speech bubble with lines (R17)
        d = QPainterPath(P(4.5, 3)); d.lineTo(15.5, 3); d.quadTo(17.5, 3, 17.5, 5); d.lineTo(17.5, 11.5)
        d.quadTo(17.5, 13.5, 15.5, 13.5); d.lineTo(8, 13.5); d.lineTo(4.5, 17); d.lineTo(4.5, 13.5)
        d.quadTo(2.5, 13.5, 2.5, 11.5); d.lineTo(2.5, 5); d.quadTo(2.5, 3, 4.5, 3); path(d)
        p.drawLine(P(6, 6.8), P(14, 6.8)); p.drawLine(P(6, 9.8), P(11.5, 9.8))
    elif name == "eq":   # the equalizer (R19): three sliders
        for xx, yy in ((5, 7), (10, 12.5), (15, 5.5)):
            p.drawLine(P(xx, 3), P(xx, 17))
            p.setBrush(col("bg")); p.drawEllipse(P(xx, yy), 1.9, 1.9); p.setBrush(Qt.NoBrush)
    elif name == "fire":   # Permanently delete (#152): a flame, a smaller one inside it
        d = QPainterPath(P(10, 17.5)); d.cubicTo(5.5, 17.5, 4, 14, 4.5, 11.5); d.cubicTo(5, 9, 7, 8, 7.5, 5.5)
        d.cubicTo(9.5, 7, 10, 8.5, 10, 10); d.cubicTo(11, 8.5, 12, 6, 11, 2.5); d.cubicTo(14.5, 4.5, 16, 8.5, 16, 12)
        d.cubicTo(16, 15.5, 13.5, 17.5, 10, 17.5); path(d)
        d = QPainterPath(P(10, 17.5)); d.cubicTo(8.3, 17.5, 7.6, 16, 8, 14.8); d.cubicTo(8.4, 13.6, 9.6, 13, 10, 11.8)
        d.cubicTo(11.4, 13, 12.2, 14.3, 12, 15.6); d.cubicTo(11.8, 16.8, 11, 17.5, 10, 17.5); path(d)
    elif name == "ear_off":   # Ignore (#152): an ear, a slash through it, as a muted speaker's
        d = QPainterPath(P(6.5, 8.5)); d.cubicTo(6.5, 4.8, 8.8, 2.5, 11.6, 2.5); d.cubicTo(14.5, 2.5, 16.5, 4.8, 16.5, 7.8)
        d.cubicTo(16.5, 10.6, 14.6, 11.6, 13.6, 13); d.cubicTo(12.8, 14.2, 12.9, 16.4, 10.8, 17.3)
        d.cubicTo(9.3, 17.9, 7.8, 17.2, 7.2, 16); path(d)
        d = QPainterPath(P(9.6, 8.2)); d.cubicTo(9.6, 6.6, 10.5, 5.6, 11.7, 5.6); d.cubicTo(13, 5.6, 13.8, 6.6, 13.8, 7.8)
        d.cubicTo(13.8, 9, 12.6, 9.6, 12.1, 10.6); path(d)
        p.drawLine(P(3, 3), P(17, 17))
    elif name == "find_covers":   # Find covers… (#152): a picture, a magnifier at its corner
        p.drawPolyline(QPolygonF([P(11, 14.5), P(4, 14.5), P(2.5, 13), P(2.5, 4.5), P(4, 3), P(15, 3), P(16.5, 4.5),
                                  P(16.5, 9)]))
        p.drawPolyline(QPolygonF([P(3, 12.5), P(6.5, 8.5), P(9, 11)]))
        p.drawEllipse(P(12, 6.5), 1.2, 1.2)
        p.drawEllipse(P(14, 13.5), 2.8, 2.8)
        p.drawLine(P(16, 15.5), P(18, 17.5))
    elif name == "wrench":   # Review… (#152): an open-ended wrench, its head up and to the right
        p.translate(10, 10); p.rotate(45)
        r_, cy_ = 4.2, -4.2
        box = QRectF(-r_, cy_ - r_, 2 * r_, 2 * r_)
        d = QPainterPath(P(1.4, cy_ - math.sqrt(r_ * r_ - 1.4 * 1.4)))
        d.arcTo(box, 70.5, -139.5)   # the head's right side, from the slot down to the handle
        d.lineTo(1.5, 8); d.quadTo(1.5, 9.5, 0, 9.5); d.quadTo(-1.5, 9.5, -1.5, 8)
        d.lineTo(-1.5, cy_ + math.sqrt(r_ * r_ - 1.5 * 1.5))
        d.arcTo(box, 249, -139.5)   # its left side, up to the slot
        d.lineTo(-1.4, cy_); d.lineTo(1.4, cy_); d.closeSubpath(); path(d)
    elif name == "hammer":   # Fix encoding… (#152)
        p.translate(10, 10); p.rotate(45)
        p.drawLine(P(0, -2.5), P(0, 9.5))
        p.drawRoundedRect(QRectF(-6, -7.5, 12, 5), 1.2, 1.2)
    elif name == "fingerprint":   # Identify… (#152): whorls, open at the foot
        for r_, a0, span in ((2.2, 200, 250), (4.6, 160, 300), (7, 150, 250)):
            p.drawArc(QRectF(10 - r_, 10.5 - r_, 2 * r_, 2 * r_), a0 * 16, -span * 16)
        p.drawLine(P(10, 10.5), P(10, 15))
    elif name == "copy":   # Copy (#152): two sheets, the front one whole
        p.drawPolyline(QPolygonF([P(7.5, 6), P(7.5, 3.5), P(16.5, 3.5), P(16.5, 13), P(14, 13)]))
        p.drawRoundedRect(QRectF(3.5, 7, 10, 10), 1.6, 1.6)
    elif name == "trash":
        p.drawLine(P(3.5, 5.5), P(16.5, 5.5)); p.drawPolyline(QPolygonF([P(8, 5.5), P(8.5, 3), P(11.5, 3), P(12, 5.5)]))
        poly([(5, 5.5), (15, 5.5), (14, 17), (6, 17)])
        p.drawLine(P(8.5, 8.5), P(8.8, 14)); p.drawLine(P(11.5, 8.5), P(11.2, 14))
    elif name == "expand":   # Now Playing, full view (R6.5)
        for ax, ay, dx, dy in ((3.5, 3.5, 1, 1), (16.5, 3.5, -1, 1), (3.5, 16.5, 1, -1), (16.5, 16.5, -1, -1)):
            p.drawPolyline(QPolygonF([P(ax, ay + 4.5 * dy), P(ax, ay), P(ax + 4.5 * dx, ay)]))
    elif name == "large":
        p.drawRoundedRect(QRectF(3.5, 3.5, 13, 13), 2.2, 2.2)
    elif name == "small":
        for gx in (3, 8.2, 13.4):
            for gy in (3, 8.2, 13.4):
                p.drawRoundedRect(QRectF(gx, gy, 3.6, 3.6), 0.9, 0.9)
    elif name == "cards":
        p.drawRoundedRect(QRectF(3, 3.5, 14, 5.5), 1.6, 1.6)
        p.drawRoundedRect(QRectF(3, 11, 14, 5.5), 1.6, 1.6)
    elif name == "list":
        for yy in (5, 10, 15):
            p.drawLine(P(7, yy), P(17, yy))
            p.drawPoint(P(3.5, yy))
    elif name == "album":
        p.drawEllipse(P(10, 10), 7, 7)
        p.drawEllipse(P(10, 10), 2, 2)
    elif name == "artist":
        p.drawEllipse(P(10, 7), 3.4, 3.4)
        d = QPainterPath(P(3.8, 17)); d.cubicTo(4.5, 11.5, 15.5, 11.5, 16.2, 17); path(d)
    elif name == "song":
        p.drawLine(P(8, 14.5), P(8, 3.5)); p.drawLine(P(8, 3.5), P(15, 2.5)); p.drawLine(P(15, 2.5), P(15, 12.5))
        p.setBrush(col(color)); p.drawEllipse(P(5.8, 14.8), 2.4, 2); p.drawEllipse(P(12.8, 12.8), 2.4, 2)
    elif name == "genre":
        poly([(3, 3), (10.5, 3), (17, 9.5), (9.5, 17), (3, 10.5)])
        p.drawEllipse(P(7, 7), 1.2, 1.2)
    elif name == "folder":
        d = QPainterPath(P(2.5, 6)); d.lineTo(2.5, 15.5); d.lineTo(17.5, 15.5); d.lineTo(17.5, 7); d.lineTo(9.5, 7)
        d.lineTo(8, 4.5); d.lineTo(3.5, 4.5); d.closeSubpath(); path(d)
    elif name == "playlist":
        for yy, x2 in ((4.5, 15), (9, 15), (13.5, 9)):
            p.drawLine(P(3, yy), P(x2, yy))
        p.drawLine(P(14.5, 16), P(14.5, 10)); p.drawLine(P(14.5, 10), P(17.5, 11))
        p.setBrush(col(color)); p.drawEllipse(P(13, 16), 1.8, 1.5)
    elif name == "attention":
        poly([(10, 2.8), (17.8, 16.5), (2.2, 16.5)])
        p.drawLine(P(10, 7.5), P(10, 11.5)); p.drawPoint(P(10, 14))
    elif name == "plus":
        p.drawLine(P(10, 4), P(10, 16)); p.drawLine(P(4, 10), P(16, 10))
    elif name == "close":
        p.drawLine(P(5, 5), P(15, 15)); p.drawLine(P(15, 5), P(5, 15))
    elif name == "min":
        p.drawLine(P(5, 10), P(15, 10))
    elif name == "max":
        p.drawRoundedRect(QRectF(5, 5, 10, 10), 1.5, 1.5)
    elif name == "check":
        p.drawPolyline(QPolygonF([P(4, 10.5), P(8, 14.5), P(16, 5.5)]))
    elif name == "chev_down":
        p.drawPolyline(QPolygonF([P(5.5, 8), P(10, 12.5), P(14.5, 8)]))
    elif name == "chev_right":
        p.drawPolyline(QPolygonF([P(8, 5.5), P(12.5, 10), P(8, 14.5)]))
    elif name == "chev_left":
        p.drawPolyline(QPolygonF([P(12, 5.5), P(7.5, 10), P(12, 14.5)]))
    elif name == "more":
        p.setBrush(col(color)); p.setPen(Qt.NoPen)
        for yy in (4.5, 10, 15.5):
            p.drawEllipse(P(10, yy), 1.6, 1.6)
    elif name == "volume":
        poly([(3, 7.5), (6.5, 7.5), (10.5, 4), (10.5, 16), (6.5, 12.5), (3, 12.5)])
        d = QPainterPath(P(13.5, 7)); d.quadTo(15.5, 10, 13.5, 13); path(d)
        d = QPainterPath(P(15.8, 4.8)); d.quadTo(19.5, 10, 15.8, 15.2); path(d)
    elif name == "wave":
        for i, hh in enumerate((4, 9, 13, 7, 11, 5)):
            xx = 3 + i * 2.8
            p.drawLine(P(xx, 10 - hh / 2), P(xx, 10 + hh / 2))
    elif name == "cube":
        poly([(10, 2.5), (17, 6.3), (17, 13.7), (10, 17.5), (3, 13.7), (3, 6.3)])
        p.drawPolyline(QPolygonF([P(3, 6.3), P(10, 10), P(17, 6.3)])); p.drawLine(P(10, 10), P(10, 17.5))
    elif name.startswith("radial_"):   # the radial analyzers (R11.4.5, #170): each its own ring, short rays round it
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(P(10 + 7.9 * math.cos(a), 10 + 7.9 * math.sin(a)), P(10 + 9.7 * math.cos(a), 10 + 9.7 * math.sin(a)))
        kind = name[7:]
        if kind == "breath":
            p.drawEllipse(P(10, 10), 5.2, 5.2)
        elif kind == "ripple":
            p.drawEllipse(P(10, 10), 5.4, 5.4)
            p.drawEllipse(P(10, 10), 2.4, 2.4)
        else:   # wave: a smooth ripple round it; scope: a jagged one, the sound's wave (scope_wave)
            n, f = (72, lambda t: 5.0 + 0.9 * math.cos(6 * t)) if kind == "wave" else \
                (30, lambda t: 5.0 + 1.9 * scope_wave(t))
            ts = [k / n * 2 * math.pi for k in range(n)]   # from the top, clockwise
            p.drawPolygon(QPolygonF([P(10 + f(t) * math.sin(t), 10 - f(t) * math.cos(t)) for t in ts]))
    elif name == "cymatic":   # Cymatic (R11.4.5, #172): a plate's rim, a four-lobed figure inside
        p.drawEllipse(P(10, 10), 8.6, 8.6)
        ts = [k / 64 * 2 * math.pi for k in range(64)]
        p.drawPolygon(QPolygonF([P(10 + (4.3 + 1.3 * math.cos(4 * t)) * math.sin(t),
                                   10 - (4.3 + 1.3 * math.cos(4 * t)) * math.cos(t)) for t in ts]))
    elif name == "playnext":   # Play next (#152): a short list, a small play mark on its top line
        p.setBrush(col(color)); p.setPen(Qt.NoPen)
        poly([(3, 3), (8, 6), (3, 9)], True)
        p.setPen(pen)
        p.drawLine(P(10.5, 6), P(17, 6)); p.drawLine(P(3, 11.5), P(17, 11.5)); p.drawLine(P(3, 16.5), P(17, 16.5))
    elif name == "queue":
        for yy in (4.5, 9):
            p.drawLine(P(3, yy), P(17, yy))
        p.drawLine(P(3, 13.5), P(10, 13.5))
        p.setBrush(col(color)); p.setPen(Qt.NoPen)
        poly([(13, 11.5), (17.5, 14.5), (13, 17.5)], True)
    elif name == "clear_queue":  # the queue's lines, an x in place of the last's end (#161)
        for yy, x2 in ((4.5, 17), (9, 17), (13.5, 9)):
            p.drawLine(P(3, yy), P(x2, yy))
        p.drawLine(P(12.5, 11.5), P(17, 16)); p.drawLine(P(17, 11.5), P(12.5, 16))
    elif name == "gear":
        p.drawEllipse(P(10, 10), 2.6, 2.6)
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(P(10 + 5 * math.cos(a), 10 + 5 * math.sin(a)), P(10 + 7.2 * math.cos(a), 10 + 7.2 * math.sin(a)))
        p.drawEllipse(P(10, 10), 5.2, 5.2)
    elif name == "image":
        p.drawRoundedRect(QRectF(2.5, 3.5, 15, 13), 2, 2)
        p.drawPolyline(QPolygonF([P(3, 14.5), P(8, 9.5), P(11.5, 13), P(13.5, 11), P(17, 14.5)]))
        p.drawEllipse(P(13, 7.5), 1.4, 1.4)
    elif name == "drag":
        p.setBrush(col(color)); p.setPen(Qt.NoPen)
        for xx in (7.5, 12.5):
            for yy in (5, 10, 15):
                p.drawEllipse(P(xx, yy), 1.3, 1.3)
    elif name in ("wand", "rename"):   # Rename's icon is Infer…'s wand (#156's walk thru)
        p.drawLine(P(3.5, 16.5), P(12.5, 7.5))
        for a, b, c2, d2 in ((15, 2.5, 15, 6.5), (13, 4.5, 17, 4.5), (6, 3, 6, 5.5), (4.75, 4.25, 7.25, 4.25),
                             (16, 11, 16, 13.5), (14.75, 12.25, 17.25, 12.25)):
            p.drawLine(P(a, b), P(c2, d2))
    elif name == "undo":
        d = QPainterPath(P(5, 8)); d.lineTo(12.5, 8); d.cubicTo(17.5, 8, 17.5, 16, 12.5, 16); d.lineTo(8, 16); path(d)
        p.drawPolyline(QPolygonF([P(8, 4.8), P(4.8, 8), P(8, 11.2)]))
    elif name == "file":
        poly([(5, 2.5), (11.5, 2.5), (15.5, 6.5), (15.5, 17.5), (5, 17.5)])
        p.drawPolyline(QPolygonF([P(11.5, 2.5), P(11.5, 6.5), P(15.5, 6.5)]))
    elif name == "move":
        p.drawLine(P(3, 10), P(16, 10)); p.drawPolyline(QPolygonF([P(12, 6), P(16, 10), P(12, 14)]))
    elif name == "merge":   # git's merge glyph (#152): a wishbone, a hollow circle at each end
        for cx_, cy_ in ((5, 4), (15, 4), (10, 16.5)):
            p.drawEllipse(P(cx_, cy_), 2, 2)
        d = QPainterPath(P(5, 6)); d.cubicTo(5, 10, 10, 9.5, 10, 12.5); d.lineTo(10, 14.5); path(d)
        d = QPainterPath(P(15, 6)); d.cubicTo(15, 10, 10, 9.5, 10, 12.5); path(d)
    elif name == "heart":
        d = QPainterPath(P(10, 16.5)); d.cubicTo(1, 10, 3, 2.5, 10, 6.5); d.cubicTo(17, 2.5, 19, 10, 10, 16.5); path(d)
    elif name == "moon":   # the sleep timer (R7.10)
        a = QPainterPath(); a.addEllipse(P(10, 10), 7, 7)
        b = QPainterPath(); b.addEllipse(P(13.5, 6.5), 6, 6)
        path(a.subtracted(b))
    elif name == "sync":   # sync (R20.7): two arrows chasing each other round a circle
        box = QRectF(3.5, 3.5, 13, 13)
        for a0 in (35, 215):
            d = QPainterPath(); d.arcMoveTo(box, a0); d.arcTo(box, a0, 125); path(d)
            e = math.radians(a0 + 125)
            tx, ty = 10 + 6.5 * math.cos(e), 10 - 6.5 * math.sin(e)
            back = math.atan2(-math.cos(e), -math.sin(e)) + math.pi   # against the way the arc runs at its end
            for s_ in (0.65, -0.65):
                p.drawLine(P(tx, ty), P(tx + 3.4 * math.cos(back + s_), ty + 3.4 * math.sin(back + s_)))
    elif name == "computer":   # a computer (R20.10): a screen on its stand
        p.drawRoundedRect(QRectF(2.5, 3.5, 15, 10), 1.6, 1.6)
        p.drawLine(P(10, 13.5), P(10, 16.5)); p.drawLine(P(6.5, 16.5), P(13.5, 16.5))
    elif name == "home":   # Settings' General (R13.1): a house
        p.drawPolyline(QPolygonF([P(2.5, 10), P(10, 3.5), P(17.5, 10)]))
        p.drawPolyline(QPolygonF([P(4.8, 8.2), P(4.8, 16.5), P(15.2, 16.5), P(15.2, 8.2)]))
        p.drawPolyline(QPolygonF([P(8.4, 16.5), P(8.4, 12), P(11.6, 12), P(11.6, 16.5)]))
    elif name == "refresh":
        d = QPainterPath(); d.arcMoveTo(QRectF(3.5, 3.5, 13, 13), 60); d.arcTo(QRectF(3.5, 3.5, 13, 13), 60, 270); path(d)
        p.drawPolyline(QPolygonF([P(13.2, 2.5), P(13.4, 5.6), P(16.4, 5.2)]))
    p.restore()


def star(p, cx, cy, r, color, filled=True):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))
    p.setPen(Qt.NoPen if filled else QPen(col(color), 1.1))
    p.setBrush(col(color) if filled else Qt.NoBrush)
    p.drawPolygon(QPolygonF(pts))


def stars(p, x, cy, n, r=5.2, gap=13.5, dim="faint"):
    for i in range(5):
        star(p, x + r + i * gap, cy, r, "star" if i < n else dim, filled=i < n)
    return 5 * gap


# ------------------------------------------------------------------ album art, from a seed
PALETTES = [
    ("#0f3b57", "#22d3ee", "#f472b6"), ("#2b1055", "#7597de", "#f9c74f"), ("#3d0c11", "#d4483b", "#f6bd60"),
    ("#0b3d2e", "#40916c", "#d8f3dc"), ("#1a1423", "#a78bfa", "#fb7185"), ("#14213d", "#fca311", "#e5e5e5"),
    ("#22223b", "#9a8c98", "#f2e9e4"), ("#03045e", "#00b4d8", "#caf0f8"), ("#370617", "#e85d04", "#ffba08"),
    ("#10002b", "#c77dff", "#e0aaff"), ("#283618", "#dda15e", "#fefae0"), ("#001219", "#0a9396", "#ee9b00"),
]


def art(p, x, y, sz, seed, r=10, border=True):
    rnd = random.Random(seed)
    a, b, c = PALETTES[rnd.randrange(len(PALETTES))]
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(x, y, sz, sz), r, r)
    p.setClipPath(clip, Qt.IntersectClip if p.hasClipping() else Qt.ReplaceClip)
    rect(p, x, y, sz, sz, 0, grad(x, y, x + sz, y + sz, [(0, a), (1, b)]))
    style = rnd.randrange(4)
    if style == 0:  # sun and horizon lines
        g = QRadialGradient(x + sz * 0.5, y + sz * 0.42, sz * 0.3)
        g.setColorAt(0, col(c)); g.setColorAt(1, col(c, 0.0))
        rect(p, x, y, sz, sz, 0, g)
        p.setBrush(col(c)); p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(x + sz * 0.5, y + sz * 0.45), sz * 0.17, sz * 0.17)
        for i in range(7):
            yy = y + sz * (0.62 + i * 0.05)
            rect(p, x, yy, sz, sz * 0.012 * (1 + i * 0.5), 0, col(a, 0.9))
    elif style == 1:  # overlapping discs
        for _ in range(5):
            cx, cy, rr = x + rnd.random() * sz, y + rnd.random() * sz, sz * (0.15 + rnd.random() * 0.35)
            p.setBrush(col(rnd.choice([b, c, a]), 0.55)); p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(cx, cy), rr, rr)
    elif style == 2:  # diagonal bands
        p.translate(x + sz / 2, y + sz / 2); p.rotate(rnd.choice([-35, 30, 55])); p.translate(-(x + sz / 2), -(y + sz / 2))
        for i in range(-4, 9):
            rect(p, x - sz * 0.5, y + i * sz * 0.14, sz * 2, sz * 0.06 + rnd.random() * sz * 0.04, 0,
                 col(c if i % 2 else a, 0.35 + rnd.random() * 0.4))
    else:  # rings
        cx, cy = x + sz * (0.3 + rnd.random() * 0.4), y + sz * (0.3 + rnd.random() * 0.4)
        p.setBrush(Qt.NoBrush)
        for i in range(9, 0, -1):
            p.setPen(QPen(col(c if i % 2 else b, 0.7), sz * 0.025))
            p.drawEllipse(QPointF(cx, cy), sz * 0.07 * i, sz * 0.07 * i)
    p.restore()
    if border:
        rect(p, x, y, sz, sz, r, None, col("#ffffff", 0.06))


def art_colour(seed):
    """The cover's main colour, for tinting (R6.2.2)."""
    return PALETTES[random.Random(seed).randrange(len(PALETTES))][1]


def no_art(p, x, y, sz, r=10):
    rect(p, x, y, sz, sz, r, "raised", "borderStrong", 1.2, dash=[4, 3])
    icon(p, "image", x + sz / 2, y + sz / 2 - 8, sz * 0.22, "faint")
    text(p, x, y + sz / 2 + sz * 0.1, "No album art", max(10, sz * 0.07), "faint", w=sz, align="center")


# ------------------------------------------------------------------ waveform data
def wave_peaks(n, seed=3):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        t = i / n
        env = 0.35 + 0.45 * (math.sin(t * math.pi) ** 0.6) + 0.15 * math.sin(t * 23) * math.sin(t * 7)
        if 0.47 < t < 0.53:
            env *= 0.45  # a quiet bridge
        out.append(max(0.06, min(1.0, env * (0.55 + 0.45 * rnd.random()))))
    return out


def waveform(p, x, y, w, h, played, seed=3, bar=2.0, gap=1.2, dim="borderStrong"):
    n = int(w / (bar + gap))
    peaks = wave_peaks(n, seed)
    g = grad(x, 0, x + w * played, 0, [(0, "cyan"), (0.6, "accent"), (1, "pink")])
    for i, pk in enumerate(peaks):
        bx = x + i * (bar + gap)
        bh = max(2, pk * h)
        fill = g if bx < x + w * played else col(dim)
        rect(p, bx, y + (h - bh) / 2, bar, bh, bar / 2, fill)


# ------------------------------------------------------------------ window pieces
def window(p):
    rect(p, 0, 0, W, H, 0, "bg")


BUTTONS_W = 158  # the corner the row at the top right takes from the header: the pin and 3 buttons


def window_buttons(p, x_right=W, pin_state="off"):
    """The row at the window's top right (R6.4): full size's pin (R15.2, #159), off as full size
    starts, then minimize, maximize and close, as on Linux. The first start's window has no
    player, so no pin (`pin_state` None)."""
    for i, nm in enumerate(("close", "max", "min")):
        icon(p, nm, x_right - 22 - i * 34, 22, 14, "muted", 1.5)
    if pin_state is not None:
        pin(p, pin_state, x_right - 22 - 3 * 34, 22, 13)


def fold_button(p, x, narrowed=False):
    """The sidebar's (<) on the split line at `x`, level with the MusiKata title; (>) once it is
    narrowed to its icons (R6.3)."""
    rect(p, x - 11, 20, 22, 22, 11, "side", "borderStrong")
    icon(p, "chev_right" if narrowed else "chev_left", x, 31, 14, "muted")


def sidebar(p, active="Albums", active_pl=None, drop_on=None, root_missing=False, fold=False, scanning=None,
            attention="23", sync=None, said=None):
    """The sidebar (R6.3); `sync`, once the library is paired, the root card's sync state, or (state,
    how far) while songs are sent or received (R20.7); `said`, the card's line in place of its own."""
    rect(p, 0, 0, SIDE_W, H - BAR_H, 0, "side")
    line(p, SIDE_W - 0.5, 0, SIDE_W - 0.5, H - BAR_H, "border")
    # logo: a soft gradient tile with a waveform glyph
    rect(p, 18, 16, 30, 30, 9, grad(18, 16, 48, 46, [(0, "icon0"), (0.55, "icon1"), (1, "icon2")]))
    for i, hh in enumerate((6, 12, 17, 10, 14, 7)):
        rect(p, 23.5 + i * 3.6, 31 - hh / 2, 2, hh, 1, "#ffffff")
    text(p, 58, 19, "MusiKata", 16, "text", 700)
    y = 66

    def item(label, ic, badge=None, is_active=False, indent=False, sub=None, dropping=False):
        nonlocal y
        if is_active:
            rect(p, 10, y, SIDE_W - 20, 32, 8, "accentSoft")
            rect(p, 10, y + 8, 3, 16, 1.5, "accent")
        if dropping:
            rect(p, 10, y, SIDE_W - 20, 32, 8, col("accent", 0.22), "accent", 1.4)
        icon(p, ic, 32, y + 16, 17, "accentHi" if is_active or dropping else "muted")
        text(p, 50, y + 5, label, 13.5, "text" if is_active or dropping else "#c9cdd8", 600 if is_active else 400, w=130)
        if badge:
            bw = tw(badge, 11, 600) + 14
            rect(p, SIDE_W - 22 - bw, y + 7, bw, 18, 9, badge[1] if isinstance(badge, tuple) else "raised")
            text(p, SIDE_W - 22 - bw, y + 7, badge if isinstance(badge, str) else badge[0], 11,
                 "muted", 600, w=bw, h=18, align="center")
        if sub:
            text(p, SIDE_W - 70, y + 5, sub, 11, "faint", w=50, align="right")
        y += 34

    text(p, 22, y, "LIBRARY", 10.5, "faint", 700); y += 24
    for label, ic in (("Albums", "album"), ("Artists", "artist"), ("Songs", "song"), ("Genres", "genre"),
                      ("Folders", "folder")):
        item(label, ic, is_active=(label == active))
    y += 2
    p.save()
    item("Needs attention", "attention", badge=None, is_active=(active == "Needs attention"))
    p.restore()
    bw = 30
    rect(p, SIDE_W - 22 - bw, y - 34 + 7, bw, 18, 9, "warnSoft")
    text(p, SIDE_W - 22 - bw, y - 34 + 7, attention, 11, "warn", 700, w=bw, h=18, align="center")
    y += 14
    text(p, 22, y, "PLAYLISTS", 10.5, "faint", 700)
    icon(p, "plus", SIDE_W - 32, y + 8, 15, "muted"); y += 24
    for label, n in (("Road Trip", "42"), ("Evening Focus", "18"), ("Sunday Morning", "27"), ("Workout Mix", "35"),
                     ("Rainy Day", "21"), ("Four stars and up", "212")):
        item(label, "playlist", is_active=(label == active_pl), sub=n, dropping=(label == drop_on))
    # the music root
    y0 = H - BAR_H - 76
    rect(p, 12, y0, SIDE_W - 24, 62, 10, "errSoft" if root_missing else "surface", col("err", 0.5) if root_missing else "border")
    icon(p, "folder", 32, y0 + 20, 16, "err" if root_missing else "accentHi")
    text(p, 48, y0 + 10, "~/Music", 13, "text", 600)
    said = said or "1,412 songs · 128 albums · 9.8 GB"
    if scanning:  # a first scan under way (R2.3): files read, of those to read
        said = f"Scanning… {scanning[0]:,} of {scanning[1]:,}"
    text(p, 24, y0 + 34, "Not available" if root_missing else said, 11,
         "err" if root_missing else "muted", 600 if root_missing else 400, w=SIDE_W - 48)
    if scanning:  # the dot turning, a ring with a gap, and the bar under the line
        p.setPen(QPen(col("accent"), 2)); p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(SIDE_W - 41, y0 + 14, 10, 10), 30 * 16, 290 * 16)
        rect(p, 24, y0 + 54, SIDE_W - 48, 3, 1.5, "border")
        rect(p, 24, y0 + 54, (SIDE_W - 48) * scanning[0] / scanning[1], 3, 1.5, "accent")
    else:
        rect(p, SIDE_W - 40, y0 + 15, 8, 8, 4, "err" if root_missing else "ok")
    if sync:
        card_sync(p, y0, *(sync if isinstance(sync, tuple) else (sync,)))
    if fold:
        fold_button(p, SIDE_W)


def sidebar_icons(p, active="Albums", hovered=None):
    """The sidebar narrowed to its icons (R6.3): the app's icon, each view's (Needs attention's
    count a small badge on it), each playlist's, + and New smart playlist…, and the root's card as
    its folder with its dot; `hovered` names the one under the pointer, its tooltip shown."""
    rect(p, 0, 0, ICONS_W, H - BAR_H, 0, "side")
    line(p, ICONS_W - 0.5, 0, ICONS_W - 0.5, H - BAR_H, "border")
    cx = ICONS_W / 2
    rect(p, cx - 15, 16, 30, 30, 9, grad(cx - 15, 16, cx + 15, 46, [(0, "cyan"), (0.55, "accent"), (1, "pink")]))
    for i, hh in enumerate((6, 12, 17, 10, 14, 7)):
        rect(p, cx - 9.5 + i * 3.6, 31 - hh / 2, 2, hh, 1, "#ffffff")
    tips = []

    def item(label, ic, y, is_active=False, badge=None, tip=None):
        if is_active:
            rect(p, 10, y, ICONS_W - 20, 32, 8, "accentSoft")
            rect(p, 10, y + 8, 3, 16, 1.5, "accent")
        icon(p, ic, cx, y + 16, 17, "accentHi" if is_active else "muted")
        if badge:
            bw = tw(badge, 9, 700) + 8
            rect(p, cx + 4, y, bw, 14, 7, "warnSoft")
            text(p, cx + 4, y, badge, 9, "warn", 700, w=bw, h=14, align="center")
        if label == hovered:
            tips.append((y, tip or label))

    y = 90
    for label, ic in (("Albums", "album"), ("Artists", "artist"), ("Songs", "song"), ("Genres", "genre"),
                      ("Folders", "folder")):
        item(label, ic, y, is_active=(label == active)); y += 36
    item("Needs attention", "attention", y, badge="23", tip="Needs attention · 23"); y += 36 + 14
    line(p, 16, y, ICONS_W - 16, y, "border"); y += 14
    for label, n in (("Road Trip", "42"), ("Evening Focus", "18"), ("Sunday Morning", "27"), ("Workout Mix", "35"),
                     ("Rainy Day", "21"), ("Four stars and up", "212")):
        item(label, "playlist", y, tip=f"{label} · {n}"); y += 36
    icon(p, "plus", cx, y + 16, 17, "muted"); y += 36
    icon(p, "wand", cx, y + 16, 17, "muted")
    # the music root: its folder and dot
    y0 = H - BAR_H - 54
    rect(p, 12, y0, 40, 40, 10, "surface", "border")
    icon(p, "folder", cx, y0 + 20, 16, "accentHi")
    rect(p, 12 + 40 - 12, y0 + 4, 8, 8, 4, "ok")
    fold_button(p, ICONS_W, narrowed=True)
    for ty, tip in tips:  # the hovered one's name and count (R6.3)
        tw_ = tw(tip, 12) + 24
        rect(p, ICONS_W + 8, ty + 1, tw_, 30, 8, "raised", "borderStrong")
        text(p, ICONS_W + 20, ty + 1, tip, 12, "text", h=30, w=tw_ - 20)


def nowbar(p, playing=True, pos=0.38, title="Signal Fires", artist="Lumen Drift — Glass Harbor", seed=11,
           np_open=False, sleep=None):
    y = H - BAR_H
    rect(p, 0, y, W, BAR_H, 0, "#0b0d11")
    line(p, 0, y + 0.5, W, y + 0.5, "border")
    art(p, 16, y + 14, 60, seed, 8)
    text(p, 90, y + 18, title, 14, "text", 600, w=200)
    text(p, 90, y + 38, artist, 12, "muted", w=210)
    stars(p, 90, y + 66, 5, r=4.6, gap=12)
    # transport
    cx = W / 2
    icon(p, "shuffle", cx - 92, y + 28, 17, "accentHi")
    icon(p, "prev", cx - 46, y + 28, 17, "text")
    rect(p, cx - 18, y + 10, 36, 36, 18, "text")
    icon(p, "pause" if playing else "play", cx + (0 if playing else 1), y + 28, 16, "#0b0d11")
    icon(p, "next", cx + 46, y + 28, 17, "text")
    icon(p, "repeat", cx + 92, y + 28, 17, "muted")
    wx, ww = cx - 230, 460
    text(p, wx - 52, y + 54, "1:38", 11, "muted", w=44, align="right", mono=True)
    waveform(p, wx, y + 54, ww, 20, pos, seed=seed, bar=2, gap=1.3)
    rect(p, wx + ww * pos - 1, y + 51, 2, 26, 1, "text")
    text(p, wx + ww + 8, y + 54, "4:18", 11, "muted", w=44, mono=True)
    # right side: the queue, the volume, the mini player and, at the end, Now Playing (R6.5)
    if sleep:   # the sleep timer's moon and time left (R7.10)
        sw = tw(sleep, 11.5, 600, mono=True) + 40
        rect(p, W - 300 - sw, y + 27, sw, 28, 14, "accentSoft")
        icon(p, "moon", W - 300 - sw + 17, y + 41, 14, "accentHi")
        text(p, W - 300 - sw + 30, y + 27, sleep, 11.5, "accentHi", 600, h=28, mono=True)
    icon(p, "queue", W - 280, y + 41, 18, "muted")
    icon(p, "volume", W - 240, y + 41, 18, "muted")
    rect(p, W - 220, y + 39, 96, 4, 2, "borderStrong")
    rect(p, W - 220, y + 39, 64, 4, 2, "#c9cdd8")
    rect(p, W - 162, y + 35, 12, 12, 6, "text")
    icon(p, "popout", W - 84, y + 41, 17, "muted")
    if np_open:
        rect(p, W - 58, y + 25, 36, 32, 8, "accentSoft")
    icon(p, "expand", W - 40, y + 41, 17, "accentHi" if np_open else "muted")


def header(p, title, sub, x0=SIDE_W, x1=W, search="Search the library", toggles=True, sort="Artist",
           crumbs=None, modes=("grid", "list"), mode=0, search_w=250, back=None, typed=None):
    """The header (R6.4). On a page (an album's, an artist's), `back` is the way back in the
    title's place; `typed` is a search typed into the box, which has the focus."""
    tx = x0 + 28
    if back:  # a page: the way back where a view's title is, its own title below
        tx += text(p, tx, 16, "‹  " + back, 13, "muted", 500, h=32)
        if sub:
            text(p, tx + 14, 16, sub, 12.5, "muted", h=32)
        sub = None
    elif crumbs:  # Folders: the path under the root, never the root's name (R2.9.1)
        # the last cut with "…" where it would reach the header's tools
        tools = (x1 - (BUTTONS_W if x1 == W else 16)) - 40 - (tw("Sort: " + sort, 12.5) + 50 if sort else 0) \
            - (36 * len(modes) + 14 if toggles else 0) - (32 if search and search_w <= 40 else search_w if search else 0)
        tx += text(p, tx, 14, "/", 22, "faint", 400) + 14   # the root, as the › between levels (#143)
        for i, c in enumerate(crumbs):
            last = i == len(crumbs) - 1
            tx += text(p, tx, 14, c, 22, "text" if last else "muted", 700 if last else 600,
                       w=max(40, tools - 16 - tx) if last else 2000)
            if not last:
                tx += text(p, tx + 7, 14, "›", 22, "faint", 400) + 14
        if sub and tx + 14 + tw(sub, 12.5) > tools - 16:   # no room for the count beside the path
            sub = None
    else:
        tx += text(p, tx, 14, title, 22, "text", 700)
    if sub:
        text(p, tx + 14, 20, sub, 12.5, "muted")
    r = x1 - (BUTTONS_W if x1 == W else 16)   # leave the row at the top right its corner
    icon(p, "more", r - 14, 32, 18, "muted"); r -= 40
    if sort:
        sw = tw("Sort: " + sort, 12.5) + 40
        rect(p, r - sw, 16, sw, 32, 8, "surface", "border")
        text(p, r - sw + 12, 16, "Sort: " + sort, 12.5, "#c9cdd8", h=32)
        icon(p, "chev_down", r - 16, 32, 14, "muted"); r -= sw + 10
    if toggles:
        mw = 36 * len(modes) + 4
        rect(p, r - mw, 16, mw, 32, 8, "surface", "border")
        for i, m in enumerate(modes):
            sx = r - mw + 2 + 36 * i
            if i == mode:
                rect(p, sx, 18, 36, 28, 6, "hover")
            icon(p, m, sx + 18, 32, 16, "text" if i == mode else "muted")
        r -= mw + 10
    if search and search_w <= 40:  # a narrowed header keeps search as its icon (R6.4)
        rect(p, r - 32, 16, 32, 32, 16, "input", "border")
        icon(p, "search", r - 16, 32, 15, "muted")
    elif search and typed:  # focused, with what was typed and the caret after it; no `/` hint
        sw = search_w
        rect(p, r - sw, 16, sw, 32, 16, "input", "accent", 1.3)
        icon(p, "search", r - sw + 18, 32, 15, "muted")
        cw = text(p, r - sw + 34, 16, typed, 12.5, "text", h=32, w=sw - 50)
        rect(p, r - sw + 35 + cw, 24, 1.4, 16, 0, "text")
    elif search:
        sw = search_w
        rect(p, r - sw, 16, sw, 32, 16, "input", "border")
        icon(p, "search", r - sw + 18, 32, 15, "faint")
        text(p, r - sw + 34, 16, search, 12.5, "faint", h=32, w=sw - 70)
        rect(p, r - 34, 23, 22, 18, 5, "raised")
        text(p, r - 34, 23, "/", 11, "muted", w=22, h=18, align="center", mono=True)


def chip(p, x, y, label, fg="muted", bg="raised", h=22, ic=None, border=None, size=11.5, weight=600):
    w = tw(label, size, weight) + 18 + (16 if ic else 0)
    rect(p, x, y, w, h, h / 2, bg, border)
    if ic:
        icon(p, ic, x + 15, y + h / 2, 12, fg, 1.8)
    text(p, x + 9 + (16 if ic else 0), y, label, size, fg, weight, h=h)
    return w


def button(p, x, y, label, kind="primary", ic=None, h=34, w=None, size=13):
    pw = tw(label, size, 600) + 32 + (22 if ic else 0)
    w = w or pw
    fill, fg, stroke = {
        "primary": (grad(x, y, x + w, y + h, [(0, "primaryA"), (1, "primaryB")]), "primaryInk", None),
        "ghost": ("surface", "text", "borderStrong"),
        "quiet": (None, "accentHi", None),
        "danger": ("errSoft", "err", None),
        "destructive": ("#d92d2f", "#ffffff", None),   # what can't be undone, the built red (#152): white on it 4.8:1
    }[kind]
    rect(p, x, y, w, h, 9, fill, stroke)
    cx = x + (w - pw) / 2 + 16
    if ic:
        icon(p, ic, cx + 7, y + h / 2, 15, fg, 1.8)
        cx += 22
    text(p, cx, y, label, size, fg, 600, h=h)
    return w


def field(p, x, y, w, label, value, mixed=False, changed=False, h=34, mono=False, hint=None):
    text(p, x, y, label, 11.5, "muted", 600)
    rect(p, x, y + 20, w, h, 8, "input", "accent" if changed else "border", 1.3 if changed else 1)
    if mixed:
        text(p, x + 12, y + 20, value or "Mixed: keep each song's own", 13, "faint", h=h, w=w - 24)
    else:
        text(p, x + 12, y + 20, value, 13, "text", h=h, w=w - 24, mono=mono)
    if changed:
        rect(p, x + w - 10, y + 20 + h / 2 - 3, 6, 6, 3, "accent")
    if hint:
        text(p, x, y + 22 + h, hint, 11, "faint", w=w)


def dialog(p, w, h, title, sub=None):
    rect(p, 0, 0, W, H, 0, col("scrim", 0.62))
    x, y = (W - w) / 2, (H - h) / 2
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "surface", "borderStrong")
    text(p, x + 28, y + 22, title, 18, "text", 700, w=w - 80)
    if sub:
        text(p, x + 28, y + 50, sub, 12.5, "muted", w=w - 56)
    icon(p, "close", x + w - 30, y + 34, 15, "muted")
    return x, y


def toggle(p, x, y, on=True):
    rect(p, x, y, 36, 20, 10, "accent" if on else "borderStrong")
    rect(p, x + (18 if on else 2), y + 2, 16, 16, 8, "#ffffff")


def radio(p, x, y, on):
    rect(p, x, y, 16, 16, 8, None, "accent" if on else "borderStrong", 1.6)
    if on:
        rect(p, x + 4, y + 4, 8, 8, 4, "accent")


def checkbox(p, x, y, on, partial=False):
    rect(p, x, y, 16, 16, 4.5, "accent" if on or partial else None, None if on or partial else "borderStrong", 1.5)
    if on:
        icon(p, "check", x + 8, y + 8, 13, "#ffffff", 2.2)
    elif partial:
        rect(p, x + 4, y + 7, 8, 2, 1, "#ffffff")


def table_header(p, x, y, cols, w_total):
    rect(p, x, y, w_total, 32, 0, "bg")
    for label, cx, cw, al in cols:
        text(p, cx, y, label, 11, "faint", 700, w=cw, h=32, align=al)
    line(p, x, y + 32, x + w_total, y + 32, "border")


# ------------------------------------------------------------------ screens
def x01_first_run(p):
    window(p)
    window_buttons(p, pin_state=None)  # no player yet: no pin
    g = QRadialGradient(W / 2, 250, 520)
    g.setColorAt(0, col("accent", 0.16)); g.setColorAt(1, col("accent", 0.0))
    rect(p, 0, 0, W, H, 0, g)
    rect(p, W / 2 - 34, 92, 68, 68, 20, grad(0, 92, 0, 160, [(0, "cyan"), (0.55, "accent"), (1, "pink")]))
    for i, hh in enumerate((14, 28, 40, 22, 32, 16)):
        rect(p, W / 2 - 22 + i * 8.4, 126 - hh / 2, 4.4, hh, 2.2, "#ffffff")
    text(p, 0, 182, "Welcome to MusiKata", 30, "text", 700, w=W, align="center")
    text(p, 0, 228, "Point it at the folder your music lives in. Nothing is changed until you say so.", 15,
         "muted", w=W, align="center")
    bx, by, bw, bh = W / 2 - 330, 280, 660, 190
    rect(p, bx, by, bw, bh, 18, col("accent", 0.06), "accent", 1.5, dash=[6, 4])
    icon(p, "folder", W / 2, by + 52, 40, "accentHi", 1.5)
    text(p, bx, by + 84, "Drop your music folder here", 17, "text", 600, w=bw, align="center")
    text(p, bx, by + 110, "or", 12.5, "faint", w=bw, align="center")
    button(p, W / 2 - 160, by + 136, "Choose folder…", "primary", "folder", w=150)
    button(p, W / 2 + 10, by + 136, "Use ~/Music", "ghost", w=150)
    y = 512
    for i, (ic, head, body) in enumerate((
        ("wand", "Tags from paths", "Artist/Album/01 - Title.mp3 becomes tags, shown before anything is written."),
        ("image", "Album art, sorted", "Finds folder images and embedded art, and puts the same cover on every track."),
        ("playlist", "Plain playlists", "M3U playlists with relative paths, readable by any other player."),
    )):
        x = W / 2 - 450 + i * 306
        rect(p, x, y, 288, 112, 14, "surface", "border")
        rect(p, x + 18, y + 18, 34, 34, 10, "accentSoft")
        icon(p, ic, x + 35, y + 35, 18, "accentHi")
        text(p, x + 64, y + 22, head, 14, "text", 600)
        p.setFont(font(12)); p.setPen(col("muted"))
        p.drawText(QRectF(x + 18, y + 60, 252, 44), Qt.TextWordWrap, body)
    text(p, 0, 660, "Supported: MP3, FLAC, M4A/AAC, Ogg Vorbis, Opus, WAV, AIFF", 12, "faint", w=W, align="center")


ALBUMS_SELECTED = ("Northbound Static", "Low Orbit")   # L01's selection (#155 item 3)
ALBUM_HOVER = "Salt & Ember"


def l01_albums(p, missing=False, select=False, sync=None):
    """Albums (R2.6); `select`, two albums selected and the pointer on a third (#155 item 3): a
    selected tile outlined in the accent with its checkbox ticked, as Folders' are; the one under
    the pointer with its checkbox and its Play at the cover's bottom right, Folders' size; the
    selection bar."""
    window(p)
    sidebar(p, "Albums", root_missing=missing, fold=not missing, sync=sync)
    header(p, "Albums", "128 albums")
    window_buttons(p)
    x0, y0 = SIDE_W + 28, 76
    if missing:  # R2.10: the library is kept, playing and changes wait
        bw = W - x0 - 28
        rect(p, x0, 72, bw, 62, 12, "errSoft", col("err", 0.45))
        icon(p, "attention", x0 + 24, 103, 18, "err")
        text(p, x0 + 46, 80, "~/Music isn't available. Its drive may be unplugged or its share not mounted.", 13.5,
             "text", 600, w=bw - 380)
        text(p, x0 + 46, 102, "Your library is kept. Playing and changes to files wait until it's back.", 12,
             "muted", w=bw - 380)
        bx = x0 + bw - 16
        bx -= button(p, bx - 206, 86, "Choose another folder…", "quiet", "folder", w=206, h=34, size=12.5) + 8
        button(p, bx - 112, 86, "Try again", "ghost", "refresh", w=112, h=34, size=12.5)
        y0 += 74
    # genre chips
    cx = x0
    for i, g in enumerate(("All", "Electronic", "Indie Rock", "Jazz", "Soul", "Folk", "Ambient", "Synthwave",
                           "Post-Rock", "More…")):
        on = i == 0
        cx += chip(p, cx, y0, g, "text" if on else "muted", "accentSoft" if on else "surface", 28,
                   border=None if on else "border", size=12, weight=600 if on else 500) + 8
    cols, card, _h, across, down = grid(W - SIDE_W, "small")   # Albums' tiles are Small images' (R2.9.4)
    x0 += 4
    y = y0 + 60
    for i, (artist, album, year, genre, seed, n) in enumerate(ALBUMS[:12]):
        r, c = divmod(i, cols)
        x = x0 + c * across
        yy = y + r * down
        if album == "Kindling":
            no_art(p, x, yy, card)
        else:
            art(p, x, yy, card, seed)
        if i == 0 and not missing:   # the playing album: outlined, the spectrum on its cover (#146)
            playing_cover(p, x, yy, card, 10)
            rect(p, x - 3, yy - 3, card + 6, card + 6, 12, None, "accent", 2)
        if select and album in ALBUMS_SELECTED:   # selected: outlined, its checkbox ticked (Folders')
            rect(p, x - 3, yy - 3, card + 6, card + 6, 12, None, "accent", 2)
            round_check(p, x + 10, yy + 10, True)
        if select and album == ALBUM_HOVER:   # under the pointer: its checkbox, and Play at the bottom right
            rect(p, x, yy, card, card, 10, col("#000000", 0.30))
            round_check(p, x + 10, yy + 10, False)
            rect(p, x + card - 52, yy + card - 52, 42, 42, 21, "#ffffff")
            icon(p, "play", x + card - 30, yy + card - 31, 18, "#111111")
            hover_at = (x + card * 0.42, yy + card * 0.55)
        if not missing and album in ("Glass Harbor", "Neon Fieldwork"):   # problems in their songs (#152, as L33)
            state_dot(p, x + card - 13, yy + 13, ("warn", ""))
        text(p, x, yy + card + 8, album, 13.5, "text", 600, w=card)
        text(p, x, yy + card + 28, f"{artist} · {year}", 12, "muted", w=card)
        if i == 9:
            chip(p, x + 8, yy + 8, "New", "#ffffff", col("#000000", 0.55), 20, size=10.5)
    # a third row, partly hidden by the now-playing bar
    for c in range(cols):
        x = x0 + c * across
        a = ALBUMS[(c + 3) % len(ALBUMS)]
        yy = y + 2 * down
        if yy < H - BAR_H:
            p.save(); p.setClipRect(QRectF(SIDE_W, 0, W, H - BAR_H)); art(p, x, yy, card, a[4] + 200); p.restore()
    if select:   # the selection bar (#155 item 3): the count, Play, Add to playlist, ×; no tooltip shown
        selection_bar(p, SIDE_W + (W - SIDE_W) / 2, H - BAR_H - 58, "2 albums",
                      [("Play", "play"), ("Add to playlist", "playlist")])
    nowbar(p, playing=not missing)
    if select:
        pointer(p, *hover_at)


def l01_albums_select(p):
    l01_albums(p, select=True)


def x02_root_unavailable(p):
    l01_albums(p, missing=True)


def l18_first_scan(p):
    """A first scan under way (R2.3): the root's card says the files read of those to read, its
    dot turning and a thin bar filling under its line; under the pointer, its tooltip adds the
    rate and the time left. Albums fills as the scan goes, the albums read so far in their order."""
    window(p)
    sidebar(p, "Albums", scanning=(4800, 12000), fold=True)
    header(p, "Albums", "9 albums")
    window_buttons(p)
    x0, y0 = SIDE_W + 28, 76
    cx = x0
    for i, g in enumerate(("All", "Electronic", "Indie Rock", "Soul", "Jazz", "More…")):
        on = i == 0
        cx += chip(p, cx, y0, g, "text" if on else "muted", "accentSoft" if on else "surface", 28,
                   border=None if on else "border", size=12, weight=600 if on else 500) + 8
    cols, card, _h, across, down = grid(W - SIDE_W, "small")
    x0 += 4
    y = y0 + 60
    for i, (artist, album, year, genre, seed, n) in enumerate(ALBUMS[:9]):
        r, c = divmod(i, cols)
        x = x0 + c * across
        yy = y + r * down
        art(p, x, yy, card, seed)
        text(p, x, yy + card + 8, album, 13.5, "text", 600, w=card)
        text(p, x, yy + card + 28, f"{artist} · {year}", 12, "muted", w=card)
    # the card's tooltip, the pointer over the card
    y0 = H - BAR_H - 76
    tips = ("Scanning… 4,800 of 12,000", "120 songs a second · about 1 minute left")
    tw_ = max(tw(t, 12) for t in tips) + 24
    rect(p, 40, y0 - 58, tw_, 50, 8, "raised", "borderStrong")
    for i, t in enumerate(tips):
        text(p, 52, y0 - 54 + i * 20, t, 12, "text", h=22, w=tw_ - 20)
    nowbar(p, playing=False)


def x05_about(p):
    """About MusiKata (R6.6), from the ⋮ menu over Albums: the app's icon, name and version, what it
    is, its licence, the project's page as a link, the release key's fingerprint (once the key is
    made; no row before), Third-party notices (opened in the system's viewer) and Close."""
    l01_albums(p)
    rect(p, 0, 0, W, H, 0, col("scrim", 0.62))
    w, h = 560, 380
    x, y = (W - w) / 2, (H - h) / 2
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "surface", "borderStrong")
    icon(p, "close", x + w - 36, y + 38, 15, "muted")
    lx, ly = x + 28, y + 28
    rect(p, lx, ly, 64, 64, 18, grad(lx, ly, lx, ly + 64, [(0, "cyan"), (0.55, "accent"), (1, "pink")]))
    for i, hh in enumerate((13, 26, 37, 20, 30, 15)):
        rect(p, lx + 9 + i * 8, ly + 32 - hh / 2, 4, hh, 2, "#ffffff")
    text(p, lx + 82, ly + 4, "MusiKata", 24, "text", 700)
    text(p, lx + 82, ly + 38, "Version 0.1.0", 14, "muted")
    by = ly + 86
    text(p, lx, by, "Plays, tags and organizes your music. Free software: you may", 14, "text", w=w - 56)
    text(p, lx, by + 20, "share and change it under its license.", 14, "text", w=w - 56)
    # the fingerprint, on two lines where it doesn't fit on one
    rows = (("License", ["GNU General Public License, version 3 or later"], "text", False),
            ("Project", ["github.com/MojoKata/MusiKata"], "accentHi", False),
            ("Release key", ["ABCD 1234 ABCD 1234 ABCD", "1234 ABCD 1234 ABCD 1234"], "text", True))
    ry = by + 56
    for label, values, fg, mono in rows:
        text(p, lx, ry, label, 13, "muted", w=110)
        for n, value in enumerate(values):
            text(p, lx + 120, ry + n * 20, value, 13, fg, w=w - 176, mono=mono)
        ry += 30 + 20 * (len(values) - 1)
    fy = y + h - 74
    line(p, x, fy, x + w, fy, "border")
    cw = button(p, x + w - 28 - 110, fy + 17, "Close", "primary", w=110, h=40)
    nw = tw("Third-party notices", 13, 600) + 54
    button(p, x + w - 28 - cw - 12 - nw, fy + 17, "Third-party notices", "ghost", "file", w=nw, h=40)


MORE_MENU = (  # R6.6's order, with #143's names and keys; Keyboard shortcuts begins the items about MusiKata
    ("Rescan library", "F5"), ("Change history", None), ("Mini-player mode", "F6"),
    ("Equalizer…", None),
    ("Sleep timer", ">"), ("Settings…", "Ctrl+,"), ("Theme", ">"), ("Keyboard shortcuts", "F1"),
    ("Show app log", None), ("About MusiKata", None), ("Check for updates…", None), ("Quit MusiKata", "Ctrl+Q"),
)


def x07_more_menu(p):
    """The ⋮ menu open over Albums (R6.6), drawn as every ⋮ menu is (M02): Mini player is
    Mini-player mode with F6, full size's pin is in the title bar rather than here (#159), and
    Keyboard shortcuts (F1) is new, under the pointer (#143)."""
    l01_albums(p)
    mx0 = W - BUTTONS_W - 14   # the header's ⋮
    rect(p, mx0 - 16, 16, 32, 32, 8, "hover")
    icon(p, "more", mx0, 32, 18, "text")
    items = []
    for lab, key in MORE_MENU:
        items.append((lab, {"sub": True} if key == ">" else {"key": key} if key else {}))
    mw = 264
    menu(p, mx0 + 16 - mw, 54, mw, items, hover="Keyboard shortcuts")


KEYS = (  # docs/keyboard-shortcuts.md's "MusiKata's keys", with #143's; "~" marks a word between keys
    ("PLAYING", None, (
        ("Play or pause", ("Space",)),
        ("Next song / previous song", ("Ctrl+Right", "~/", "Ctrl+Left")),
        ("Seek 5 seconds forward / back", ("Right", "~/", "Left")),
        ("Play the selection", ("Enter",)),
    )),
    ("LIBRARY AND LISTS", None, (
        ("Search the library", ("/", "~or", "F3", "~or", "Ctrl+F")),
        ("Show the playing song in its list", ("Ctrl+L",)),
        ("Move in a list or grid", ("Arrow keys", "~,", "Home", "~,", "End")),
        ("Move a page up / down", ("Page Up", "~/", "Page Down")),
        ("Add to the selection as you move", ("Shift+arrow keys",)),
        ("Select every row", ("Ctrl+A",)),
        ("Clear the selection, or close what is open", ("Esc",)),
        ("Open the selected album, artist, genre or folder", ("Enter", "~or", "Space")),
        ("Open a row's menu", ("Menu key", "~or", "Shift+F10")),
        ("Back / forward", ("Alt+Left", "~/", "Alt+Right", "~or", "Back", "~/", "Forward")),
        ("Go up a folder (Folders)", ("Alt+Up", "~or", "Backspace")),
        ("Edit tags", ("F2", "~or", "Ctrl+E")),
        ("Problems of the song", ("Ctrl+I", "~or", "F4")),
        ("Rate the selection 1 to 5 stars", ("Ctrl+1", "~to", "Ctrl+5")),
        ("Clear the selection's rating", ("Ctrl+Backspace",)),
        ("New playlist", ("Ctrl+N",)),
        ("Move songs up / down in a playlist", ("Ctrl+Shift+Up", "~/", "Ctrl+Shift+Down")),
        ("Remove from a playlist, or move to the trash", ("Delete",)),
        ("Rescan library", ("F5",)),
        ("Undo", ("Ctrl+Z",)),
    )),
    ("THE WINDOW", None, (
        ("Settings", ("Ctrl+,",)),
        ("Keyboard shortcuts", ("F1",)),
        ("Quit MusiKata", ("Ctrl+Q",)),
        ("Close Now Playing", ("Esc",)),
        ("Mini-player mode or full size", ("F6", "~or", "Ctrl+Shift+M")),
        ("Step through full size and the twelve layouts", ("Ctrl+F6",)),
        ("Full screen", ("F11",)),
        ("Minimize", ("Ctrl+M",)),
        ("Larger / smaller text and interface", ("Ctrl++", "~/", "Ctrl+-")),
        ("Text size back to 100 %", ("Ctrl+0",)),
        ("Move between controls", ("Tab", "~/", "Shift+Tab")),
    )),
    ("IN THE MINI PLAYER", ("Space, Right / Left and Ctrl+Right / Ctrl+Left work as in the window,",
                            "and the scroll wheel over it changes the volume."), (
        ("Open its menu", ("Menu key", "~or", "Shift+F10")),
        ("Move or resize, from its menu", ("Arrow keys", "~or", "Shift+arrow keys")),
        ("End moving or resizing", ("Enter", "~or", "Esc")),
    )),
    ("IN THE EQUALIZER'S CURVE", "a band's handle focused", (
        ("Move between bands", ("Tab",)),
        ("Its frequency down / up, a twelfth of an octave", ("Left", "~/", "Right")),
        ("Its gain up / down, half a dB", ("Up", "~/", "Down")),
        ("Wider / narrower (its Q)", ("Page Down", "~/", "Page Up")),
        ("Its gain back to 0 dB", ("Home",)),
        ("Add a band in the widest gap", ("Insert",)),
        ("Remove the band", ("Delete", "~or", "Backspace")),
    )),
)


def keycap(p, x, y, k, h=18):
    """A key as the sheet shows it, in words (never the Mac's glyphs); returns its width."""
    w = tw(k, 11.5, 600) + 14
    rect(p, x, y, w, h, 5, "raised", "borderStrong")
    rect(p, x + 1, y + h - 2, w - 2, 1.5, 1, col("#000000", 0.35))
    text(p, x, y, k, 11.5, "text", 600, w=w, h=h - 1, align="center")
    return w


def keys_w(keys):
    return sum(tw(k[1:], 11.5) + 10 if k.startswith("~") else tw(k, 11.5, 600) + 14 for k in keys) + 4 * (len(keys) - 1)


def x08_keyboard_shortcuts(p):
    """The Keyboard shortcuts sheet (#143), from F1 and ⋮ › Keyboard shortcuts, over Albums: the keys
    of docs/keyboard-shortcuts.md grouped as it groups them, in words, as on Linux; × and Close,
    and Esc closes it. As ShortcutsSheet.qml lays it out: as tall as its rows need, up to the
    window's height less 32, its 60-high foot; where the rows need more, they scroll."""
    l01_albums(p)
    cols = (KEYS[:2], KEYS[2:])
    cw, rh = 452, 20

    def col_h(groups):
        n = 0
        for _head, note, rows in groups:
            n += 24 + (rh * len(note) if isinstance(note, tuple) else 0) + (rh + 1) * len(rows) + 12
        return n - 12

    need = max(col_h(g) for g in cols)
    w, h = 1000, min(H - 32, 84 + need + 16 + 60)
    x, y = dialog(p, w, h, "Keyboard shortcuts", "Every key MusiKata answers.")
    fy = y + h - 60
    body = (y + 84, fy - 8)
    p.save()
    p.setClipRect(QRectF(x, body[0], w, body[1] - body[0]), Qt.IntersectClip)
    for cx, groups in zip((x + 28, x + 520), cols):
        yy = body[0]
        for head, note, rows in groups:
            hx = cx + text(p, cx, yy, head, 10.5, "faint", 700, h=22)
            if isinstance(note, str):
                text(p, hx + 8, yy, note, 11.5, "faint", h=22)
            yy += 24
            if isinstance(note, tuple):
                for ln in note:
                    text(p, cx, yy, ln, 12.5, "#c9cdd8", w=cw, h=rh); yy += rh
            for action, keys in rows:
                kw = keys_w(keys)
                text(p, cx, yy, action, 12.5, "#c9cdd8", w=cw - kw - 16, h=rh)
                kx = cx + cw - kw
                for k in keys:
                    if k.startswith("~"):
                        kx += text(p, kx + 5, yy, k[1:], 11.5, "faint", h=rh) + 10 + 4
                    else:
                        kx += keycap(p, kx, yy + 1, k) + 4
                yy += rh + 1
            yy += 12
    p.restore()
    line(p, x + 504, body[0], x + 504, body[1], "border")
    if need > body[1] - body[0]:   # the rows scroll: the bar, at the top
        bh = body[1] - body[0]
        rect(p, x + w - 12, body[0], 4, bh, 2, "border")
        rect(p, x + w - 12, body[0], 4, bh * bh / need, 2, "borderStrong")
    line(p, x, fy, x + w, fy, "border")
    ex = x + 28 + keycap(p, x + 28, fy + 21, "Esc")
    text(p, ex + 8, fy + 10, "closes this sheet", 12, "faint", h=40)
    button(p, x + w - 28 - 110, fy + 10, "Close", "primary", w=110, h=40)

def l17_sidebar_icons(p):
    """The sidebar narrowed to its icons (R6.3), by its (<) or by itself in a narrow window: Albums
    with its grid in the room given back, Needs attention under the pointer naming itself."""
    window(p)
    header(p, "Albums", "128 albums", x0=ICONS_W)
    window_buttons(p)
    x0, y0 = ICONS_W + 28, 76
    cx = x0
    for i, g in enumerate(("All", "Electronic", "Indie Rock", "Jazz", "Soul", "Folk", "Ambient", "Synthwave",
                           "Post-Rock", "Classical", "More…")):
        on = i == 0
        cx += chip(p, cx, y0, g, "text" if on else "muted", "accentSoft" if on else "surface", 28,
                   border=None if on else "border", size=12, weight=600 if on else 500) + 8
    cols, card, _h, across, down = grid(W - ICONS_W, "small")  # a seventh column in the room the icons give back
    x0 += 4
    y = y0 + 60
    for i, (artist, album, year, genre, seed, n) in enumerate(ALBUMS[:14]):
        r, c = divmod(i, cols)
        x = x0 + c * across
        yy = y + r * down
        if album == "Kindling":
            no_art(p, x, yy, card)
        else:
            art(p, x, yy, card, seed)
        if i == 0:
            playing_cover(p, x, yy, card, 10)
            rect(p, x - 3, yy - 3, card + 6, card + 6, 12, None, "accent", 2)
        text(p, x, yy + card + 8, album, 13.5, "text", 600, w=card)
        text(p, x, yy + card + 28, f"{artist} · {year}" if year else artist, 12, "muted", w=card)
    for c in range(cols):
        x = x0 + c * across
        a = ALBUMS[(c + 5) % len(ALBUMS)]
        yy = y + 2 * down
        if yy < H - BAR_H:
            p.save(); p.setClipRect(QRectF(ICONS_W, 0, W, H - BAR_H)); art(p, x, yy, card, a[4] + 300); p.restore()
    sidebar_icons(p, "Albums", hovered="Needs attention")
    nowbar(p)


GLASS_PLAYS = [31, 44, 18, 52, 27, 15, 9, 22, 13, 11]


def l02_album(p):
    """An album's page with the header (R6.4) and a search typed into it (R2.7): rating:>=4 leaves
    the songs of four stars and up, 6 of 14, each with its own track number, under the heading of
    its disc, the album being on two (R2.6.3): four of the first disc's, then two of the second's."""
    window(p)
    sidebar(p, "Albums")
    x0 = SIDE_W + 28
    g = QLinearGradient(0, 0, 0, 346)
    g.setColorAt(0, col(art_colour(113), 0.5)); g.setColorAt(1, col("bg", 0.0))
    rect(p, SIDE_W, 0, W - SIDE_W, 346, 0, g)
    header(p, None, "6 of 14 songs", back="Albums", typed="rating:>=4", toggles=False, sort=None)
    window_buttons(p)
    shadow(p, x0, 72, 220, 220, 12, 22)
    art(p, x0, 72, 220, 113, 12)
    tx = x0 + 248
    text(p, tx, 86, "ALBUM · 2019 · CLASSICAL", 11, "#d9dde8", 700)
    text(p, tx, 108, "Hymns for Machines", 40, "text", 800)
    text(p, tx, 166, "Ironwood Choir", 17, "text", 600)
    text(p, tx, 194, "14 songs · 1 h 3 min · FLAC 16-bit/44.1 kHz", 12.5, "muted")
    bx = tx
    bx += button(p, bx, 236, "Play", "primary", "play", w=104) + 10
    bx += button(p, bx, 236, "Shuffle", "ghost", "shuffle") + 10
    bx += button(p, bx, 236, "Edit tags", "ghost", "genre") + 10
    bx += button(p, bx, 236, "Album art…", "ghost", "image") + 10
    rect(p, bx, 236, 34, 34, 9, "surface", "borderStrong")
    icon(p, "more", bx + 17, 253, 16, "muted")
    cx = tx
    cx += chip(p, cx, 284, "Art embedded in 14 of 14", "ok", "okSoft", ic="check") + 8
    chip(p, cx, 284, "Tags match path", "ok", "okSoft", ic="check")
    # the tracks the search leaves, each with its own number, under its disc's heading
    ty = 332
    tw_total = W - SIDE_W - 56
    cols = [("#", x0 + 4, 26, "right"), ("TITLE", x0 + 48, 380, "left"), ("RATING", x0 + 560, 90, "left"),
            ("PLAYS", x0 + 690, 60, "right"), ("TIME", x0 + tw_total - 70, 60, "right")]
    table_header(p, x0, ty, cols, tw_total)
    y, disc = ty + 34, 0
    for i, (d, track, title, rate, length) in enumerate(HYMNS):
        if rate < 4:
            continue
        if d != disc:   # the first of its disc listed: its heading over it
            disc = d
            y += disc_heading(p, x0 - 8, y, f"Disc {d} of 2")
        hover = i == 7
        if hover:
            rect(p, x0 - 8, y, tw_total + 16, 38, 8, "hover")
            icon(p, "play", x0 + 22, y + 19, 13, "text")
        else:
            text(p, x0 + 4, y, str(track), 13, "muted", w=26, h=38, align="right")
        text(p, x0 + 48, y, title, 13.5, "text", 400, h=38, w=380)
        stars(p, x0 + 560, y + 19, rate, r=5, gap=13)
        text(p, x0 + 690, y, str(HYMNS_PLAYS[i]), 12.5, "muted", w=60, h=38, align="right")
        if hover:
            icon(p, "more", x0 + tw_total - 92, y + 19, 15, "muted")
        text(p, x0 + tw_total - 70, y, length, 12.5, "muted", w=60, h=38, align="right", mono=True)
        y += 40
    nowbar(p)


# Lumen Drift's albums on their page, by year, as the demo library has them: title, year, seed (None: no art)
LUMEN_ALBUMS = [("Glass Harbor", 2019, 11), ("Glass Harbor Remixed", 2020, 301), ("Tide Tables", 2022, 131),
                ("Tide Tables Remixed", 2023, 311), ("Harbor Lights - Single", None, None)]


def l11_artist(p):
    """An artist's page (R2.6) with the header (R6.4) and a search typed into it (R2.7): "ebb"
    leaves the album with Ebb on it, 1 of 5, and their other song "ebb & flow", 1 of 1."""
    window(p)
    sidebar(p, "Artists")
    header(p, None, "1 of 5 albums · 1 of 1 other song", back="Artists", typed="ebb", toggles=False,
           sort=None)
    window_buttons(p)
    x0 = SIDE_W + 28
    mosaic(p, x0, 72, 160, [11, 131, 301, 311])
    tx = x0 + 188
    text(p, tx, 104, "ARTIST", 11, "muted", 700)
    text(p, tx, 124, "Lumen Drift", 36, "text", 800)
    text(p, tx, 176, "5 albums · 36 songs", 12.5, "muted")
    text(p, x0, 256, "Albums", 17, "text", 700)
    card, y = 150, 292
    for title, year, seed in [a for a in LUMEN_ALBUMS if a[0] == "Tide Tables"]:
        art(p, x0, y, card, seed)
        text(p, x0, y + card + 8, title, 13.5, "text", 600, w=card)
        text(p, x0, y + card + 28, f"Lumen Drift · {year}", 12, "muted", w=card)
    text(p, x0, 514, "Other songs", 17, "text", 700)
    cw = W - x0 - 28
    cols = [("#", x0 + 4, 26, "right"), ("TITLE", x0 + 48, 380, "left"), ("ALBUM", x0 + 470, 200, "left"),
            ("RATING", x0 + cw - 180, 90, "left"), ("TIME", x0 + cw - 70, 60, "right")]
    for label, cx, w, al in cols:
        text(p, cx, 546, label, 11, "faint", 700, w=w, h=24, align=al)
    y = 574
    text(p, x0 + 48, y, "ebb & flow", 13.5, "text", h=38, w=380)
    stars(p, x0 + cw - 180, y + 19, 0, r=5, gap=13)
    text(p, x0 + cw - 70, y, "3:41", 12.5, "muted", w=60, h=38, align="right", mono=True)
    nowbar(p)


SONGS = [
    # title, artist, album, genre, year, time, rating, track
    ("Tidewater", "Lumen Drift", "Glass Harbor", "Electronic", "2019", "4:02", 4, 1),
    ("Glass Harbor", "Lumen Drift", "Glass Harbor", "Electronic", "2019", "5:11", 5, 2),
    ("Small Hours", "Lumen Drift", "Glass Harbor", "Electronic", "2019", "3:47", 3, 3),
    ("Signal Fires", "Lumen Drift", "Glass Harbor", "Electronic", "2019", "4:18", 5, 4),
    ("Neap Tide", "Lumen Drift", "Tide Tables", "Electronica", "2022", "4:31", 4, 1),
    ("Spring Tide", "Lumen Drift", "Tide Tables", "electronic", "2022", "3:58", 3, 2),
    ("Slack Water", "Lumen Drift", "Tide Tables", "Electronic", "", "5:02", 0, 3),
    ("Moonpull", "lumen drift", "Tide Tables", "Electronic", "2022", "4:44", 4, 4),
    ("Fieldwork", "Static Bloom", "Neon Fieldwork", "Electronic", "2024", "3:36", 4, 1),
    ("Pale Neon", "Static Bloom", "Neon Fieldwork", "Electronic", "2024", "4:09", 3, 2),
    ("Wire Garden", "Static Bloom", "Neon Fieldwork", "Electronic", "2024", "5:20", 5, 3),
    ("Afterimage", "Static Bloom", "Neon Fieldwork", "Electronic", "2024", "3:15", 0, 4),
    ("Overpass", "Static Bloom", "Neon Fieldwork", "Electronic", "2024", "4:47", 4, 5),
    ("Low Orbit", "Kestrel Union", "Low Orbit", "Synthwave", "2022", "4:26", 5, 1),
]


def l03_songs_bulk(p):
    window(p)
    sidebar(p, "Songs")
    xr = W - PANEL_W
    header(p, "Songs", "1,412 songs", x1=xr, toggles=False, sort=None, search="electronic")
    x0 = SIDE_W + 20
    wt = xr - x0 - 16
    cols = [("", x0 + 6, 16, "left"), ("#", x0 + 28, 20, "right"), ("TITLE", x0 + 60, 140, "left"),
            ("ARTIST", x0 + 206, 110, "left"), ("ALBUM", x0 + 322, 120, "left"), ("GENRE", x0 + 448, 90, "left"),
            ("YEAR", x0 + 540, 40, "left"), ("RATING", x0 + 586, 74, "left")]
    ty = 70
    table_header(p, x0, ty, cols, wt)
    checkbox(p, x0 + 6, ty + 8, False, partial=True)
    sel = set(range(4, 8))
    for i, s in enumerate(SONGS):
        y = ty + 34 + i * 36
        if y > H - BAR_H - 34:
            break
        if i in sel:
            rect(p, x0, y + 1, wt, 34, 6, "sel")
        checkbox(p, x0 + 6, y + 10, i in sel)
        text(p, x0 + 28, y, str(s[7]), 12.5, "muted", w=20, h=36, align="right")
        text(p, x0 + 60, y, s[0], 13, "text", 500 if i in sel else 400, w=140, h=36)
        text(p, x0 + 206, y, s[1], 12.5, "err" if s[1].islower() else "#c9cdd8", w=110, h=36)
        text(p, x0 + 322, y, s[2], 12.5, "#c9cdd8", w=120, h=36)
        text(p, x0 + 448, y, s[3], 12.5, "warn" if s[3] != "Electronic" and i in sel else "#c9cdd8", w=90, h=36)
        text(p, x0 + 540, y, s[4] or "—", 12.5, "#c9cdd8" if s[4] else "faint", w=40, h=36)
        stars(p, x0 + 586, y + 18, s[6], r=4.4, gap=11.5)
    selection_bar(p, x0 + wt / 2, H - BAR_H - 58, "4 songs",
                  [("Play next", "playnext"), ("Add to playlist", "plus"), ("Infer…", "wand")])
    # the tag panel, editing 4 songs at once
    rect(p, xr, 0, PANEL_W, H - BAR_H, 0, "side")
    line(p, xr + 0.5, 0, xr + 0.5, H - BAR_H, "border")
    px = xr + 22
    pw = PANEL_W - 44
    text(p, px, 58, "EDIT TAGS · 4 SONGS", 11, "faint", 700)
    icon(p, "close", xr + PANEL_W - 28, 66, 14, "muted")
    art(p, px, 86, 76, 131, 8)
    text(p, px + 90, 90, "Tide Tables", 15, "text", 700, w=pw - 90)
    text(p, px + 90, 112, "Lumen Drift · 4 songs", 12, "muted", w=pw - 90)
    chip(p, px + 90, 138, "Same art on all 4", "ok", "okSoft", ic="check", size=10.5)
    y = 180
    field(p, px, y, pw, "Artist", "Lumen Drift", changed=True); y += 62
    field(p, px, y, pw, "Album", "Tide Tables"); y += 62
    field(p, px, y, pw * 0.62, "Genre", "Electronic", changed=True)
    field(p, px + pw * 0.66, y, pw * 0.34, "Year", "2022", changed=True); y += 62
    field(p, px, y, pw * 0.48, "Album artist", "Lumen Drift")
    field(p, px + pw * 0.52, y, pw * 0.48, "Disc", "1 / 1"); y += 62
    field(p, px, y, pw, "Title", None, mixed=True); y += 62
    text(p, px, y, "Rating", 11.5, "muted", 600)
    rect(p, px, y + 20, pw, 34, 8, "input", "border")
    text(p, px + 12, y + 20, "Mixed: keep each song's own", 13, "faint", h=34)
    y += 70   # More fields, closed (R4.2): composer, comment and the sort names (R2.13)
    icon(p, "chev_right", px + 6, y + 14, 13, "muted")
    tx = px + 20 + text(p, px + 20, y, "More fields", 12.5, "text", 600, h=28)
    text(p, tx + 10, y, "Composer, Comment, sort names", 11.5, "faint", h=28, w=pw - tx + px - 10)
    # changes summary and actions
    y = H - BAR_H - 92
    rect(p, px, y, pw, 30, 8, "accentSoft")
    text(p, px + 12, y, "3 fields will change on 4 songs", 12, "accentHi", 600, h=30, w=pw - 24)
    button(p, px, y + 42, "Revert", "ghost", "undo", w=pw * 0.42)
    button(p, px + pw * 0.46, y + 42, "Save 4 files", "primary", "check", w=pw * 0.54)
    window_buttons(p)   # above the panel
    nowbar(p, seed=131, title="Neap Tide", artist="Lumen Drift — Tide Tables", pos=0.62)


FOLDER_MODES = ("large", "small", "cards", "list")   # R2.9.4, in the header's order

FOLDERS = [
    # name, what's beneath it, the pictures for its cover (R5.8; seeds, [] = none), worst state (R2.9.5)
    ("Cedar & Vale", "1 folder · 13 songs", [53], None),
    ("Compilations", "4 folders · 52 songs", [401, 409, 419, 421], ("warn", "2 to fix")),
    ("Ghost Meridian", "1 folder · 6 songs", [127], None),
    ("Hollow Coast", "1 folder · 11 songs", [83], None),
    ("_Incoming", "2 folders · 23 songs", [], ("err", "No tags")),
    ("Ironwood Choir", "1 folder · 14 songs", [113], None),
    ("Juniper Sixes", "1 folder · 10 songs", [71], None),
    ("Kestrel Union", "1 folder · 9 songs", [41], None),
    ("Lumen Drift", "3 folders · 37 songs", [11, 301, 131], ("warn", "2 to fix")),
    ("Mara Okafor", "3 folders · 31 songs", [151, 37], ("warn", "10 to fix")),
    ("Nadia Reyes Trio", "1 folder · 7 songs", [97], None),
    ("Orbital Fern", "1 folder · 8 songs", [67], None),
    ("Saffron Avenue", "1 folder · 12 songs", [139], None),
    ("Soundtracks", "5 folders · 61 songs", [431, 433, 439, 443], None),
    ("Static Bloom", "1 folder · 12 songs", [101], None),
    ("The Paper Lanterns", "2 folders · 23 songs", [23, 461], None),
    ("Wildflower Radio", "1 folder · 9 songs", [471], None),
    ("Yellow Kites", "1 folder · 10 songs", [479], None),
]


def mosaic(p, x, y, sz, seeds, r=10, gap=2):
    """A folder's picture (R5.8): its own cover, a mosaic of up to four covers beneath it, or none."""
    if not seeds:
        rect(p, x, y, sz, sz, r, "raised", "borderStrong", 1.2, dash=[4, 3])
        icon(p, "folder", x + sz / 2, y + sz / 2 - (sz * 0.07 if sz >= 100 else 0), sz * 0.26, "faint", 1.4)
        if sz >= 100:
            text(p, x, y + sz / 2 + sz * 0.1, "No art", max(10, sz * 0.075), "faint", w=sz, align="center")
        return
    if len(seeds) == 1:
        art(p, x, y, sz, seeds[0], r)
        return
    h = (sz - gap) / 2
    boxes = {
        2: [(x, y, h, sz), (x + h + gap, y, h, sz)],
        3: [(x, y, h, sz), (x + h + gap, y, h, h), (x + h + gap, y + h + gap, h, h)],
    }.get(len(seeds), [(x, y, h, h), (x + h + gap, y, h, h), (x, y + h + gap, h, h), (x + h + gap, y + h + gap, h, h)])
    p.save()
    outer = QPainterPath()
    outer.addRoundedRect(QRectF(x, y, sz, sz), r, r)
    p.setClipPath(outer, Qt.IntersectClip if p.hasClipping() else Qt.ReplaceClip)
    for (bx, by, bw, bh), seed in zip(boxes, seeds[:4]):
        p.save()
        p.setClipRect(QRectF(bx, by, bw, bh), Qt.IntersectClip)
        side = max(bw, bh)   # a centre crop of the cover
        art(p, bx + (bw - side) / 2, by + (bh - side) / 2, side, seed, 0, border=False)
        p.restore()
    p.restore()
    rect(p, x, y, sz, sz, r, None, col("#ffffff", 0.06))


def state_dot(p, x, y, st):
    if st:
        rect(p, x - 7, y - 7, 14, 14, 7, "bg")
        rect(p, x - 5, y - 5, 10, 10, 5, st[0])


def round_check(p, x, y, on):
    if on:
        rect(p, x, y, 22, 22, 11, "accent")
        icon(p, "check", x + 11, y + 11, 14, "#ffffff", 2.2)
    else:
        rect(p, x, y, 22, 22, 11, col("#000000", 0.35), col("#ffffff", 0.85), 1.6)


def folder_grid(p, folders, x0, y0, hover=None, playing=None, big=False):
    """Folders' tiles in Large or Small images (R2.9.4), from (x0, y0): the mode's fixed size, as many
    to a row as fit, the room left at the row's end (#148)."""
    cols, card, _h, across, pitch = grid(W - SIDE_W, "large" if big else "small")
    p.save()
    p.setClipRect(QRectF(SIDE_W, 0, W - SIDE_W, H - BAR_H))
    for i, (name, sub, pics, st) in enumerate(folders):
        r_, c_ = divmod(i, cols)
        x, y = x0 + c_ * across, y0 + r_ * pitch
        if y > H - BAR_H:
            break
        mosaic(p, x, y, card, pics, 12 if big else 10)
        if name == playing:  # its cover as the mini player's, in place of the playing mark (#146)
            playing_cover(p, x, y, card, 12 if big else 10)
            rect(p, x - 3, y - 3, card + 6, card + 6, 14 if big else 12, None, "accent", 2)
        if name == hover:  # the pointer is on it: its checkbox and play button
            rect(p, x, y, card, card, 12 if big else 10, col("#000000", 0.30))
            round_check(p, x + 10, y + 10, False)
            rect(p, x + card - 52, y + card - 52, 42, 42, 21, "#ffffff")
            icon(p, "play", x + card - 30, y + card - 31, 18, "#111111")
        state_dot(p, x + card - 13, y + 13, st)
        text(p, x, y + card + 8, name, 15 if big else 13.5, "text", 600, w=card)
        text(p, x, y + card + (31 if big else 27), sub, 12.5 if big else 12, "muted", w=card)
    p.restore()


def selection_bar(p, cx, by, head, actions, hover=None):
    """The floating selection bar, compact (#152): what is selected ("2 songs", "2 folders · 66
    songs"), then each action an icon-only button (its name in its tooltip), then ×. `actions` are
    (name, icon); `hover`, the name of the one under the pointer. Returns each button's centre."""
    hw = tw(head, 13, 600)
    w = 18 + hw + 14 + 36 * len(actions) + 10 + 36 + 4
    x = cx - w / 2
    shadow(p, x, by, w, 44, 12, 14)
    rect(p, x, by, w, 44, 12, "raised", "borderStrong")
    text(p, x + 18, by, head, 13, "text", 600, h=44)
    bx = x + 18 + hw + 14
    at = {}
    for name, ic in actions:
        if name == hover:
            rect(p, bx + 2, by + 6, 32, 32, 16, "hover")
        icon(p, ic, bx + 18, by + 22, 16, "text" if name == hover else "accentHi")
        at[name] = (bx + 18, by + 22)
        bx += 36
    line(p, bx + 5, by + 12, bx + 5, by + 32, "borderStrong")
    icon(p, "close", bx + 10 + 18, by + 22, 13, "muted")
    return at


def l04_folders(p):
    window(p)
    sidebar(p, "Folders")
    header(p, "Your music folders", "42 folders · 1,412 songs", search="Search folders", search_w=170, modes=FOLDER_MODES,
           mode=1, sort="Name")
    window_buttons(p)
    folder_grid(p, FOLDERS, SIDE_W + 32, 80, hover="Mara Okafor", playing="Lumen Drift")
    nowbar(p)


LUMEN_FILES = [
    # file, title, album, rating, time, path-match state (R3.9)
    ("Lumen Drift - Harbor Lights.flac", "Harbor Lights", "Harbor Lights - Single", 4, "3:58", ("ok", "Match")),
    ("Lumen Drift - Lowlight (Radio Edit).mp3", "Lowlight (Radio Edit)", "Glass Harbor", 3, "3:21", ("ok", "Match")),
    ("Lumen Drift - Northern Line.flac", "Northern Line", "Northern Line - Single", 0, "4:40", ("warn", "Year missing")),
    ("lumen drift - ebb & flow.mp3", "ebb & flow", "", 0, "5:02", ("warn", "Title case differs")),
]


def folder_card(p, x, y, cw, ch, name, sub, pics, st, on=False, playing=False):
    """A folder in Cards (R2.9.4): a card tinted by its cover's colour, its cover, name, what's
    beneath it and its state chip; `on`, selected; `playing`, holding the song playing (#146)."""
    tint = art_colour(pics[0]) if pics else "#94a3b8"
    rect(p, x, y, cw, ch, 14, grad(x, y, x + cw, y + ch, [(0, col(tint, 0.26)), (1, col(tint, 0.05))]),
         "accent" if on else col(tint, 0.32), 1.8 if on else 1.0)
    mosaic(p, x + 12, y + 12, ch - 24, pics, 8)
    if playing:
        playing_cover(p, x + 12, y + 12, ch - 24, 8)
    tx = x + ch + 2
    text(p, tx, y + 14, name, 15, "text", 700, w=cw - (tx - x) - 40)
    text(p, tx, y + 38, sub, 12, "muted", w=cw - (tx - x) - 16)
    if st:
        chip(p, tx, y + 62, st[1], st[0], st[0] + "Soft", 20, ic="attention", size=10.5)
    if on:
        round_check(p, x + cw - 34, y + 12, True)


def l06_folders_cards(p):
    window(p)
    sidebar(p, "Folders")
    header(p, "Your music folders", "42 folders · 1,412 songs", search="Search folders", search_w=170, modes=FOLDER_MODES,
           mode=2, sort="Name")
    window_buttons(p)
    x0 = SIDE_W + 28
    wt = W - x0 - 28
    cols, cw, ch, across, down = grid(W - SIDE_W, "cards")   # the room left at the row's end (#148)
    sel = {"Lumen Drift", "Mara Okafor"}
    for i, (name, sub, pics, st) in enumerate(FOLDERS):
        r_, c_ = divmod(i, cols)
        x, y = x0 + c_ * across, 80 + r_ * down
        if y + ch > H - BAR_H - 60:
            break
        on = name in sel
        folder_card(p, x, y, cw, ch, name, sub, pics, st, on, playing=name == "Lumen Drift")
    selection_bar(p, x0 + wt / 2, H - BAR_H - 58, "2 folders · 66 songs",
                  [("Play", "play"), ("Add to playlist", "plus"), ("Edit tags", "genre"),
                   ("Infer…", "wand"), ("Organize…", "move")])
    nowbar(p)


TIDE = [
    # file, track and title, artist, genre, year, path-match state (R3.9)
    ("01 - Neap Tide.flac", "1 · Neap Tide", "Lumen Drift", "Electronic", "2022", ("ok", "Match")),
    ("02 - Spring Tide.flac", "2 · Spring Tide", "Lumen Drift", "electronic", "2022", ("ok", "Match")),
    ("03 - Slack Water.flac", "3 · Slack Water", "Lumen Drift", "Electronic", "", ("warn", "Year missing")),
    ("04 - Moonpull.flac", "4 · Moonpull", "lumen drift", "Electronic", "2022", ("warn", "Artist case differs")),
    ("05 - Ebb.flac", "5 · Ebb", "Lumen Drift", "Electronica", "2022", ("ok", "Match")),
    ("06 - Perigee.flac", "6 · Perigee", "Lumen Drift", "Electronic", "2022", ("ok", "Match")),
    ("07 - Bore.flac", "7 · Bore", "Lumen Drift", "Electronic", "2022", ("ok", "Match")),
    ("08 - Tidal Lock.flac", "8 · Tidal Lock", "Lumen Drift", "Electronic", "2022", ("ok", "Match")),
    ("09 - High Water Mark.flac", "9 · High Water Mark", "Lumen Drift", "Electronic", "2022", ("ok", "Match")),
]


TIDE_LIST = [  # rating and time of each, as List shows them (R2.9.4)
    (4, "4:12"), (5, "3:58"), (3, "5:20"), (0, "4:47"), (4, "2:51"), (3, "6:05"), (5, "3:33"), (4, "4:26"),
    (4, "7:10")]


def l19_folder_menus(p):
    """L08's strip, cut from the screen (#143): the play button's menu after a long press, the whole
    folder; then three songs selected, the play button's tooltip, and the ⋮ menu over their tiles."""
    rect(p, 0, 0, W, H, 0, "#0a0c10")

    def shot(fn):
        img = QImage(W * SCALE, H * SCALE, QImage.Format_RGB32)
        img.fill(QColor(C["bg"]))
        q = QPainter(img)
        q.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        q.scale(SCALE, SCALE)
        fn(q)
        q.end()
        return img

    def crop(img, sx, sy, sw, sh, dx, dy, label, more=False):
        lw = text(p, dx, dy - 26, label, 12.5, "muted", 600, h=20, w=sw)
        if more:   # the ⋮ drawn, the font having no glyph for it
            icon(p, "more", dx + lw + 9, dy - 16, 14, "muted")
            text(p, dx + lw + 18, dy - 26, "menu", 12.5, "muted", 600, h=20)
        p.save()
        clip_round(p, dx, dy, sw, sh, 10)
        p.drawImage(QRectF(dx, dy, sw, sh), img, QRectF(sx * SCALE, sy * SCALE, sw * SCALE, sh * SCALE))
        p.restore()
        rect(p, dx, dy, sw, sh, 10, None, "borderStrong")

    sel = (1, 2, 3)
    crop(shot(lambda q: l08_folder_songs(q, open_menu="play")), SIDE_W, 64, 660, 266, 40, 46,
         "No song selected: a long press on Play, the whole folder")
    crop(shot(lambda q: l08_folder_songs(q, sel, tip=True)), SIDE_W + 176, 166, 510, 82, 728, 46,
         "3 songs selected: the pointer on Play")
    crop(shot(lambda q: l08_folder_songs(q, sel, open_menu="more")), SIDE_W, 64, W - SIDE_W, 410,
         (W - (W - SIDE_W)) / 2, 370, "3 songs selected: the", more=True)


# ------------------------------------------------------------------ a folder that holds songs (R2.9.7, #148)
# The strip heads every folder with songs of its own, and the view mode governs its songs as it does its
# folders: in the image modes a song is a tile or card of a folder's size after the folders, told apart by
# its style; in List one table holds both, with FROM PATH (#148 item 6, option E).
VIEW = (SIDE_W, 0, W - SIDE_W, H - BAR_H)   # the view: the window but its sidebar and the bar under it
MODE_NAMES = ("Large images", "Small images", "Cards", "List")   # FOLDER_MODES's, in the header's order
MODE_GRIDS = ("large", "small", "cards")   # the image modes' GRIDS
SONGS_SUB = "#148 item 6, decided Dec 3: the view mode governs songs as it does folders (R2.9.4, R2.9.7)"


def para(p, x, y, w, s, size=12, color="muted", weight=400):
    """Text wrapped to the width `w` from (x, y); returns its height."""
    f = font(size, weight)
    p.setFont(f)
    p.setPen(col(color))
    box = QFontMetricsF(f).boundingRect(QRectF(x, y, w, 2000), Qt.TextWordWrap, s)
    p.drawText(QRectF(x, y, w, box.height() + 2), Qt.TextWordWrap, s)
    return box.height()


def option_sheet(p, title, sub, notes, nx, nw):
    """A sheet of the view in its four modes: its title and what it is at the top, and what to notice
    in a column of notes from (nx, 62), `nw` wide."""
    rect(p, 0, 0, W, H, 0, "#0a0c10")
    text(p, 24, 12, title, 18, "text", 700, h=26)
    text(p, 24, 38, sub, 12, "faint", h=18, w=W - 48)
    text(p, nx, 62, "TO NOTICE", 10.5, "faint", 700, h=20)
    y = 88
    for n in notes:
        rect(p, nx, y + 7, 4, 4, 2, "accent")
        y += para(p, nx + 12, y, nw - 12, n, 12, "#c9cdd8") + 10


def labelled(p, x, y, label, what=None, w=480):
    lw = text(p, x, y, label, 12.5, "text", 700, h=20, w=w)
    if what:
        text(p, x + lw + 8, y, what, 12, "muted", h=20, w=w - lw - 8)


E_FOLDERS = {
    # the strip's cover pictures, its overline, the art line and chips, and the line on how files differ;
    # the folders in it (name, what's beneath, pictures, state, artist, album, year, time) and its songs
    # (file, artist, album, genre, year, rating, time, embedded cover seed or None, path-match state)
    "tide": {
        "crumbs": ["Lumen Drift", "Tide Tables"], "sub": "9 songs", "pics": [131], "name": "Tide Tables",
        "over": "FOLDER · 9 SONGS · 312 MB · FLAC", "art": "Cover from folder.jpg, not embedded",
        "chips": [("Art in folder only", "muted", "raised", "image"),
                  ("Tags match path: 7 of 9", "warn", "warnSoft", "attention")],
        "line": "The path says the album is from 2022, but 1 file has no year and 1 spells the artist in lower case.",
        "folders": [],
        "songs": [(fn, artist, "Tide Tables", genre, year, rating, length, None, st)
                  for (fn, _t, artist, genre, year, st), (rating, length) in zip(TIDE, TIDE_LIST)],
        "tip": ("04 - Moonpull.flac", "Artist case differs: the path says Lumen Drift"),
        "common": "Electronic",
    },
    "mara": {
        "crumbs": ["Mara Okafor"], "sub": "3 folders · 31 songs", "pics": [151, 37], "name": "Mara Okafor",
        "over": "FOLDER · 3 FOLDERS · 31 SONGS · 3 HERE", "art": "A mosaic of the covers beneath it",
        "chips": [("Mosaic", "muted", "raised", "image"), ("Tags match path: 1 of 3", "warn", "warnSoft", "attention")],
        "line": "The tags differ from the path: 1 file has no album and 1 has no artist.",   # its own songs
        "folders": [("Kindling", "10 songs", [], ("warn", "10 to fix"), "Mara Okafor", "Kindling", "2015", "41:20"),
                    ("Live at the Lantern", "8 songs", [151], None, "Mara Okafor", "Live at the Lantern", "2016",
                     "52:08"),
                    ("Salt & Ember", "11 songs", [37], None, "Mara Okafor", "Salt & Ember", "2018", "46:33")],
        "songs": [("Ember (live take).mp3", "Mara Okafor", "", "Soul", "", 3, "4:51", None, ("warn", "Album missing")),
                  ("Kindling (acoustic).m4a", "Mara Okafor", "Kindling", "Soul", "2015", 4, "3:44", 157,
                   ("ok", "Match")),
                  ("untitled 03.mp3", "", "", "", "", 0, "2:57", None, ("warn", "Untagged"))],
        "tip": ("untitled 03.mp3", "Untagged: the path gives no artist, album or title"),
        "common": "Soul",
    },
    "lumen": {
        "crumbs": ["Lumen Drift"], "sub": "3 folders · 37 songs", "pics": [11, 301, 131], "name": "Lumen Drift",
        "over": "FOLDER · 3 FOLDERS · 37 SONGS · 4 HERE", "art": "A mosaic of the covers beneath it",
        "chips": [("Mosaic", "muted", "raised", "image"), ("Tags match path: 2 of 4", "warn", "warnSoft", "attention")],
        "line": "The tags differ from the path: 1 file has no year and 1 spells the title in lower case.",
        "folders": [("2019 - Glass Harbor", "10 songs", [11], None, "Lumen Drift", "Glass Harbor", "2019", "44:31"),
                    ("Remixes", "2 folders · 14 songs", [301, 311], None, "Lumen Drift", "", "", "1:02:16"),
                    ("Tide Tables", "9 songs", [131], ("warn", "2 to fix"), "Lumen Drift", "Tide Tables", "",
                     "42:22")],
        "songs": [(fn, "Lumen Drift", album, "Electronic", "" if st[0] != "ok" else "2021", rating, length, seed, st)
                  for (fn, _title, album, rating, length, st), seed in zip(LUMEN_FILES, (17, None, None, None))],
        "tip": None,
        "common": "Electronic",
    },
}


E_FOLDERS["hymns"] = {   # an album's folder of two discs, its files named 1-01 to 2-07 (R2.6.3)
    "crumbs": ["Ironwood Choir", "Hymns for Machines"], "sub": "14 songs", "pics": [113],
    "name": "Hymns for Machines", "over": "FOLDER · 14 SONGS · 418 MB · FLAC", "art": "Cover embedded in 14 of 14",
    "chips": [("Embedded", "ok", "okSoft", "image"), ("Match", "ok", "okSoft", "check")],
    "line": None,
    "folders": [],
    "songs": [(f"{d}-{t:02d} - {title}.flac", "Ironwood Choir", "Hymns for Machines", "Classical", "2019", rate,
               length, 113, ("ok", "Match")) for d, t, title, rate, length in HYMNS],
    "tip": None,
    "common": "Classical",
    "discs": 2,
}


def folder_strip(p, f, x0, cw):
    """The strip heading a folder that holds songs (R2.9.7), as L08 draws it; returns where its Play
    button is."""
    shadow(p, x0, 78, 140, 140, 12, 18)
    mosaic(p, x0, 78, 140, f["pics"], 12)
    tx = x0 + 164
    text(p, tx, 80, f["over"], 11, "muted", 700)
    text(p, tx, 98, f["name"], 30, "text", 800)
    text(p, tx, 142, f["art"], 12.5, "muted")
    button(p, tx, 174, "Play", "primary", "play", w=104)
    icon(p, "more", tx + 114 + 17, 191, 16, "muted")
    cx = tx + 114 + 34 + 16
    for label, fg, bg, ic in f["chips"]:
        cx += chip(p, cx, 180, label, fg, bg, ic=ic) + 8
    if f["line"]:   # how its files differ from their path; none when they all match
        rect(p, x0, 236, cw, 42, 10, "warnSoft")
        icon(p, "attention", x0 + 22, 257, 16, "warn")
        text(p, x0 + 40, 236, f["line"], 12.5, "warn", h=42, w=cw - 60)
    return tx, 174


def check_mark(p, cx, cy, tone="warn"):
    """A song's problem on its tile: the warning glyph on a dark disc, amber, or red for a file
    that couldn't be read (#152)."""
    rect(p, cx - 10, cy - 10, 20, 20, 10, "bg")
    icon(p, "attention", cx, cy, 13, tone, 1.8)


def note_badge(p, x, y, d=22):
    """A song's badge: a note on a small disc, its top left at (x, y)."""
    rect(p, x, y, d, d, d / 2, "raised", "borderStrong")
    icon(p, "song", x + d / 2, y + d / 2, d * 0.55, "muted", 1.6)


def song_tile(p, x, y, sz, fn, length, seed, st, big):
    """A song in Large or Small images: a folder's size, but a flat panel, untinted and not stacked,
    its embedded cover set in it (else a note), a note badge in its foot's left corner, its name in
    the regular weight and its time where a folder says how many songs; returns where its amber mark
    is, if it has one."""
    r = 12 if big else 10
    rect(p, x, y, sz, sz, r, "surface", "border")
    if seed:
        inset = sz * 0.62
        art(p, x + (sz - inset) / 2, y + (sz - inset) / 2, inset, seed, 6)
    else:
        icon(p, "song", x + sz / 2, y + sz / 2, sz * 0.3, "faint", 1.5)
    d = 24 if big else 20
    note_badge(p, x + 8, y + sz - 8 - d, d)
    text(p, x, y + sz + 8, fn, 15 if big else 13.5, "text", 400, w=sz)
    text(p, x, y + sz + (31 if big else 27), length, 12 if big else 11.5, "muted", w=sz, mono=True)
    if st[0] != "ok":
        check_mark(p, x + sz - 13, y + 13, "err" if st[0] == "err" else "warn")
        return x + sz - 13, y + 13


def song_card(p, x, y, cw, ch, fn, length, seed, st, on=False):
    """A song in Cards: a folder card's size, untinted, its picture with a note badge, its name in the
    regular weight and its time; returns where its amber mark is, if it has one."""
    rect(p, x, y, cw, ch, 14, "surface", "accent" if on else "border", 1.8 if on else 1.0)
    s_ = ch - 24
    if seed:
        art(p, x + 12, y + 12, s_, seed, 8)
    else:
        rect(p, x + 12, y + 12, s_, s_, 8, "raised", "border")
        icon(p, "song", x + 12 + s_ / 2, y + 12 + s_ / 2, s_ * 0.34, "faint", 1.5)
    note_badge(p, x + 12 + s_ - 14, y + 12 + s_ - 14, 20)
    tx = x + ch + 2
    text(p, tx, y + 14, fn, 15, "text", 400, w=cw - (tx - x) - 40)
    text(p, tx, y + 38, length, 12, "muted", w=cw - (tx - x) - 16, mono=True)
    if st[0] != "ok":
        check_mark(p, x + cw - 22, y + 22)
        return x + cw - 22, y + 22


def e_items(f, mode, x0, view_w):
    """The image modes: the folders, then the songs, in one grid, every item the mode's one size, as
    many to a row as fit the view and the room left at the row's end (#148); yields (kind, item, x, y,
    w, h)."""
    cols, w, h, across, down = grid(view_w, MODE_GRIDS[mode])
    if mode != 2:   # a tile: its picture's square, the inset the app draws it at
        h, x0 = w, x0 + 4
    items = [("folder", it) for it in f["folders"]] + [("song", it) for it in f["songs"]]
    for i, (kind, it) in enumerate(items):
        r_, c_ = divmod(i, cols)
        yield kind, it, x0 + c_ * across, 296 + r_ * down, w, h


def e_view(p, which, mode, tip=False, selected=(), hover=None, playing=None, x1=W, attention="23"):
    """A folder that holds songs (R2.9.7): the strip at its head in every mode, then every item in
    the mode's look: folders, then songs, as tiles or cards, or one table in List. `selected`, the
    items selected, by name; `hover`, the folder under the pointer; `playing`, the folder holding
    the song playing (#146); `x1`, where the view ends (a panel beside it). Returns where the strip's
    Play button is."""
    f = E_FOLDERS[which]
    window(p)
    sidebar(p, "Folders", attention=attention)
    g = QLinearGradient(0, 0, 0, 300)
    g.setColorAt(0, col(art_colour(f["pics"][0]), 0.30)); g.setColorAt(1, col("bg", 0.0))
    rect(p, SIDE_W, 0, x1 - SIDE_W, 300, 0, g)
    narrow = x1 < W
    header(p, None, f["sub"], x1=x1, crumbs=f["crumbs"], search="Search" if narrow else "Search folders",
           search_w=32 if narrow else 170, modes=FOLDER_MODES, mode=mode, sort="Name")
    if not narrow:
        window_buttons(p)
    x0 = SIDE_W + 28
    cw = x1 - x0 - 28
    at = folder_strip(p, f, x0, cw)
    if mode == 3:
        e_list(p, f, x0, cw, selected)
        return at
    p.save()
    p.setClipRect(QRectF(SIDE_W, 0, x1 - SIDE_W, H - BAR_H), Qt.IntersectClip)
    marks = {}
    for kind, it, x, y, w, h in e_items(f, mode, x0, x1 - SIDE_W):
        on = it[0] in selected
        big = mode == 0
        if kind == "folder" and mode == 2:
            folder_card(p, x, y, w, h, it[0], it[1], it[2], it[3], on, playing=it[0] == playing)
        elif kind == "folder":
            mosaic(p, x, y, w, it[2], 12 if big else 10)
            if it[0] == playing:   # its cover as the mini player's (#146)
                playing_cover(p, x, y, w, 12 if big else 10)
            if it[0] == hover:   # the pointer is on it: its checkbox and play button
                rect(p, x, y, w, w, 12 if big else 10, col("#000000", 0.30))
                round_check(p, x + 10, y + 10, False)
                rect(p, x + w - 52, y + w - 52, 42, 42, 21, "#ffffff")
                icon(p, "play", x + w - 30, y + w - 31, 18, "#111111")
            state_dot(p, x + w - 13, y + 13, it[3])
            text(p, x, y + w + 8, it[0], 15 if big else 13.5, "text", 600, w=w)
            text(p, x, y + w + (31 if big else 27), it[1], 12.5 if big else 12, "muted", w=w)
        else:
            fn, *_rest, length, seed, st = it
            m = (song_card(p, x, y, w, h, fn, length, seed, st, on) if mode == 2
                 else song_tile(p, x, y, w, fn, length, seed, st, big))
            if m:
                marks[fn] = m
        if mode != 2 and (on or it[0] == playing):   # outlined: selected, or holding the song playing
            rect(p, x - 3, y - 3, w + 6, w + 6, 14 if big else 12, None, "accent", 2)
        if mode != 2 and on:
            round_check(p, x + 10, y + 10, True)
        elif mode == 2 and on:
            round_check(p, x + w - 34, y + 12, True)
    p.restore()
    if tip and f["tip"] and f["tip"][0] in marks:   # the pointer on a mark: what the problem is
        mx, my = marks[f["tip"][0]]
        words = f["tip"][1]
        tooltip(p, min(mx - 20, W - 40 - tw(words, 12) - 24), my + 18, words)
        pointer(p, mx + 2, my + 2)
    return at


# the track numbers of the songs whose file names don't start with theirs (#165); one with none sorts last
E_TRACKS = {"Ember (live take).mp3": "1", "Kindling (acoustic).m4a": "11"}


def e_list(p, f, x0, cw, selected=()):
    """List: one table for the folders and songs, as L07's, with GENRE (a folder's "—": folders carry
    none) and the tag-checking column (FROM PATH), a folder's state chip in it, and the marks on
    values that differ from the rest of the folder; the line under the strip says how its own songs
    differ from their path. # is a song's track number (#165), its disc shown by the heading over each disc's
    songs when they are on more than one (R2.6.3, `discs`). Narrower than its columns, the table scrolls
    across, the checkbox, # and name pinned (R18.3): its columns are cut at the view's edge, the bar across at
    its foot."""
    has_folders = bool(f["folders"])
    cols = [("", x0 + 6, 16, "left"), ("#", x0 + 30, 22, "right"), ("NAME", x0 + 60, 170, "left"),
            ("ARTIST", x0 + 290, 110, "left"),
            ("ALBUM", x0 + 410, 120, "left"), ("GENRE", x0 + 540, 90, "left"), ("YEAR", x0 + 640, 40, "left"),
            ("RATING", x0 + 690, 70, "left"), ("TIME", x0 + 770, 40, "right"), ("FROM PATH", x0 + 830, 150, "left")]
    p.save()
    p.setClipRect(QRectF(x0 - 8, 0, cw + 16, H - BAR_H), Qt.IntersectClip)
    ty = 292 if f["line"] else 236
    table_header(p, x0, ty, cols, max(cw, 980))
    checkbox(p, x0 + 6, ty + 8, False, partial=bool(selected))
    y = ty + 34
    for name, sub, pics, st, artist, album, year, length in f["folders"]:
        if name in selected:
            rect(p, x0, y + 1, max(cw, 980), 62, 8, "sel")
        checkbox(p, x0 + 6, y + 24, name in selected)
        mosaic(p, x0 + 60, y + 4, 56, pics, 7)
        text(p, x0 + 126, y + 9, name, 13.5, "text", 600, w=156, h=24)
        text(p, x0 + 126, y + 33, sub, 12, "muted", h=22)
        for v, cx, w_ in ((artist, 290, 110), (album, 410, 120), ("", 540, 90), (year, 640, 40)):   # no genre
            text(p, x0 + cx, y, v or "—", 12.5, "#c9cdd8" if v else "faint", w=w_ - 4, h=64)
        text(p, x0 + 770, y, length, 12.5, "muted", w=40, h=64, align="right", mono=True)
        if st:
            chip(p, x0 + 830, y + 21, st[1], st[0], st[0] + "Soft", 22, ic="attention", size=11)
        y += 64
        line(p, x0, y - 0.5, x0 + max(cw, 980), y - 0.5, "border")
    disc = ""
    for fn, artist, album, genre, year, rating, length, seed, st in f["songs"]:
        if f.get("discs") and fn[0] != disc:   # a disc's first song: its heading over it (R2.6.3)
            disc = fn[0]
            y += disc_heading(p, x0, y, f"Disc {disc} of {f['discs']}")
        if y > H - BAR_H - 36:
            break
        on = fn in selected
        if on:
            rect(p, x0, y + 1, max(cw, 980), 34, 8, "sel")
        checkbox(p, x0 + 6, y + 10, on)
        number = E_TRACKS.get(fn, fn[:2].lstrip("0") if fn[:2].isdigit() else "")
        if f.get("discs"):   # 1-07: the track alone, its disc the heading's
            number = fn[2:4].lstrip("0")
        text(p, x0 + 30, y, number, 12.5, "muted", w=22, h=36, align="right", mono=True)
        nx = x0 + (126 if has_folders else 88)
        if seed:
            art(p, nx - 24, y + 8, 20, seed, 3, border=False)
        else:
            icon(p, "file", nx - 14, y + 18, 14, "muted")
        text(p, nx, y, fn, 13, "text", 500 if on else 400, w=x0 + 284 - nx, h=36)
        text(p, x0 + 290, y, artist or "—", 12.5, "err" if artist.islower() else "#c9cdd8" if artist else "faint",
             w=106, h=36)
        text(p, x0 + 410, y, album or "—", 12.5, "#c9cdd8" if album else "faint", w=116, h=36)
        text(p, x0 + 540, y, genre or "—", 12.5,
             "faint" if not genre else "#c9cdd8" if genre == f["common"] else "warn", w=86, h=36)
        text(p, x0 + 640, y, year or "—", 12.5, "#c9cdd8" if year else "faint", w=40, h=36)
        stars(p, x0 + 690, y + 18, rating, r=4.4, gap=11.5)
        text(p, x0 + 770, y, length, 12.5, "muted", w=40, h=36, align="right", mono=True)
        chip(p, x0 + 830, y + 7, st[1], st[0], st[0] + "Soft", h=22, ic="check" if st[0] == "ok" else "attention",
             size=11)
        y += 36
        line(p, x0, y - 0.5, x0 + max(cw, 980), y - 0.5, "border")
    p.restore()
    if cw < 980:   # the columns scroll across: the bar across at the table's foot (R18.3)
        bx = x0 + 230
        rect(p, bx, H - BAR_H - 12, x0 + cw - bx, 6, 3, "surface")
        rect(p, bx, H - BAR_H - 12, (x0 + cw - bx) * cw / 980, 6, 3, "borderStrong")


def l05_folders_large(p):
    """Inside Lumen Drift in Large images: the strip at its head, the folder holding songs of its own;
    then its folders and its songs in one grid of Large's tiles."""
    e_view(p, "lumen", 0, hover="Remixes", playing="2019 - Glass Harbor")
    nowbar(p)


def l38_folder_discs(p):
    """Inside Hymns for Machines in List: an album's folder on two discs, its songs under a heading
    for each disc (R2.6.3), "Disc 1 of 2" over the first disc's seven, "Disc 2 of 2" over the
    second's, # each song's track on its disc."""
    e_view(p, "hymns", 3)
    nowbar(p)


def l07_folders_list(p):
    """Inside Mara Okafor in List with the Edit tags panel open on a folder and a file: the strip at
    its head, then one table, scrolled across in the room the panel leaves."""
    xr = W - PANEL_W
    e_view(p, "mara", 3, selected={"Kindling", "Kindling (acoustic).m4a"}, x1=xr)
    x0 = SIDE_W + 28
    selection_bar(p, x0 + (xr - x0 - 28) / 2, H - BAR_H - 58, "1 folder, 1 file · 11 songs",
                  [("Play", "play"), ("Infer…", "wand")])
    # the Edit tags panel, on every song beneath the folder and the file
    rect(p, xr, 0, PANEL_W, H - BAR_H, 0, "side")
    line(p, xr + 0.5, 0, xr + 0.5, H - BAR_H, "border")
    px = xr + 22
    pw = PANEL_W - 44
    text(p, px, 58, "EDIT TAGS · 11 SONGS", 11, "faint", 700)
    icon(p, "close", xr + PANEL_W - 28, 66, 14, "muted")
    no_art(p, px, 86, 76, 8)
    text(p, px + 90, 90, "Kindling", 15, "text", 700, w=pw - 90)
    text(p, px + 90, 112, "Mara Okafor · 1 folder, 1 file", 12, "muted", w=pw - 90)
    chip(p, px + 90, 138, "No cover yet", "warn", "warnSoft", ic="image", size=10.5)
    y = 180
    field(p, px, y, pw, "Artist", "Mara Okafor"); y += 62
    field(p, px, y, pw, "Album", "Kindling", changed=True); y += 62
    field(p, px, y, pw * 0.62, "Genre", "Soul", changed=True)
    field(p, px + pw * 0.66, y, pw * 0.34, "Year", "2015"); y += 62
    field(p, px, y, pw * 0.48, "Album artist", "Mara Okafor")
    field(p, px + pw * 0.52, y, pw * 0.48, "Disc", "1 / 1"); y += 62
    field(p, px, y, pw, "Title", None, mixed=True); y += 62
    text(p, px, y, "Rating", 11.5, "muted", 600)
    rect(p, px, y + 20, pw, 34, 8, "input", "border")
    text(p, px + 12, y + 20, "Mixed: keep each song's own", 13, "faint", h=34)
    y = H - BAR_H - 92
    rect(p, px, y, pw, 30, 8, "accentSoft")
    text(p, px + 12, y, "2 fields will change on 11 songs", 12, "accentHi", 600, h=30, w=pw - 24)
    button(p, px, y + 42, "Revert", "ghost", "undo", w=pw * 0.42)
    button(p, px + pw * 0.46, y + 42, "Save 11 files", "primary", "check", w=pw * 0.54)
    window_buttons(p)   # above the panel
    nowbar(p, seed=37, title="Lanternlight", artist="Mara Okafor — Salt & Ember", pos=0.55)


def l08_folder_songs(p, selected=(), open_menu=None, tip=False, playing=True):
    """A folder of songs (R2.9.7) in Small images, the default: its strip, with the play button and a
    plain ⋮ (#143), then its songs as tiles (L26 draws the other modes). `selected`, the songs
    selected, by their place; `open_menu`, "play" (its long press) or "more" open; `tip`, the play
    button's tooltip under the pointer."""
    f = E_FOLDERS["tide"]
    names = {f["songs"][i][0] for i in selected}
    tx, py = e_view(p, "tide", 1, selected=names)
    nowbar(p, playing=playing, seed=131, title="Neap Tide", artist="Lumen Drift — Tide Tables",
           pos=0.21)
    mx = tx + 104 + 10
    if open_menu == "more":   # the plain ⋮, pressed: its box while the menu is open
        rect(p, mx, py, 34, 34, 9, "hover")
        icon(p, "more", mx + 17, py + 17, 16, "text")
    n = len(selected)
    note = {"note": f"({n} selected)"} if n else {}
    if open_menu == "play":   # a long press, a right-click or the Menu key
        menu(p, tx, py + 40, 200, [("Play now",), ("Play next",), ("Add to queue",)], hover="Play next")
        pointer(p, tx + 78, py + 24)
    if open_menu == "more":
        menu(p, mx, py + 40, 300, [("Infer…", note), ("Edit tags", note), ("Album art…", note), ("-",),
                                   ("Add to playlist", {**note, "sub": True}), ("Organize…", note),
                                   ("Show in folder", note)], hover="Edit tags")
    if tip:
        t = f"Play {n} selected" if n else "Play the folder"
        rect(p, tx + 30, py + 42, tw(t, 12) + 24, 30, 8, "raised", "borderStrong")
        text(p, tx + 42, py + 42, t, 12, "text", h=30)
        pointer(p, tx + 78, py + 24)


E_DIFFERENCE = ("A song's tile is a folder's size, told apart by its style alone: a flat panel, untinted, its "
                "embedded cover set in it (else a note), a note badge in its lower left corner, its name in "
                "the regular weight and its time where a folder says how many songs.")
E_FIXED = ("Each mode has one tile size (Large 220, Small 150, Cards 300 wide), as many to a row as fit the "
           "window; the room left over stays at the row's end.")


def l26_songs_folder_e_songs(p):
    option_sheet(p, "A folder of songs in each view mode", SONGS_SUB, [
        "The strip heads the folder in every mode: Play, its menu button, the art and path chips and the "
        "line on how files differ.",
        E_DIFFERENCE,
        E_FIXED,
        "Cards: a song's card is a folder card's size, three to a row here, untinted, a note badge on its "
        "picture.",
        "Under the strip, 4 songs are wholly in view in Large images, 6 in Small images (the next row but "
        "for its times) and 9 in Cards.",
        "A song whose tags differ from its path has the amber warning glyph; the pointer on it, the detail "
        "(Small images).",
        "List: the songs table with ALBUM, GENRE, RATING and TIME, FROM PATH and the values that differ "
        "marked.",
    ], 1032, 224)
    four_modes_e(p, "tide")


def l27_songs_folder_e_mixed(p):
    option_sheet(p, "A folder of folders and songs in each view mode", SONGS_SUB, [
        "The folder holds songs, so the strip heads it too; Play plays all 31 songs beneath it. Its line "
        "says how its own songs differ from their path; a folder's dot tells of those beneath it.",
        "The folders first, then the songs, in one grid, every tile the same size.",
        E_DIFFERENCE,
        E_FIXED,
        "Kindling (acoustic) has an embedded cover: set in its panel, where a folder's fills its tile.",
        "A folder's state stays the dot on its cover (R2.9.5); a song's is the amber glyph.",
        "List: L07's table with GENRE (a folder's \u2014: folders carry none) and FROM PATH, a folder's state "
        "chip in it.",
    ], 1032, 224)
    four_modes_e(p, "mara")


def four_modes_e(p, which):
    k = 0.46
    cw, ch = VIEW[2] * k, VIEW[3] * k
    for i in range(4):
        r_, c_ = divmod(i, 2)
        x, y = 24 + c_ * (cw + 20), 62 + r_ * (ch + 34)
        labelled(p, x, y, MODE_NAMES[i], ("a tooltip on a mark" if i == 1 else None), w=cw)
        zoomed(p, x, y + 22, VIEW, lambda q, i=i: e_view(q, which, i, tip=i == 1), k)


# ------------------------------------------------------------------ the problems panel (#152, a proposal)
# A rip of Tide Tables in _Incoming, its songs with their embedded cover: 04 - Signal Fires.mp3 is
# selected, an exact copy of the FLAC in Lumen Drift/Tide Tables, its tags differing from its path;
# 05 - Ebb.mp3's tags differ too, and 03 - Slack Water.mp3 couldn't be read
RIP_SONGS = [
    # file, path-match state (R3.9), or "err" for a file that couldn't be read
    ("01 - Neap Tide.mp3", ("ok", "Match")), ("02 - Spring Tide.mp3", ("ok", "Match")),
    ("03 - Slack Water.mp3", ("err", "Couldn't be read")), ("04 - Signal Fires.mp3", ("warn", "2 problems")),
    ("05 - Ebb.mp3", ("warn", "Year differs")), ("06 - Perigee.mp3", ("ok", "Match")),
    ("07 - Bore.mp3", ("ok", "Match")), ("08 - Tidal Lock.mp3", ("ok", "Match")),
    ("09 - High Water Mark.mp3", ("ok", "Match")),
]
E_FOLDERS["rip"] = {
    "crumbs": ["_Incoming", "Tide Tables (2019 rip)"], "sub": None, "pics": [131], "name": "Tide Tables (2019 rip)",
    "over": "FOLDER · 9 SONGS · 86 MB · MP3", "art": "Cover embedded in each file, 300 × 300",
    "chips": [("Embedded", "muted", "raised", "image"), ("Tags match path: 7 of 9", "warn", "warnSoft", "attention")],
    "line": "The tags differ from the path: 2 files have another year. 1 file couldn't be read.",
    "folders": [],
    "songs": [(fn, "Lumen Drift", "Tide Tables", "Electronic", "2012", 3, "—" if st[0] == "err" else length,
               None if st[0] == "err" else 131, st)   # nothing read from a file that couldn't be read
              for (fn, st), (_r, length) in zip(RIP_SONGS, TIDE_LIST)],
    "tip": None,
    "common": "Electronic",
}
# the group of copies (R2.12): the folder each is in, its file, how it stands in the group (the copy
# kept, an exact or a likely copy), and whether it is the song selected
COPIES = [   # the selected song's own row first (#152)
    ("_Incoming/Tide Tables (2019 rip)", "04 - Signal Fires.mp3", "Exact", True),
    ("Lumen Drift/Tide Tables", "04 - Signal Fires.flac", "Keep", False),
    ("Old rips/Lumen Drift", "Signal Fires.mp3", "Likely", False),
]
COPY_TAGS = {"Keep": ("accentHi", "accentSoft"), "Exact": ("ok", "okSoft"), "Likely": ("warn", "warnSoft")}


PREVIEW_ROW, PREVIEW_PLAYING = 1, 0.35  # T01's row previewed (R7.11), and how far through it is


def preview_button(p, cx, cy, progress=None, r=12):
    """A preview player (R7.11) centred at (cx, cy): ▶ at rest; ⏸ while it plays, a 2 px arc in the
    accent round its circle from the top clockwise, `progress` of the way round (none at 0)."""
    if progress is None:
        icon(p, "play", cx, cy, 13, "accent")
        return
    rect(p, cx - r, cy - r, 2 * r, 2 * r, r, "hover")
    icon(p, "pause", cx, cy, 13, "accentHi")
    if progress > 0:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col("accentHi"), 2, Qt.SolidLine, Qt.FlatCap))
        p.drawArc(QRectF(cx - r + 1, cy - r + 1, 2 * r - 2, 2 * r - 2), 90 * 16, int(-progress * 360 * 16))


def icon_button(p, x, y, ic, h=30, hover=False, color="accentHi"):
    """An icon-only button, a ghost button's frame round its icon (#152); its name is its tooltip.
    Returns its width."""
    w = h + 4
    rect(p, x, y, w, h, 9, "hover" if hover else "surface", "borderStrong")
    icon(p, ic, x + w / 2, y + h / 2, 15 if h <= 30 else 17, "text" if hover else color, 1.7)
    return w


def pill(p, x, y, label, h=20, w=None):
    """A copy's tag (#152): a word in its colour on a soft fill; returns its width."""
    fg, bg = COPY_TAGS[label]
    w = w or tw(label, 11, 600) + 16
    rect(p, x, y, w, h, h / 2, bg)
    text(p, x, y, label, 11, fg, 600, w=w, h=h, align="center")
    return w


def round_icon(p, cx, cy, ic, d=26, hover=False, color="muted"):
    """An icon-only button: its round fill under the pointer only."""
    if hover:
        rect(p, cx - d / 2, cy - d / 2, d, d, d / 2, "hover")
    icon(p, ic, cx, cy, 13 if ic == "play" else 14, "text" if hover else color, 1.8)


def problem_head(p, x, y, w, title, sub, quiet=False, tone="warn"):
    """A problem's heading, its warning glyph in amber (red for a file that couldn't be read); a
    suggestion's muted, with no glyph of warning. Returns the height used."""
    icon(p, "image" if quiet else "attention", x + 9, y + 11, 15, "faint" if quiet else tone, 1.8)
    text(p, x + 26, y, title, 13.5, "muted" if quiet else "text", 600 if quiet else 700, w=w - 26, h=22)
    if sub:
        text(p, x + 26, y + 22, sub, 12, "faint" if quiet else "muted", w=w - 26, h=18)
        return 44
    return 26


def problems_frame(p, song, sub, seed=131):
    """The problems panel's frame, Edit tags' (L03): docked at the right, its header the song's
    name and ×; returns the left and width of what goes in it."""
    xr = W - PANEL_W
    rect(p, xr, 0, PANEL_W, H - BAR_H, 0, "side")
    line(p, xr + 0.5, 0, xr + 0.5, H - BAR_H, "border")
    px, pw = xr + 22, PANEL_W - 44
    text(p, px, 58, "PROBLEMS", 11, "faint", 700)
    icon(p, "close", xr + PANEL_W - 28, 66, 14, "muted")
    art(p, px, 86, 56, seed, 7)
    text(p, px + 70, 88, song, 15, "text", 700, w=pw - 70)
    text(p, px + 70, 110, sub, 12, "muted", w=pw - 70)
    return px, pw


# each fix's icon-only button (#152): its icon, and its tooltip in the Problems panel, on one song: what
# it does, without the button's name (#155 item 5; a screen reader still hears the name)
FIXES = {
    "wrench": "Choose which of the 3 copies to keep",
    "wand": "Choose the tags to take from the file's path",
    "merge": "Choose the spelling you want for all 415 songs",
    "genre": "Edit the song's tags",
    "globe": "Choose the album's tags from those found online",
    "hammer": "Choose the encoding of the tag's text",
    "fingerprint": "Choose the tags found by the file's sound",
    "image": "Choose the album's cover",
    "find_covers": "Choose the album's cover from those found online",
    "refresh": "Read the file again",
    "rename": "Rename to Signal Fires.m4a",
    "folder": "Show in folder",
    "trash": "Move to trash",
    "ear_off": "Ignore this problem until the file changes",
    "sync": "Choose the year every computer keeps",   # Settle… (R2.8.1, R20.23)
}


def icon_row(p, x, y, icons, hover=None):
    """A card's buttons, icon-only, Ignore last (rightmost); returns each one's centre."""
    at = {}
    for ic in icons:
        w = icon_button(p, x, y, ic, hover=ic == hover)
        at[ic] = (x + w / 2, y + 15)
        x += w + 8
    return at


def problem_card(p, x, y, w, head, sub=None, tone="warn", quiet=False, body=None, content=None, content_h=0,
                 icons=(), hover=None, border="border"):
    """A card of the Problems panel (#152): its heading (a suggestion's muted, with no amber), a line
    of words, what it lists (`content(p, x, y, w)`, `content_h` tall), and its fixes' icon-only
    buttons, Ignore last. Returns its height and each button's centre."""
    cx, cw = x + 12, w - 24
    bh = QFontMetricsF(font(12.5)).boundingRect(QRectF(0, 0, cw - 26, 400), Qt.TextWordWrap, body).height() \
        if body else 0
    h = 12 + (44 if sub else 26) + 4 + (bh + 10 if body else 0) + (content_h + 10 if content else 0) \
        + (30 + 14 if icons else 4)
    rect(p, x, y, w, h, 12, None if quiet else "surface", border)
    yy = y + 12 + problem_head(p, cx, y + 12, cw, head, sub, quiet=quiet, tone=tone) + 4
    if body:
        para(p, cx + 26, yy, cw - 26, body, 12.5, "muted" if quiet else "#c9cdd8")
        yy += bh + 10
    if content:
        content(p, cx, yy, cw)
        yy += content_h + 10
    rw = 34 * len(icons) + 8 * (len(icons) - 1)   # the row at the card's right edge, as a dialog's buttons
    return h, (icon_row(p, cx + cw - rw, yy, icons, hover) if icons else {})


def copies_card(p, x, y, w, tip=False):
    """Same song more than once: a row per copy, the selected song's first and only highlighted
    (no link), then a pill, the folder a link to the file, and Play; Review… and Ignore. `tip`, the
    pointer on the likely copy's folder. Returns its height and where the pointer is, if it is."""
    tip_at = []

    def rows(p, cx, yy, cw):
        rh = 34
        for i, (folder, fn, tag, this) in enumerate(COPIES):
            if this:
                rect(p, cx - 6, yy, cw + 12, rh, 8, "sel")
            pill(p, cx, yy + 7, tag, w=54)
            bx = cx + cw - 13
            round_icon(p, bx, yy + 17, "play", color="accentHi")
            hov = tip and i == len(COPIES) - 1
            fw = text(p, cx + 62, yy, folder, 12.5, "#c9cdd8" if this else "accentHi", 500 if this else 400,
                      w=bx - 16 - cx - 62, h=rh, middle=True)
            if hov:
                line(p, cx + 62, yy + 26, cx + 62 + fw, yy + 26, "accentHi", 1.2)
                tip_at.append((cx + 62 + fw * 0.6, yy + 20, f"Go to this file · {folder}/{fn}"))
            yy += rh

    h, _ = problem_card(p, x, y, w, "Same song more than once", "3 files · 1 exact, 1 likely", content=rows,
                        content_h=34 * len(COPIES), icons=("wrench", "ear_off"))
    return h, (tip_at[0] if tip_at else None)


def group_card(p, x, y, w, head, values, icons, hover=None):
    """A problem many songs share: each value with its songs, the selected song's first and only
    highlighted, each other a link to its songs in Songs; its fixes, Ignore last."""
    def rows(p, cx, yy, cw):
        for value, n, this in values:
            rect(p, cx - 6, yy, cw + 12, 34, 8, "sel" if this else "raised")
            text(p, cx + 4, yy, value, 13, "text", 500 if this else 400, w=cw - 150, h=34)
            if not this:   # a link: its songs in Songs
                icon(p, "chev_right", cx + cw - 6, yy + 17, 12, "faint")
            text(p, cx + cw - 104, yy, f"{n} songs", 12, "muted", w=86, h=34, align="right")
            yy += 36

    return problem_card(p, x, y, w, head, content=rows, content_h=36 * len(values) - 2, icons=icons, hover=hover)


def unreadable_card(p, x, y, w, hover=None):
    """Couldn't be read, in red: the short sentence, the exact error with Copy in its box's upper
    right corner, kept clear of the text; Retry, Show in folder, Move to trash and Ignore."""
    def error(p, cx, yy, cw):
        rect(p, cx, yy, cw, 52, 8, "input", "border")
        text(p, cx + 10, yy + 6, "[Errno 13] Permission denied:", 11.5, "#c9cdd8", w=cw - 48, h=20, mono=True)
        text(p, cx + 10, yy + 26, "'…/03 - Slack Water.mp3'", 11.5, "#c9cdd8", w=cw - 48, h=20, mono=True)
        icon(p, "copy", cx + cw - 16, yy + 16, 14, "muted", 1.6)   # "Copy"

    return problem_card(p, x, y, w, "Couldn't be read", tone="err", body="File cannot be read. Check its permissions.",
                        content=error, content_h=52, icons=("refresh", "folder", "trash", "ear_off"), hover=hover,
                        border=col("err", 0.45))


def problems_panel(p, tip=False):
    """The problems panel (#152) docked at the right where Edit tags opens, on the song selected:
    each problem a card with its fixes as icon-only buttons, Ignore last, then a suggestion,
    quieter. `tip`, the pointer on the likely copy's folder, its full path in the tooltip."""
    px, pw = problems_frame(p, "Signal Fires", "Lumen Drift · 04 - Signal Fires.mp3")
    y = 160
    h, tip_at = copies_card(p, px, y, pw, tip)
    y += h + 12
    h, _ = problem_card(p, px, y, pw, "Tags differ from the path", body="The path says the year is 2021; the tag says 2012.",
                        icons=("wand", "ear_off"))
    y += h + 12
    problem_card(p, px, y, pw, "Cover under 500 × 500", "300 × 300 embedded", quiet=True, icons=("image", "find_covers"))
    window_buttons(p)   # above the panel
    if tip_at:   # the pointer on a folder: where its link goes
        bx, by, words = tip_at
        tooltip(p, min(bx - 30, W - 12 - tw(words, 12) - 24), by + 22, words)
        pointer(p, bx, by)


def problems_scene(p, tip=False):
    """Folders inside _Incoming › Tide Tables (2019 rip) in Small images, Signal Fires selected and
    the problems panel docked beside the view."""
    e_view(p, "rip", 1, selected={"04 - Signal Fires.mp3"}, x1=W - PANEL_W, attention="14")
    problems_panel(p, tip)
    nowbar(p, seed=131, title="Neap Tide", artist="Lumen Drift — Tide Tables", pos=0.21)


E_FOLDERS["tide_years"] = {**E_FOLDERS["tide"], "line": "The tags differ from the path: 1 file has no year "
                           "and 1 spells the artist in lower case."}
GROUP_PROBLEMS = [
    # a problem many songs share (#152): its heading, its values (each with its songs, and whether it
    # is the selected song's, which comes first), its fixes, and Ignore's tooltip
    ("Artist spelled 2 ways", [("Lumen drift", 3, True), ("Lumen Drift", 412, False)], ("merge", "ear_off"),
     "Ignore for all 415 songs with these spellings"),
    ("Album's songs differ in year", [("2021", 2, True), ("2012", 7, False)], ("genre", "globe", "ear_off"),
     "Ignore this problem until the album's files change"),
]


def l31_problems_group(p):
    """Folders inside Lumen Drift › Tide Tables in Small images, Moonpull selected, and the problems
    panel on its two group problems: each value a row a click on which lists its songs in Songs, the
    selected song's only highlighted, not a link; Ignore's tooltip under the pointer on the first."""
    e_view(p, "tide_years", 1, selected={"04 - Moonpull.flac"}, x1=W - PANEL_W, attention="14")
    px, pw = problems_frame(p, "Moonpull", "Lumen drift · 04 - Moonpull.flac")
    y = 160
    tip_at = None
    for k, (head, values, icons, ignore_tip) in enumerate(GROUP_PROBLEMS):
        h, at = group_card(p, px, y, pw, head, values, icons, hover="ear_off" if k == 0 else None)
        if k == 0:   # the pointer on Ignore: what it covers
            tip_at = (*at["ear_off"], ignore_tip)
        y += h + 12
    window_buttons(p)   # above the panel
    nowbar(p, seed=131, title="Neap Tide", artist="Lumen Drift — Tide Tables", pos=0.21)
    if tip_at:
        bx, by, words = tip_at
        tooltip(p, min(bx - 20, W - 12 - tw(words, 12) - 24), by + 22, words)
        pointer(p, bx + 2, by + 3)


def l35_cards(p):
    """L35's cards in their three columns; returns where the lowest ends and the hammer's centre."""
    xs = (24, 340, 656)
    w = 300
    hover_at = None
    # column 1
    y = 78
    h, _ = copies_card(p, xs[0], y, w); y += h + 12
    h, _ = problem_card(p, xs[0], y, w, "Tags differ from the path", body="The path says the year is 2021; the tag "
                        "says 2012.", icons=("wand", "ear_off")); y += h + 12
    h, _ = group_card(p, xs[0], y, w, *GROUP_PROBLEMS[0][:3]); y += h + 12
    h, _ = problem_card(p, xs[0], y, w, "Year changed on two computers", icons=("sync",))   # a sync problem
    bottom = y + h
    # column 2
    y = 78
    h, _ = group_card(p, xs[1], y, w, *GROUP_PROBLEMS[1][:3]); y += h + 12
    h, at = problem_card(p, xs[1], y, w, "Wrong encoding", body="The tags read \"Ñåâåðíûé Âåòåð\"; as Cyrillic, "
                         "\"Северный Ветер\".", icons=("hammer", "ear_off"), hover="hammer")
    hover_at = at["hammer"]; y += h + 12
    h, _ = problem_card(p, xs[1], y, w, "Tags and path say nothing", body="No artist, album or title in the tags, and "
                        "the path gives none.", icons=("fingerprint", "ear_off")); y += h + 12
    h, _ = problem_card(p, xs[1], y, w, "Wrong extension", body="An M4A file named .mp3",
                        icons=("rename", "ear_off"))
    bottom = max(bottom, y + h)
    # column 3
    y = 78
    h, _ = unreadable_card(p, xs[2], y, w); y += h + 18
    text(p, xs[2], y, "SUGGESTIONS", 10.5, "faint", 700, h=20); y += 26
    h, _ = problem_card(p, xs[2], y, w, "Cover under 500 × 500", "300 × 300 embedded", quiet=True,
                        icons=("image", "find_covers")); y += h + 12
    h, _ = problem_card(p, xs[2], y, w, "No cover", "None embedded or in the folder", quiet=True,
                        icons=("image", "find_covers")); y += h + 12
    h, _ = problem_card(p, xs[2], y, w, "Album in one file", quiet=True, body="Live at the Lantern.flac and its .cue "
                        "play as one song.")
    return max(bottom, y + h), hover_at


def l35_problems_cards(p):
    """The Problems panel's cards, one of each kind, side by side on the panel's colour; the
    pointer on Fix encoding…'s hammer, its tooltip."""
    option_sheet(p, "The Problems panel's cards", "#152, decided Dec 4, and #155: each problem a card, its fixes "
                 "icon-only buttons whose tooltips say what they do, Ignore last; suggestions quieter, with no Ignore",
                 [], W, 0)
    scratch = QImage(W, H, QImage.Format_RGB32)   # a dry run, for the height of the panel's colour behind them
    q = QPainter(scratch)
    bottom, _ = l35_cards(q)
    q.end()
    rect(p, 12, 62, 960, bottom + 16 - 62, 14, "side", "border")
    bottom, hover_at = l35_cards(p)
    # what to notice
    nx, nw = 996, W - 996 - 24
    ny = 70
    text(p, nx, ny, "TO NOTICE", 10.5, "faint", 700, h=20)
    ny += 26
    for n in ("Every fix is an icon-only button; its tooltip says what it does, then its key, without the "
              "button's name (#155 item 5). A screen reader still hears the name.",
              "A card's buttons sit at its right edge, as a dialog's do, Ignore (the ear with a slash) rightmost; "
              "suggestions have no Ignore.",
              "Review… a wrench · Infer… the wand · Merge… git's merge wishbone · Edit tags the tag · Look up… the "
              "globe · Fix encoding… a hammer · Identify… a fingerprint · Album art… a picture · Find covers… a "
              "picture with a magnifier · Rename the wand too, no \"…\" (#156); their tooltips tell the two apart.",
              "Wrong extension (#155 item 6): Rename's tooltip names the new file, \"Rename to Signal Fires.m4a\"; "
              "where that name is taken the card says so (\"Signal Fires.m4a already exists\") and the file is "
              "left alone.",
              "Retry, Show in folder, Move to trash and Copy as on L34; Copy sits inside the error box, clear of the "
              "text.",
              "Suggestions are quieter: a muted heading, no amber and no card fill.",
              "A sync problem (R20.23) is a card of one line, the problem in words, with Settle… (the sync "
              "glyph), which opens its sync panel in this panel's place; no Ignore, as Sync's rows have none."):
        rect(p, nx, ny + 7, 4, 4, 2, "accent")
        ny += para(p, nx + 12, ny, nw - 12, n, 12, "#c9cdd8") + 10
    bx, by = hover_at   # the pointer on the hammer
    words = FIXES["hammer"]
    tooltip(p, bx - 20, by + 22, words)
    pointer(p, bx + 2, by + 3)


def l29_problems_copies_b(p):
    problems_scene(p, tip=True)


REVIEW_ROWS = [
    # folder, file, tag, format, under it, plays, rating, why, trash on, delete on
    ("Lumen Drift/Tide Tables", "04 - Signal Fires.flac", "Keep", "FLAC · 1,411 kbps", "44.1 kHz · 4:18", 12, 4,
     "Lossless", False, False),
    ("_Incoming/Tide Tables (2019 rip)", "04 - Signal Fires.mp3", "Exact", "MP3 · 320 kbps", "44.1 kHz · 4:18", 3, 3,
     "Lossy", True, False),
    ("Old rips/Lumen Drift", "Signal Fires.mp3", "Likely", "MP3 · 128 kbps", "44.1 kHz · 4:19", 0, 0,
     "Lower bit rate", False, True),
]


def toggle_icon(p, cx, cy, ic, on, tone):
    """An icon toggle button, 32 round: its border alone when off; on, filled in its tone."""
    if on:
        rect(p, cx - 16, cy - 16, 32, 32, 16, tone + "Soft", tone, 1.4)
    else:
        rect(p, cx - 16, cy - 16, 32, 32, 16, None, "borderStrong")
    icon(p, ic, cx, cy, 15, tone if on else "muted", 1.7)


def review_dialog(p, tip=True):
    """Review… as #152 redraws it, opened from the panel on this group: per copy Play, its folder a
    link with the file under it, Keep or Exact or Likely, format and bit rate, plays and rating,
    why, and two toggles, Trash and Delete (at most one on; neither keeps the copy); Ignore,
    Cancel and Clean up. `tip`, Delete's tooltip under the pointer on the likely copy's row.
    Returns the dialog's box."""
    problems_scene(p)
    rect(p, 0, 0, W, H, 0, col("#000000", 0.55))
    pad, w = 32, 1180
    rh = 60
    h = 26 + 30 + 6 + 21 + 20 + 44 + 1 + rh * len(REVIEW_ROWS) + 4 + 20 + 84
    x, y = (W - w) / 2, (H - h) / 2
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "side", "borderStrong")
    text(p, x + pad, y + 26, "Copies of Signal Fires", 22, "text", 700, h=30)
    icon(p, "close", x + w - 40, y + 38, 16, "muted")
    ay = y + 26 + 30 + 6
    text(p, x + pad, ay, "Lumen Drift · 4:18 and 4:19", 14, "muted", w=w - 2 * pad, h=21)
    fx, fy, fw = x + pad, ay + 21 + 20, w - 2 * pad
    fh = 44 + 1 + rh * len(REVIEW_ROWS) + 4
    rect(p, fx, fy, fw, fh, 12, "surface", "border")
    hx, hw = fx + 14, fw - 28
    # the columns: play, file, its tag, format, plays, rating, why, and the two toggles at the end
    cols = {"file": 44, "tag": 400, "format": 480, "plays": 660, "rating": 748, "why": 840, "trash": hw - 62,
            "delete": hw - 22}
    for label, cx_, cw_, al in (("FILE", cols["file"], 300, "left"), ("FORMAT", cols["format"], 160, "left"),
                                ("PLAYS", cols["plays"], 70, "right"), ("RATING", cols["rating"], 72, "left"),
                                ("WHY", cols["why"], 140, "left"), ("TRASH · DELETE", hw - 140, 140, "right")):
        text(p, hx + cx_, fy, label, 12, "muted", 700, w=cw_, h=44, align=al)
    line(p, fx + 1, fy + 44.5, fx + fw - 1, fy + 44.5, "border")
    ry = fy + 45
    tip_at = None
    for i, (folder, fn, tag, fmt, under, plays, rating, why, trash, delete) in enumerate(REVIEW_ROWS):
        if i:
            line(p, hx, ry + 0.5, hx + hw, ry + 0.5, "border")
        mid = ry + rh / 2
        round_icon(p, hx + 20, mid, "play", color="accentHi")
        text(p, hx + cols["file"], ry + 10, folder, 14, "accentHi", w=330, h=20)
        text(p, hx + cols["file"], ry + 33, fn, 12, "muted", w=330, h=18)
        pill(p, hx + cols["tag"], mid - 10, tag, w=60)
        text(p, hx + cols["format"], ry + 10, fmt, 14, "text", 600, w=170, h=20)
        text(p, hx + cols["format"], ry + 33, under, 12, "muted", w=170, h=18)
        text(p, hx + cols["plays"], ry, f"{plays} plays", 13, "muted", w=70, h=rh, align="right")
        stars(p, hx + cols["rating"], mid, rating, r=5, gap=13)
        text(p, hx + cols["why"], ry, why, 13, "ok" if tag == "Keep" else "muted", 600 if tag == "Keep" else 400,
             w=150, h=rh)
        toggle_icon(p, hx + cols["trash"], mid, "trash", trash, "warn")
        toggle_icon(p, hx + cols["delete"], mid, "fire", delete, "err")
        if delete:
            tip_at = (hx + cols["delete"], mid)
        ry += rh
    foot_y = y + h - 84
    line(p, x, foot_y - 0.5, x + w, foot_y - 0.5, "border")
    bx = x + w - pad
    bx -= button(p, bx - 150, foot_y + 22, "Clean up", "destructive", h=40, w=150) + 12
    bx -= button(p, bx - 110, foot_y + 22, "Cancel", "ghost", h=40, w=110) + 12
    bx -= icon_button(p, bx - 44, foot_y + 22, "ear_off", h=40) + 16   # "These aren't copies: ignore them until a file changes"
    words = ("1 to the trash · 1 deleted · the kept copy will have 15 plays and 4 stars · Undo puts back plays and "
             "ratings; deleted files can't come back")
    th = QFontMetricsF(font(13.5)).boundingRect(QRectF(0, 0, bx - x - pad, 400), Qt.TextWordWrap, words).height()
    para(p, x + pad, foot_y + 42 - th / 2, bx - x - pad, words, 13.5, "muted")
    if tip and tip_at:   # the pointer on Delete, its tooltip under it
        tx_, ty_ = tip_at
        words = "Permanently delete the file. This action is not undoable"
        tooltip(p, min(tx_ - 30, W - 12 - tw(words, 12) - 24), ty_ + 24, words)
        pointer(p, tx_ + 2, ty_ + 3)
    return x, y, w, h


def l30_review_copies(p):
    review_dialog(p)


def l32_review_confirm(p):
    """L30 after Clean up: the question over the dialog, as the app's other trash questions are
    drawn (CopiesQuestion.qml): the title, what goes where, Cancel and a red Delete."""
    review_dialog(p, tip=False)
    rect(p, 0, 0, W, H, 0, col("#000000", 0.55))
    w = 560
    detail = ("Old rips/Lumen Drift/Signal Fires.mp3 is permanently deleted. The other copy, _Incoming/Tide Tables "
              "(2019 rip)/04 - Signal Fires.mp3, goes to the system's trash, and the kept copy will have 15 plays and "
              "4 stars.")
    dh = QFontMetricsF(font(14)).boundingRect(QRectF(0, 0, w - 56, 400), Qt.TextWordWrap, detail).height()
    h = 26 + 30 + 10 + dh + 96
    x, y = (W - w) / 2, (H - h) / 2
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "side", "borderStrong")
    text(p, x + 28, y + 26, "Permanently delete 1 file?", 20, "text", 700, h=30)
    para(p, x + 28, y + 26 + 30 + 10, w - 56, detail, 14, "muted")
    button(p, x + w - 28 - 150, y + h - 24 - 40, "Delete", "destructive", h=40, w=150)
    button(p, x + w - 28 - 150 - 12 - 110, y + h - 24 - 40, "Cancel", "ghost", h=40, w=110)


def t01_infer(p):
    l08_folder_songs(p, playing=False)  # the queue's song paused while a row is previewed (R7.11)
    w, h = 1040, 640
    x, y = dialog(p, w, h, "Infer tags from path",
                  "Read each file's path under ~/Music, and fill or correct its tags from it. Nothing is written until you save.")
    ix = x + 28
    iw = w - 56
    text(p, ix, y + 86, "Pattern", 11.5, "muted", 600)
    rect(p, ix, y + 106, iw - 190, 40, 9, "input", "accent", 1.3)
    tx = ix + 12
    for part in ("{artist}", "/", "{album}", "/", "{track}", " - ", "{title}"):
        if part.startswith("{"):
            ww = tw(part, 12.5, 600, mono=True) + 14
            rect(p, tx, y + 114, ww, 24, 6, "accentSoft")
            text(p, tx + 7, y + 114, part, 12.5, "accentHi", 600, h=24, mono=True)
            tx += ww + 3
        else:
            tx += text(p, tx, y + 114, part, 13, "muted", h=24, mono=True) + 3
    rect(p, ix + iw - 180, y + 106, 180, 40, 9, "surface", "border")
    text(p, ix + iw - 168, y + 106, "Detected · 9 of 9 fit", 12.5, "ok", 600, h=40)
    icon(p, "chev_down", ix + iw - 18, y + 126, 13, "muted")
    tx = ix
    text(p, tx, y + 152, "Tokens:", 11.5, "faint", h=22)
    tx += 56
    for tok in ("{artist}", "{albumartist}", "{album}", "{year}", "{disc}", "{track}", "{title}", "{genre}", "{*}"):
        tx += chip(p, tx, y + 152, tok, "muted", "raised", 22, size=11, weight=500) + 6
    # options
    oy = y + 190
    radio(p, ix, oy + 2, False); text(p, ix + 24, oy, "Only fill empty tags", 12.5, "#c9cdd8", h=20)
    radio(p, ix + 190, oy + 2, True); text(p, ix + 214, oy, "Correct tags that differ", 12.5, "text", 600, h=20)
    checkbox(p, ix + 420, oy + 2, True); text(p, ix + 444, oy, "Tidy case (lumen drift → Lumen Drift)", 12.5, "#c9cdd8", h=20)
    checkbox(p, ix + 720, oy + 2, True); text(p, ix + 744, oy, "Year from folder (2022)", 12.5, "#c9cdd8", h=20)
    # preview
    py = oy + 36
    cols = [("", ix + 8, 16, "left"), ("FILE", ix + 62, 182, "left"), ("ARTIST", ix + 254, 180, "left"),
            ("ALBUM", ix + 444, 130, "left"), ("#", ix + 584, 30, "left"), ("TITLE", ix + 624, 150, "left"),
            ("YEAR", ix + 784, 70, "left"), ("GENRE", ix + 862, 120, "left")]
    rect(p, ix, py, iw, 316, 10, "bg", "border")
    table_header(p, ix + 1, py + 1, cols, iw - 2)
    rows = [
        ("01 - Neap Tide.flac", ("Lumen Drift",), ("Tide Tables",), "1", ("Neap Tide",), ("2022",), ("Electronic",)),
        ("02 - Spring Tide.flac", ("Lumen Drift",), ("Tide Tables",), "2", ("Spring Tide",), ("2022",), ("electronic", "Electronic")),
        ("03 - Slack Water.flac", ("Lumen Drift",), ("Tide Tables",), "3", ("Slack Water",), ("", "2022"), ("Electronic",)),
        ("04 - Moonpull.flac", ("lumen drift", "Lumen Drift"), ("Tide Tables",), "4", ("Moonpull",), ("2022",), ("Electronic",)),
        ("05 - Ebb.flac", ("Lumen Drift",), ("Tide Tables",), "5", ("Ebb",), ("2022",), ("Electronica", "Electronic")),
        ("06 - Perigee.flac", ("Lumen Drift",), ("Tide Tables",), "6", ("Perigee",), ("2022",), ("Electronic",)),
    ]
    for i, r in enumerate(rows):
        yy = py + 36 + i * 37
        changed = any(len(v) == 2 for v in r[1:] if isinstance(v, tuple))
        checkbox(p, ix + 8, yy + 10, changed)
        preview_button(p, ix + 44, yy + 18, PREVIEW_PLAYING if i == PREVIEW_ROW else None)  # R7.11
        text(p, ix + 62, yy, r[0], 12, "muted" if not changed else "text", h=36, w=182, mono=False)
        for (cx, cw), v in zip(((ix + 254, 180), (ix + 444, 130), (ix + 584, 30), (ix + 624, 150), (ix + 784, 70),
                                 (ix + 862, 120)), r[1:]):
            if isinstance(v, str):
                text(p, cx, yy, v, 12.5, "#c9cdd8", h=36, w=cw)
            elif len(v) == 1:
                text(p, cx, yy, v[0], 12.5, "#c9cdd8" if changed else "muted", h=36, w=cw)
            else:
                old, new = v
                if old:
                    ow = text(p, cx, yy + 1, old, 11, "err", h=16, w=cw)
                    line(p, cx, yy + 9.5, cx + ow, yy + 9.5, "err", 1)
                else:
                    text(p, cx, yy + 1, "(empty)", 11, "faint", h=16, w=cw)
                text(p, cx, yy + 17, new, 12.5, "ok", 600, h=18, w=cw)
        if i < len(rows) - 1:
            line(p, ix + 8, yy + 36.5, ix + iw - 8, yy + 36.5, "border")
    text(p, ix + 62, py + 316 - 34, "+ 3 more files, unchanged", 11.5, "faint", h=20)
    # footer
    fy = y + h - 62
    line(p, x, fy - 12, x + w, fy - 12, "border")
    text(p, ix, fy, "4 files · 4 changes · the old tags are kept, and Undo puts them back", 12.5, "muted", h=36)
    button(p, x + w - 28 - 170, fy, "Save 4 files", "primary", "check", w=170)
    button(p, x + w - 28 - 170 - 110, fy, "Cancel", "ghost", w=100)


def t02_album_art(p):
    l02_album(p)
    w, h = 900, 590
    x, y = dialog(p, w, h, "Album art · Glass Harbor",
                  "Choose one cover for the album. It is embedded in every song and saved beside them as cover.jpg.")
    ix = x + 28
    # current
    art(p, ix, y + 92, 250, 11, 12)
    text(p, ix, y + 352, "Current · 1200 × 1200 JPEG · 318 KB", 12, "muted", w=250)
    chip(p, ix, y + 378, "Embedded in 10 of 10", "ok", "okSoft", ic="check")
    # candidates
    cx = ix + 280
    text(p, cx, y + 92, "FOUND", 11, "faint", 700)
    cands = [(11, "cover.jpg in the folder", "1200 × 1200 · same as embedded", True),
             (211, "Embedded in 2 songs", "500 × 500 · lower resolution", False),
             (311, "back.png in the folder", "1400 × 1400 · named as a back cover", False)]
    for i, (seed, a, b, on) in enumerate(cands):
        yy = y + 116 + i * 78
        rect(p, cx, yy, w - 28 - (cx - x), 68, 10, "accentSoft" if on else "raised", "accent" if on else "border",
             1.4 if on else 1)
        art(p, cx + 10, yy + 9, 50, seed, 6)
        text(p, cx + 74, yy + 12, a, 13, "text", 600, w=360)
        text(p, cx + 74, yy + 34, b, 11.5, "muted", w=360)
        radio(p, x + w - 56, yy + 26, on)
    # drop zone
    dy = y + 116 + 3 * 78 + 6
    dw = w - 28 - (cx - x)
    rect(p, cx, dy, dw, 64, 10, col("accent", 0.05), "borderStrong", 1.2, dash=[5, 4])
    icon(p, "image", cx + 28, dy + 32, 20, "muted")
    text(p, cx + 48, dy + 12, "Drop an image here, paste it, or", 12.5, "#c9cdd8", h=20)
    fx = cx + 48 + text(p, cx + 48, dy + 32, "Choose file…", 12.5, "accentHi", 600, h=20)
    fx += text(p, fx, dy + 32, "  or  ", 12.5, "#c9cdd8", h=20)
    icon(p, "globe", fx + 8, dy + 42, 13, "accentHi")
    text(p, fx + 20, dy + 32, "Find online…", 12.5, "accentHi", 600, h=20)
    # options
    oy = y + h - 132
    checkbox(p, ix, oy + 2, True); text(p, ix + 24, oy, "Embed in every song of the album", 12.5, "text", h=20)
    checkbox(p, ix + 300, oy + 2, True); text(p, ix + 324, oy, "Save as cover.jpg in the folder", 12.5, "text", h=20)
    checkbox(p, ix, oy + 30, True); text(p, ix + 24, oy + 28, "Shrink to 1200 × 1200 before embedding", 12.5, "text", h=20)
    checkbox(p, ix + 300, oy + 30, False); text(p, ix + 324, oy + 28, "Remove other embedded images", 12.5, "#c9cdd8", h=20)
    fy = y + h - 62
    line(p, x, fy - 12, x + w, fy - 12, "border")
    text(p, ix, fy, "No change: the chosen cover is already on every song.", 12.5, "muted", h=36)
    button(p, x + w - 28 - 120, fy, "Done", "primary", w=120)


def p01_playlist_drag(p):
    window(p)
    sidebar(p, "", active_pl="Road Trip", drop_on="Evening Focus")
    window_buttons(p)
    x0 = SIDE_W + 28
    # mosaic of four covers
    for i, sd in enumerate((23, 83, 41, 127)):
        art(p, x0 + (i % 2) * 70, 24 + (i // 2) * 70, 70, sd, 0)
    rect(p, x0, 24, 140, 140, 12, None, col("#ffffff", 0.08))
    tx = x0 + 164
    text(p, tx, 34, "PLAYLIST · M3U8", 11, "muted", 700)
    text(p, tx, 54, "Road Trip", 34, "text", 800)
    text(p, tx, 104, "42 songs · 2 h 51 min · Playlists/Road Trip.m3u8 · relative paths", 12.5, "muted")
    bx = tx
    bx += button(p, bx, 130, "Play", "primary", "play", w=100) + 10
    bx += button(p, bx, 130, "Shuffle", "ghost", "shuffle") + 10
    bx += button(p, bx, 130, "Export…", "ghost", "file") + 10
    wt = W - x0 - 28
    ty = 186
    cols = [("", x0, 20, "left"), ("#", x0 + 22, 20, "right"), ("TITLE", x0 + 56, 260, "left"),
            ("ALBUM", x0 + 350, 200, "left"), ("GENRE", x0 + 570, 110, "left"), ("RATING", x0 + 700, 80, "left"),
            ("TIME", x0 + wt - 60, 50, "right")]
    table_header(p, x0, ty, cols, wt)
    rows = [("Northbound", "The Paper Lanterns", "Northbound Static", "Indie Rock", 4, "3:41", 23),
            ("Breakwater", "Hollow Coast", "Breakwater", "Alternative", 5, "4:12", 83),
            ("Low Orbit", "Kestrel Union", "Low Orbit", "Synthwave", 5, "4:26", 41),
            ("Afterlight", "Ghost Meridian", "Afterlight", "Post-Rock", 4, "7:58", 127),
            ("Signal Fires", "Lumen Drift", "Glass Harbor", "Electronic", 5, "4:18", 11),
            ("Paper Moons", "Saffron Avenue", "Paper Moons", "Pop", 3, "3:22", 139),
            ("Velvet Hours", "Juniper Sixes", "Velvet Hours", "Jazz", 4, "5:05", 71),
            ("Mile Markers", "The Paper Lanterns", "Northbound Static", "Indie Rock", 4, "3:58", 23)]
    sel = {1, 2, 3}
    for i, r in enumerate(rows):
        y = ty + 34 + i * 44
        if y > H - BAR_H - 40:
            break
        if i in sel:
            rect(p, x0 - 6, y + 1, wt + 12, 42, 7, col("sel", 0.55))
        if i == 5:  # the insertion line, where the drag would land in this list
            rect(p, x0 - 6, y - 1.5, wt + 12, 3, 1.5, "accent")
            rect(p, x0 - 10, y - 5, 10, 10, 5, "accent")
        icon(p, "drag", x0 + 8, y + 22, 13, "faint")
        text(p, x0 + 22, y, str(i + 1), 12.5, "muted", w=20, h=44, align="right")
        art(p, x0 + 56, y + 7, 30, r[6], 5)
        text(p, x0 + 96, y + 4, r[0], 13, "text", 500, w=230, h=20)
        text(p, x0 + 96, y + 22, r[1], 11.5, "muted", w=230, h=18)
        text(p, x0 + 350, y, r[2], 12.5, "#c9cdd8", w=200, h=44)
        text(p, x0 + 570, y, r[3], 12.5, "#c9cdd8", w=110, h=44)
        stars(p, x0 + 700, y + 22, r[4], r=4.6, gap=12)
        text(p, x0 + wt - 60, y, r[5], 12.5, "muted", w=50, h=44, align="right", mono=True)
    # the drag ghost: three songs on their way to Evening Focus in the sidebar
    gx, gy = 14, 404
    shadow(p, gx, gy, 220, 54, 12, 16)
    rect(p, gx + 8, gy + 8, 220, 54, 12, "raised", "borderStrong")
    rect(p, gx + 4, gy + 4, 220, 54, 12, "raised", "borderStrong")
    rect(p, gx, gy, 220, 54, 12, "hover", "accent", 1.3)
    art(p, gx + 9, gy + 9, 36, 83, 6)
    text(p, gx + 54, gy + 8, "3 songs", 13, "text", 600, h=20)
    text(p, gx + 54, gy + 27, "Breakwater, Low Orbit, …", 11.5, "muted", h=18, w=150)
    rect(p, gx + 196, gy - 9, 24, 20, 10, "accent")
    icon(p, "plus", gx + 208, gy + 1, 12, "#ffffff", 2.2)
    rect(p, gx + 24, gy + 66, 170, 26, 6, col("#000000", 0.8))
    text(p, gx + 24, gy + 66, "Add to Evening Focus", 11.5, "text", 600, w=170, h=26, align="center")
    nowbar(p, seed=23, title="Northbound", artist="The Paper Lanterns — Northbound Static", pos=0.81)


GENRES = [("Electronic", 214, 18), ("Indie Rock", 187, 15), ("Jazz", 142, 13),
          ("Alternative", 133, 11), ("Folk", 96, 9), ("Soul", 88, 8),
          ("Ambient", 76, 7), ("Synthwave", 64, 6), ("Post-Rock", 51, 5),
          ("Classical", 47, 4), ("Pop", 39, 4)]


def g01_genres(p):
    """Genres (R9.1): its tiles in the palette's eight colours (R6.2.3), Ember's, one a genre."""
    from musikata import palettes
    tones = palettes.of("ember")["dark"]["tiles"]
    window(p)
    sidebar(p, "Genres")
    header(p, "Genres", "24 genres", sort="Songs")
    window_buttons(p)
    x0 = SIDE_W + 28
    wt = W - x0 - 28
    # suggestion banner
    rect(p, x0, 74, wt, 64, 12, "accentSoft", col("accent", 0.4))
    icon(p, "merge", x0 + 26, 106, 20, "accentHi")
    text(p, x0 + 48, 82, "These look like one genre: Electronic (214), Electronica (17), electronic (6)", 13.5,
         "text", 600, w=wt - 280)
    text(p, x0 + 48, 104, "Merging rewrites the genre tag in 23 files. Undo puts them back.", 12, "muted", w=wt - 280)
    button(p, x0 + wt - 118, 89, "Review…", "primary", "merge", w=104)
    button(p, x0 + wt - 230, 89, "Not now", "quiet", w=100)
    # genre tiles
    cols, gw, gh, across, down = grid(W - SIDE_W, "genres")   # the room left at the row's end (#148)
    for i, (g, n, a) in enumerate(GENRES):
        c = tones[i % len(tones)]
        r, k = divmod(i, cols)
        x = x0 + k * across
        y = 158 + r * down
        if y + gh > H - BAR_H - 4:
            break
        rect(p, x, y, gw, gh, 14, grad(x, y, x + gw, y + gh, [(0, col(c, 0.30)), (1, col(c, 0.06))]),
             col(c, 0.35) if i != 0 else "accent", 1.0 if i else 1.6)
        text(p, x + 18, y + 16, g, 17, "text", 700, w=gw - 80)
        text(p, x + 18, y + 44, f"{n} songs · {a} albums", 12, "#c9cdd8", w=gw - 36)
        # three overlapping covers
        for j in range(3):
            art(p, x + 18 + j * 22, y + gh - 38, 26, (i * 7 + j * 13) % 97 + 5, 5)
        if i == 0:
            icon(p, "more", x + gw - 20, y + 22, 16, "text")
    # context menu for Electronic
    mx, my = x0 + gw - 26, 196
    shadow(p, mx, my, 220, 158, 10, 14)
    rect(p, mx, my, 220, 158, 10, "raised", "borderStrong")
    for i, (lab, ic) in enumerate((("Play all", "play"), ("Rename…", "genre"), ("Merge into…", "merge"),
                                   ("Select its songs", "check"))):
        yy = my + 8 + i * 36
        if i == 2:
            rect(p, mx + 6, yy, 208, 34, 7, "hover")
        icon(p, ic, mx + 24, yy + 17, 15, "muted")
        text(p, mx + 42, yy, lab, 13, "text", h=34)
    nowbar(p)


VIZ = (("3D analyzer", "cube"), ("Cymatic", "cymatic"), ("Radial breath", "radial_breath"),   # the picker's
       ("Radial ripple", "radial_ripple"), ("Radial scope", "radial_scope"), ("Radial wave", "radial_wave"),
       ("Waveform", "wave"))   # menu (R11.4.5, #172): alphabetical, no lines between
VIZ_ICON = dict(v for v in VIZ if v)


DD_W, LY_W, EQ_W = 236, 100, 40
DD_X = W / 2 - (DD_W + 10 + LY_W + 10 + EQ_W) / 2   # the picker, the Lyrics switch and Equalizer, centred together


def np_top(p, lab, menu=False, lyrics=False, eq=False):
    """Now Playing's own top row: back to the library, the visualization picker showing `lab` and
    the Lyrics switch (R11.4). The picker shows its choice's icon and name and the × that clears it
    left of its chevron; cleared (`lab` None), "Visualization" muted, no icon and no × (R11.4.5)."""
    text(p, 28, 18, "‹  Library", 13, "muted", 500)
    dx, dw = DD_X, DD_W
    rect(p, dx, 16, dw, 34, 10, "accentSoft" if menu else "surface", "accent" if menu else "border")
    if lab is None:
        text(p, dx + 16, 16, "Visualization", 13, "muted", 400, h=34, w=dw - 50)
    else:
        icon(p, VIZ_ICON[lab], dx + 22, 33, 15, "accentHi")
        text(p, dx + 40, 16, lab, 13, "text", 600, h=34, w=dw - 96)
        icon(p, "close", dx + dw - 46, 33, 12, "muted")
    icon(p, "chev_down", dx + dw - 20, 33, 14, "muted")
    lx = dx + dw + 10
    rect(p, lx, 16, LY_W, 34, 10, "accentSoft" if lyrics else "surface", "accent" if lyrics else "border")
    icon(p, "lyrics", lx + 22, 33, 15, "accentHi" if lyrics else "muted")
    text(p, lx + 38, 16, "Lyrics", 13, "text" if lyrics else "muted", 600, h=34)
    ex = lx + LY_W + 10   # the Equalizer button (R19.2)
    rect(p, ex, 16, EQ_W, 34, 10, "accentSoft" if eq else "surface", "accent" if eq else "border")
    icon(p, "eq", ex + EQ_W / 2, 33, 16, "accentHi" if eq else "muted")


def viz_menu(p, on, hover=None):
    """The drop-down's menu, open, `on` checked; drawn last so it lies over the view."""
    dx, dw = DD_X, DD_W
    mh = 16 + sum(36 if v else 9 for v in VIZ)
    shadow(p, dx, 56, dw, mh, 10, 14)
    rect(p, dx, 56, dw, mh, 10, "raised", "borderStrong")
    yy = 64
    for v in VIZ:
        if not v:
            line(p, dx + 8, yy + 4.5, dx + dw - 8, yy + 4.5, "borderStrong"); yy += 9; continue
        l2, i2 = v
        if l2 == hover:
            rect(p, dx + 6, yy, dw - 12, 34, 7, "hover")
        icon(p, i2, dx + 24, yy + 17, 15, "accentHi" if l2 == on else "muted")
        text(p, dx + 44, yy, l2, 13, "text", 600 if l2 == on else 400, h=34)
        if l2 == on:
            icon(p, "check", dx + dw - 24, yy + 17, 13, "accentHi", 2)
        yy += 36


def n01_now_waveform(p):
    window(p)
    window_buttons(p)
    # backdrop tinted by the cover
    g = QRadialGradient(330, 300, 700)
    g.setColorAt(0, col("#0f3b57", 0.85)); g.setColorAt(0.6, col("#2b2450", 0.35)); g.setColorAt(1, col("bg", 0))
    rect(p, 0, 0, W, H - BAR_H, 0, g)
    np_top(p, "Waveform")
    shadow(p, 96, 92, 330, 330, 16, 30)
    art(p, 96, 92, 330, 11, 16)
    tx = 476
    text(p, tx, 120, "NOW PLAYING · TRACK 4 OF 10", 11, "#b9e6f2", 700)
    text(p, tx, 142, "Signal Fires", 44, "text", 800)
    text(p, tx, 206, "Lumen Drift", 19, "text", 600)
    text(p, tx, 236, "Glass Harbor · 2019 · Electronic", 14, "muted")
    stars(p, tx, 280, 5, r=8, gap=21)
    # the queue at full size in Up next's place (#161), down to just above the waveform; the chips
    # wrap in the room left beside it
    qw = 420
    qx = W - 40 - qw
    cx, cy = tx, 306
    for c in ("FLAC", "16-bit / 44.1 kHz", "912 kbps", "ReplayGain −6.2 dB"):
        cw = tw(c, 11, 600) + 18
        if cx > tx and cx + cw > qx - 32:
            cx, cy = tx, cy + 32
        cx += chip(p, cx, cy, c, "muted", "raised", 24, size=11) + 8
    queue_panel(p, qx, 82, qw, 444 - 18 - 82, QUEUE, hover=None)  # no panel: on the view (#161)
    # the big linear waveform
    wy, wh = 470, 150
    wx, ww = 96, W - 192
    # no panel: the waveform and its marks on the view, as the queue is (#161)
    pos = 0.38
    waveform(p, wx, wy, ww, wh, pos, seed=11, bar=3, gap=1.6, dim="#2a2f3b")
    rect(p, wx + ww * pos - 1, wy - 12, 2, wh + 24, 1, "text")
    rect(p, wx + ww * pos - 26, wy - 30, 52, 20, 6, "text")
    text(p, wx + ww * pos - 26, wy - 30, "1:38", 11, "#0b0d11", 700, w=52, h=20, align="center", mono=True)
    for k, (lab, f) in enumerate((("0:00", 0.0), ("1:00", 60 / 258), ("2:00", 120 / 258), ("3:00", 180 / 258),
                                  ("4:00", 240 / 258))):
        text(p, wx + ww * f + 4, wy + wh + 8, lab, 10.5, "faint", 600, h=16)
        line(p, wx + ww * f, wy + wh + 4, wx + ww * f, wy + wh + 22, "borderStrong")
    nowbar(p, np_open=True)


def analyzer_3d(p, base, horizon, amp):
    """Now Playing's 3D analyzer (R11.3): spectrum slices receding in time, drawn back to front so
    nearer ones hide farther ones; the front at `base`, the back at `horizon`."""
    rnd = random.Random(5)
    rows, bins = 34, 96
    cx = W / 2
    for r in range(rows - 1, -1, -1):
        z = r / (rows - 1)          # 0 = now (front), 1 = oldest (back)
        sc = 1.0 - 0.62 * z
        yb = base - (base - horizon) * (z ** 0.85)
        wid = (W - 140) * sc
        pts = []
        for b in range(bins):
            f = b / (bins - 1)
            env = math.exp(-((f - 0.12) ** 2) / 0.006) * 0.95 + math.exp(-((f - 0.35) ** 2) / 0.01) * 0.6 \
                + math.exp(-((f - 0.62) ** 2) / 0.02) * 0.35 + 0.08
            pulse = 0.65 + 0.35 * math.sin(r * 0.55 + f * 9)
            v = env * pulse * (0.75 + 0.25 * rnd.random()) * (1 - 0.15 * f)
            pts.append(QPointF(cx - wid / 2 + f * wid, yb - v * amp * sc))
        poly = QPolygonF([QPointF(cx - wid / 2, yb)] + pts + [QPointF(cx + wid / 2, yb)])
        c = QColor.fromHsvF((0.52 + 0.33 * z) % 1.0, 0.75, 1.0 - 0.45 * z)
        fill = QColor(c); fill.setAlphaF(0.10 + 0.12 * (1 - z))
        back = QColor("#0e0d18")
        p.setPen(Qt.NoPen); p.setBrush(back); p.drawPolygon(poly)
        p.setBrush(fill); p.drawPolygon(poly)
        p.setPen(QPen(c, 1.6 if r == 0 else 1.1)); p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF(pts))


N02_TOP, N02_BASE, N02_HORIZON, N02_AMP = 70, H - BAR_H - 70, 150, 210   # the analyzer's box, as the view lays it out


def np_song_card(p):
    """The song's small card at the view's top left (R11.4.2)."""
    rect(p, 28, 64, 300, 70, 12, col("surface", 0.75), "border")
    art(p, 40, 76, 46, 11, 6)
    text(p, 98, 78, "Signal Fires", 14, "text", 600, w=220)
    text(p, 98, 100, "Lumen Drift · Glass Harbor", 12, "muted", w=220)


def np_gear_box(p, words, w):
    """The gear's box at the view's top right, saying what it sets (R11.3.1, R11.5.3)."""
    rect(p, W - 28 - w, 64, w, 34, 10, col("surface", 0.75), "border")
    text(p, W - 16 - w, 64, words, 12, "muted", h=34)
    icon(p, "gear", W - 46, 81, 15, "muted")


def n02_now_3d(p):
    window(p)
    window_buttons(p)
    rect(p, 0, 0, W, H - BAR_H, 0, grad(0, 0, 0, H - BAR_H, [(0, "#0b0c12"), (1, "#141027")]))
    np_top(p, "3D analyzer", menu=True)
    analyzer_3d(p, N02_BASE, N02_HORIZON, N02_AMP)
    cx, base = W / 2, N02_BASE
    for k, lab in enumerate(("32 Hz", "125", "500", "2 k", "8 k", "16 kHz")):   # the octaves along the front
        x = cx - (W - 140) / 2 + k / 5 * (W - 140)
        text(p, x - 30, base + 10, lab, 11, "faint", w=60, align="center")
    np_song_card(p)
    np_gear_box(p, "Bands: 96 · Speed: 1×", 200)
    viz_menu(p, "3D analyzer", hover="Cymatic")
    nowbar(p, np_open=True)


def n11_now_3d_at_rest(p):
    """N02 at rest (#143): 2 seconds after the mouse stops, only the analyzer; the bar slid down
    out of view, the view, anchored to its top, reaching the window's foot, and the analyzer's box
    growing with it as the view lays it out (its top and margins kept); a thin gradient progress
    line along the bottom edge, as the mini player's."""
    window(p)
    rect(p, 0, 0, W, H, 0, grad(0, 0, 0, H, [(0, "#0b0c12"), (1, "#141027")]))
    base = H - 70
    k = (base - N02_TOP) / (N02_BASE - N02_TOP)   # the box's growth, the drawing scaled with it
    analyzer_3d(p, base, N02_TOP + (N02_HORIZON - N02_TOP) * k, N02_AMP * k)
    rest_progress(p)


def rest_progress(p):
    """At rest (R11.4.2): the thin gradient progress line along the window's bottom edge."""
    rect(p, 0, H - 3, W, 3, 0, col("#000000", 0.4))
    rect(p, 0, H - 3, W * 0.38, 3, 0, grad(0, 0, W * 0.38, 0, [(0, "cyan"), (0.6, "accent"), (1, "pink")]))


def closed_curve(pts):
    """A smooth closed curve through `pts` (Catmull-Rom), one cubic per pair of neighbours: the
    segments, so each can take its own colour."""
    n = len(pts)
    segs = []
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = QPointF(p1.x() + (p2.x() - p0.x()) / 6, p1.y() + (p2.y() - p0.y()) / 6)
        c2 = QPointF(p2.x() - (p3.x() - p1.x()) / 6, p2.y() - (p3.y() - p1.y()) / 6)
        seg = QPainterPath(p1)
        seg.cubicTo(c1, c2, p2)
        segs.append(seg)
    return segs


def scope_wave(t):
    """Radial scope's ring (R11.5.2): a made-up sound wave, -1 to 1, at `t` radians clockwise from
    the top, mirrored left to right."""
    t = abs(((t + math.pi) % (2 * math.pi)) - math.pi)
    return (0.55 * math.sin(7 * t) + 0.3 * math.sin(19 * t + 1) + 0.15 * math.sin(41 * t + 2)) * math.sin(t) ** 0.3


def ring_polar(p, cx, cy, fn, width, alpha=1.0, steps=360):
    """A closed curve r = fn(t), t clockwise from the top, coloured mirrored as the app draws it
    (radial.py): cyan at the top to pink at the foot down both sides, so the ring has no seam."""
    for k in range(steps):
        t0, t1 = k / steps * 2 * math.pi, (k + 1) / steps * 2 * math.pi
        c = theme_colour(min(k + 0.5, steps - k - 0.5) / (steps / 2))
        c.setAlphaF(alpha)
        p.setPen(QPen(c, width, Qt.SolidLine, Qt.RoundCap))
        r0, r1 = fn(t0), fn(t1)
        p.drawLine(QPointF(cx + r0 * math.sin(t0), cy - r0 * math.cos(t0)),
                   QPointF(cx + r1 * math.sin(t1), cy - r1 * math.cos(t1)))


def middle_glow(p, cx, cy, r, a):
    """The soft glow in the ring's middle, in the gradient's colours (R11.5)."""
    g = QRadialGradient(cx, cy, r)
    g.setColorAt(0, col("accent", a)); g.setColorAt(0.7, col("cyan", a * 0.35)); g.setColorAt(1, col("cyan", 0.0))
    p.setPen(Qt.NoPen); p.setBrush(g); p.drawEllipse(QPointF(cx, cy), r, r)


def inner_ring(p, kind, cx, cy, R, k=1.0):
    """Each radial analyzer's ring of radius `R` (R11.5.2), as #170's sketch draws it; `k` scales
    the lines (the mini player's)."""
    if kind == "breath":     # one circle, its size the loudness, two echoes fading behind it
        middle_glow(p, cx, cy, R * 1.05, 0.18)
        for s, a in ((0.80, 0.25), (0.88, 0.5), (0.96, 1.0)):
            ring_polar(p, cx, cy, lambda t, s=s: R * s, (3 if a == 1 else 1.5) * k, a)
    elif kind == "wave":     # even ripples, over a fainter wave of fewer
        middle_glow(p, cx, cy, R * 1.05, 0.18)
        ring_polar(p, cx, cy, lambda t: R * (0.86 + 0.07 * math.cos(6 * t)), 1.5 * k, 0.45)
        ring_polar(p, cx, cy, lambda t: R * (0.88 + 0.09 * math.cos(8 * t)), 3 * k)
    elif kind == "scope":    # the sound's own wave wrapped round, mirrored
        middle_glow(p, cx, cy, R * 0.9, 0.12)
        ring_polar(p, cx, cy, lambda t: R * (0.82 + 0.14 * scope_wave(t)), 2.2 * k, 1.0, 720)
    else:                    # ripple: rings started on beats, growing out to the rays and fading
        for s, a in ((0.98, 0.15), (0.74, 0.4), (0.5, 0.75)):
            ring_polar(p, cx, cy, lambda t, s=s: R * s, 2 * k, a)
        middle_glow(p, cx, cy, R * 0.42, 0.5)


RADIAL_R = 0.2 * min(W, H) / 2   # the ring at rest: a fifth of the window's shorter side across (R11.5.1)
RADIAL_GAP = 14                  # from the ring to the rays' start


def radial_analyzer(p, cx, cy, R, reach, kind, bands=96, gap=RADIAL_GAP, k=1.0, seed=12):
    """A radial analyzer (R11.5, #170): round its ring of radius `R`, the spectrum as rays from
    `gap` beyond it, low to high clockwise from the top, so the lowest and highest bands meet at
    12 o'clock; each ray at 75 % in its band's colour, a full one `reach` long; a smooth curve
    through the tips, each stretch in the colours of the rays it joins; a faint glow between the
    ring and the curve; then the ring of `kind` and the middle's glow. `k` scales the lines."""
    # the Disc's spectrum made fuller: at this length its quiet high bands would leave a side bare
    vals = [0.15 + 0.7 * v ** 0.75 for v in spectrum_values(bands, seed)]
    n = len(vals)
    r0 = R + gap
    ang = [-math.pi / 2 + (i + 0.5) / n * 2 * math.pi for i in range(n)]
    tips = [QPointF(cx + (r0 + 4 * k + v * reach) * math.cos(a), cy + (r0 + 4 * k + v * reach) * math.sin(a))
            for v, a in zip(vals, ang)]
    segs = closed_curve(tips)
    whole = QPainterPath(tips[0])
    for seg in segs:
        whole.connectPath(seg)
    whole.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), R, R)
    g = QRadialGradient(cx, cy, r0 + reach)
    g.setColorAt(0, col("accent", 0.0)); g.setColorAt(R / (r0 + reach), col("accent", 0.13))
    g.setColorAt(1, col("cyan", 0.03))
    p.setPen(Qt.NoPen); p.setBrush(g); p.drawPath(whole.subtracted(hole))
    for i in range(n):
        c = theme_colour(i / (n - 1))
        c.setAlphaF(0.75)
        p.setPen(QPen(c, 2.2 * k, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx + r0 * math.cos(ang[i]), cy + r0 * math.sin(ang[i])), tips[i])
    p.setBrush(Qt.NoBrush)
    for i, seg in enumerate(segs):
        a, b = tips[i], tips[(i + 1) % n]
        lg = QLinearGradient(a, b)
        lg.setColorAt(0, theme_colour(i / (n - 1))); lg.setColorAt(1, theme_colour(((i + 1) % n) / (n - 1)))
        p.setPen(QPen(QBrush(lg), 2.6 * k, Qt.SolidLine, Qt.RoundCap))
        p.drawPath(seg)
    inner_ring(p, kind, cx, cy, R, k)


def radial_reach(view_h):
    """A full band's ray: from just beyond the ring to near the view's edge (R11.5.1)."""
    return view_h / 2 - RADIAL_R - RADIAL_GAP - 4 - 22


def radial_backdrop(p, h):
    rect(p, 0, 0, W, h, 0, grad(0, 0, 0, h, [(0, "#0b0c12"), (1, "#141027")]))


def now_radial(p, kind, menu=False):
    """Now Playing with a radial analyzer (R11.5, #170): the ring in the middle of the view, the
    song's card and the gear's box as the 3D analyzer's (R11.4.2), the gear setting only Bands;
    `menu`, the picker open on it."""
    window(p)
    vh = H - BAR_H
    radial_backdrop(p, vh)
    radial_analyzer(p, W / 2, vh / 2, RADIAL_R, radial_reach(vh), kind)
    window_buttons(p)
    lab = f"Radial {kind}"
    np_top(p, lab, menu=menu)
    np_song_card(p)
    np_gear_box(p, "Bands: 96", tw("Bands: 96", 12) + 62)
    if menu:
        viz_menu(p, lab)
    nowbar(p, np_open=True)


def n13_now_radial_wave(p):
    now_radial(p, "wave", menu=True)


def n14_now_radial_breath(p):
    now_radial(p, "breath")


def n15_now_radial_scope(p):
    now_radial(p, "scope")


def n16_now_radial_ripple(p):
    now_radial(p, "ripple")


def n17_now_radial_at_rest(p):
    """N13 at rest, as N11 is N02's: only the analyzer; the bar slid away, the view reaching the
    window's foot, the ring its size, its centre at the grown view's middle, the rays' reach grown
    with the view (R11.5.1); the thin gradient progress line along the bottom edge."""
    window(p)
    radial_backdrop(p, H)
    radial_analyzer(p, W / 2, H / 2, RADIAL_R, radial_reach(H), "wave")
    rest_progress(p)


# ---------- Cymatic (R11.6, #172) ----------
# Sand on a round plate shaken by the music, gathering on the still lines of one of twelve figures
# (#172's walk thru): the plate's modes are Bessel functions, two mixed a figure, and the sand is
# settled on them by many small steps, as musikata_core.analysis.cymatic does frame by frame.

BESSEL_T = None


def bessel(n, x):
    """Bessel J_n(x) by its integral form, for any shape of x."""
    global BESSEL_T
    if BESSEL_T is None:
        BESSEL_T = np.linspace(0, np.pi, 257)
    v = np.cos(n * BESSEL_T - np.asarray(x, float)[..., None] * np.sin(BESSEL_T))
    return np.trapezoid(v, BESSEL_T, axis=-1) / np.pi


def bessel_zero(n, m):
    """The m-th zero of J_n."""
    xs = np.arange(0.05, 60, 0.01)
    j = bessel(n, xs)
    return xs[np.nonzero(np.sign(j[:-1]) != np.sign(j[1:]))[0]][m - 1]


# the twelve figures, one a pitch class, simplest at C: (n, m, weight, phase) a mode, n the lines
# through the middle, m the rings
FIG = {
    "C": [(0, 2, 1, 0), (4, 1, 0.8, 0)], "C♯": [(3, 1, 1, 0), (0, 2, 0.6, 0)],
    "D": [(4, 1, 1, 0), (1, 2, 0.5, 0.2)], "D♯": [(2, 2, 1, 0), (5, 1, 0.8, 0)],
    "E": [(2, 1, 1, 0), (6, 1, 0.6, 0)], "F": [(6, 1, 1, 0), (2, 2, 0.6, 0)],
    "F♯": [(3, 2, 1, 0), (7, 1, 0.7, 0)], "G": [(0, 3, 1, 0), (6, 1, 0.9, 0)],
    "G♯": [(1, 3, 1, 0), (9, 1, 0.6, 0)], "A": [(5, 2, 1, 0), (1, 3, 0.6, 0)],
    "A♯": [(6, 2, 1, 0), (2, 3, 0.7, 0)], "B": [(3, 3, 1, 0), (7, 2, 0.8, 0)],
}
CYM_UNIT = 300      # the figure's own radius in a 1280 x 800 window (R11.6): 3/8 of its shorter side
CYM_DENSITY = 0.053  # grains a square pixel at Medium (R11.6.3)
GRAINS = ((0.75, 0.55), (1.0, 0.9), (1.35, 0.8))   # each kind's size and brightness, mixed as sand is
_sand = {}


def plate_field(parts, ax, ay, cols, rows, rim):
    """A figure over [-ax, ax] x [-ay, ay] in the plate's units: in a disc with its rim (`rim`),
    or with no rim, its rings carried on out and the outer ones evened up (Bessel waves fade as
    1/sqrt(r))."""
    xx, yy = np.meshgrid(np.linspace(-ax, ax, cols), np.linspace(-ay, ay, rows))
    r = np.hypot(xx, yy)
    t = np.arctan2(xx, -yy)
    rs = np.linspace(0, float(r.max()) + 0.01, 2001)
    z = 0
    for n, m, w, ph in parts:
        k = bessel_zero(n, m) * 0.96
        z = z + w * np.interp(np.minimum(r, 1.0) if rim else r, rs, bessel(n, k * rs)) * np.cos(n * t + ph)
    if not rim:
        z = z * np.sqrt(np.maximum(r, 0.6))
    return z / np.abs(z[r <= 1] if rim else z).max()


def settle(pts, z, steps, rng, box, rim, jitter=0.012, rate=0.008, floor=0.8, loose=0.15):
    """Sand on the shaken plate: each grain slides down the plate's motion (z squared) toward the
    still lines and hops at random, harder where the plate moves more, a share of `loose` grains
    three times as hard, so the lines stay sandy with strays across the plate."""
    pts = pts.copy()
    kick = np.where(np.random.default_rng(11).random(len(pts)) < loose, 3.0, 1.0)
    rows, cols = z.shape
    ax, ay = box
    gy, gx = np.gradient(z * z, 2 * ay / (rows - 1), 2 * ax / (cols - 1))
    for _ in range(steps):
        ci = np.clip(((pts[:, 0] + ax) / (2 * ax) * (cols - 1)).round().astype(int), 0, cols - 1)
        ri = np.clip(((pts[:, 1] + ay) / (2 * ay) * (rows - 1)).round().astype(int), 0, rows - 1)
        a = np.abs(z[ri, ci])
        g = np.c_[gx[ri, ci], gy[ri, ci]]
        n = np.hypot(g[:, 0], g[:, 1])[:, None] + 1e-6
        pts += -rate * g / np.maximum(n, 1.0) * 0.5 - 0.004 * g / n * (a[:, None] > 0.02)
        pts += rng.normal(0, 1, pts.shape) * (jitter * kick * (floor + a))[:, None]
        if rim:
            r = np.hypot(pts[:, 0], pts[:, 1])
            out = r > 0.99
            pts[out] *= (0.99 / r[out])[:, None]
        else:
            pts[:, 0] = np.clip(pts[:, 0], -ax, ax)
            pts[:, 1] = np.clip(pts[:, 1], -ay, ay)
    return pts


def open_sand(note, vw, vh, seed=4):
    """Cymatic's rimless figure over a view vw x vh, as many grains as Medium's density asks."""
    key = ("open", note, vw, vh)
    if key not in _sand:
        ax, ay = vw / 2 / CYM_UNIT, vh / 2 / CYM_UNIT
        rows = 241
        z = plate_field(FIG[note], ax, ay, int(rows * ax / ay), rows, False)
        rng = np.random.default_rng(seed)
        count = int(CYM_DENSITY * vw * vh)
        start = np.c_[rng.uniform(-ax, ax, count), rng.uniform(-ay, ay, count)]
        _sand[key] = settle(start, z, 500, rng, (ax, ay), False)
    return _sand[key]


def disc_sand(note, count, seed=4):
    """A figure's sand inside a disc of radius 1, tighter than full size's (R15.3's Radial cymatic)."""
    key = ("disc", note, count)
    if key not in _sand:
        rng = np.random.default_rng(seed)
        z = plate_field(FIG[note], 1, 1, 241, 241, True)
        a = rng.uniform(0, 2 * np.pi, count)
        r = np.sqrt(rng.uniform(0, 1, count)) * 0.99
        _sand[key] = settle(np.c_[r * np.sin(a), -r * np.cos(a)], z, 500, rng, (1, 1), True, jitter=0.009)
    return _sand[key]


def draw_sand(p, cx, cy, rad, pts, size=1.5, buckets=36):
    """The grains, `rad` pixels a plate unit, each coloured by its angle round the centre,
    mirrored: cyan at the top to pink at the foot down both sides, as the radial rings are."""
    t = np.abs(np.arctan2(pts[:, 0], -pts[:, 1])) / math.pi
    b = np.minimum((t * buckets).astype(int), buckets - 1)
    kind = np.arange(len(pts)) % len(GRAINS)
    for k in range(buckets):
        for g, (gs, ga) in enumerate(GRAINS):
            sel = pts[(b == k) & (kind == g)]
            if not len(sel):
                continue
            c = theme_colour((k + 0.5) / buckets)
            c.setAlphaF(ga)
            p.setPen(QPen(c, size * gs, Qt.SolidLine, Qt.RoundCap))
            p.drawPoints(QPolygonF([QPointF(cx + x * rad, cy + y * rad) for x, y in sel]))


def cymatic_backdrop(p, cx, cy, reach):
    g = QRadialGradient(cx, cy, reach)
    g.setColorAt(0, col("accent", 0.09)); g.setColorAt(1, col("accent", 0.0))
    p.setPen(Qt.NoPen); p.setBrush(g); p.drawEllipse(QPointF(cx, cy), reach, reach)


def n18_now_cymatic(p):
    """Now Playing with Cymatic (R11.6, #172), the picker open on it: the round figure with no rim
    in the middle of the view, its rings carried out to the view's edges; the song's card and the
    gear's box, saying only the sand, over it."""
    window(p)
    vh = H - BAR_H
    radial_backdrop(p, vh)
    cymatic_backdrop(p, W / 2, vh / 2, vh * 0.75)
    p.save(); p.setClipRect(QRectF(0, 0, W, vh))
    draw_sand(p, W / 2, vh / 2, CYM_UNIT, open_sand("A", W, vh))
    p.restore()
    window_buttons(p)
    np_top(p, "Cymatic", menu=True)
    np_song_card(p)
    np_gear_box(p, "Sand: Medium", tw("Sand: Medium", 12) + 62)
    viz_menu(p, "Cymatic", hover="Radial ripple")
    nowbar(p, np_open=True)


def n19_now_cymatic_at_rest(p):
    """N18 at rest, as N17 is N13's: only the sand, the bar slid away, the figure its size at the
    window's middle, the sand filling the window; the thin progress line along its foot."""
    window(p)
    radial_backdrop(p, H)
    cymatic_backdrop(p, W / 2, H / 2, H)
    draw_sand(p, W / 2, H / 2, CYM_UNIT, open_sand("G", W, H))
    rest_progress(p)


def cover_spectrum(p, x, y, sz, pos, r=16, bars=32):
    """Off mode's cover (R11.4.3): faint spectrum bars over its lower part, a thin progress line at its foot."""
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(x, y, sz, sz), r, r)
    p.setClipPath(clip)
    rect(p, x, y + sz * 0.55, sz, sz * 0.45, 0, grad(0, y + sz * 0.55, 0, y + sz, [(0, col("#000000", 0.0)),
                                                                                 (1, col("#000000", 0.35))]))
    rnd = random.Random(8)
    pad, gap = 14, 3
    bw = (sz - 2 * pad - (bars - 1) * gap) / bars
    base = y + sz - 10
    for i in range(bars):
        f = i / (bars - 1)
        env = math.exp(-((f - 0.12) ** 2) / 0.008) * 0.9 + math.exp(-((f - 0.4) ** 2) / 0.02) * 0.55 + 0.12
        v = min(1.0, env * (0.7 + 0.3 * rnd.random()) * (1 - 0.25 * f))
        bh = max(3, v * sz * 0.38)
        bx = pad + x + i * (bw + gap)
        rect(p, bx, base - bh, bw, bh, 1.5, grad(0, base - bh, 0, base, [(0, col("#ffffff", 0.16)),
                                                                          (1, col("#ffffff", 0.42))]))
    rect(p, x, y + sz - 3, sz, 3, 0, col("#000000", 0.45))
    rect(p, x, y + sz - 3, sz * pos, 3, 0, "progress")
    p.restore()
    rect(p, x, y, sz, sz, r, None, col("#ffffff", 0.06))


QUEUE = [
    # section, title, artist · album, time, cover seed; every song played, oldest first (#161)
    ("PLAYED", "Tidewater", "Lumen Drift · Glass Harbor", "4:02", 11),
    (None, "Glass Harbor", "Lumen Drift · Glass Harbor", "5:11", 11),
    (None, "Small Hours", "Lumen Drift · Glass Harbor", "3:47", 11),
    ("NOW PLAYING", "Signal Fires", "Lumen Drift · Glass Harbor", "4:18", 11),
    ("COMING UP", "Neap Tide", "Lumen Drift · Tide Tables", "4:31", 131),
    (None, "Lanternlight", "Mara Okafor · Salt & Ember", "5:06", 37),
    (None, "Undertow", "Lumen Drift · Glass Harbor", "6:03", 11),
    (None, "Parallax", "Lumen Drift · Glass Harbor", "3:55", 11),
    (None, "Lowlight", "Lumen Drift · Glass Harbor", "4:40", 11),
    (None, "Salt in the Wires", "Lumen Drift · Glass Harbor", "5:26", 11),
    (None, "Breakers", "Lumen Drift · Glass Harbor", "3:12", 11),
    (None, "Harbor Lights (Reprise)", "Lumen Drift · Glass Harbor", "2:58", 11),
]


QUEUE_OUTSIDE = [
    # files opened from the system, outside the music root (R1.7.1)
    ("NOW PLAYING", "Harbor Lights", "Mara Okafor · Downloads", "4:52", 211),
    ("COMING UP", "Tidewater", "Mara Okafor · Downloads", "3:38", 211),
    (None, "Low Beacon", "Mara Okafor · Downloads", "5:14", 211),
]


QUEUE_HEAD, QUEUE_ROW, QUEUE_GAP = 22, 46, 6  # a heading, a row, and the room before a heading


def group_words(rows):
    """Each group's count and time, by its heading: "3 songs · 13m" (#161)."""
    out, sec = {}, None
    for r in rows:
        sec = r[0] or sec
        m, s_ = r[3].split(":")
        n, t = out.get(sec, (0, 0))
        out[sec] = (n + 1, t + int(m) * 60 + int(s_))
    words = {}
    for sec, (n, t) in out.items():
        mins = round(t / 60)
        span = f"{mins // 60}h {mins % 60}m" if mins >= 60 else f"{mins}m"
        words[sec] = f"({n} song{'s' if n != 1 else ''} · {span})"
    return words


def queue_panel(p, qx, qy, qw, qh, rows, home=True, hover="Lanternlight", fill=None, tip=None, tools=True):
    """The queue (R7.2, R11.4.3, #161): Save as playlist… and Clear as icons at its top right,
    then its songs in three groups, Played, Now playing and Coming up, Played's and Coming up's
    heading with its songs' count and time; no title, no border.
    `home`: scrolled as it opens, the last song played just under the heading Played, which is
    held at the list's top over the songs played before it, the scroll bar saying there is more
    above. `fill` None: no panel, the rows on what is behind. `tip`: the button under the
    pointer, its tooltip shown ("save" or "clear"). `tools` False: no buttons, the list from its
    top (the Up next popup)."""
    if fill is not None:
        rect(p, qx, qy, qw, qh, 16, fill)
    ix, iw = qx + 24, qw - 48
    for k, (name, ic, words) in [] if not tools else enumerate((("clear", "clear_queue", "Take every song out but the one playing"),
                                           ("save", "playlist", "Save the queue as a playlist"))):
        bx = qx + qw - 24 - 32 - k * 40
        if tip == name:
            rect(p, bx, qy + 16, 32, 32, 8, "hover")
        icon(p, ic, bx + 16, qy + 32, 17, "text" if tip == name else "muted")
        if tip == name:
            tooltip(p, bx + 32 - tw(words, 12) - 24, qy + 54, words)
            pointer(p, bx + 18, qy + 34)
    counted = group_words(rows)
    # each row's place in the list and its group; each group's heading, first row and last row
    places, of, groups, y = [], [], [], 0
    for i, (sec, *_rest) in enumerate(rows):
        if sec:
            y += QUEUE_GAP if i else 0
            groups.append([sec, y, y + QUEUE_HEAD, y + QUEUE_HEAD])
            y += QUEUE_HEAD
        groups[-1][3] = y
        places.append(y)
        of.append(groups[-1][0])
        y += QUEUE_ROW
    ly, lh = (qy + 58, qh - 68) if tools else (qy + 14, qh - 24)
    scroll = 0
    if home and "PLAYED" in of:
        last = max(i for i, g in enumerate(of) if g == "PLAYED")
        scroll = max(0, min(y - lh, places[last] - QUEUE_HEAD))
    # the heading held at the list's top (#161): its bottom edge between its group's first row's
    # top and its last's; the rows go under it
    held = None
    for sec, head, first, last in groups:
        bottom = min(max(scroll + QUEUE_HEAD, first), last)
        if head < scroll and bottom - QUEUE_HEAD > head:
            held = (sec, ly + bottom - QUEUE_HEAD - scroll)
    p.save()
    top = max(ly, held[1] + QUEUE_HEAD) if held else ly
    p.setClipRect(QRectF(qx, top, qw, ly + lh - top))
    def heading(sec, y_):
        w_ = text(p, ix, y_, sec, 10.5, "faint", 700, h=20)
        if sec != "NOW PLAYING":
            text(p, ix + w_ + 6, y_, counted[sec], 11, "faint", 500, h=20)

    for sec, head, _first, _last in groups:
        heading(sec, ly + head - scroll)
    for i, (sec, title, sub_, length, seed) in enumerate(rows):
        yy = ly + places[i] - scroll
        now, played = of[i] == "NOW PLAYING", of[i] == "PLAYED"
        hovered = title == hover
        if now:
            rect(p, ix - 10, yy, iw + 20, 44, 10, "accentSoft")
        if hovered:
            rect(p, ix - 10, yy, iw + 20, 44, 10, "hover")
            icon(p, "drag", ix + 2, yy + 22, 14, "muted")
        p.setOpacity(0.5 if played else 1.0)
        art(p, ix + 18, yy + 5, 34, seed, 6)
        if now:
            rect(p, ix + 18, yy + 5, 34, 34, 6, col("#000000", 0.45))
            for k, hh in enumerate((8, 14, 6)):
                rect(p, ix + 27 + k * 5, yy + 29 - hh, 3, hh, 1, "#ffffff")
        text(p, ix + 64, yy + 4, title, 13.5, "accentHi" if now else "text", 600 if now else 500, w=iw - 140, h=19)
        text(p, ix + 64, yy + 23, sub_, 12, "muted", w=iw - 140, h=17)
        text(p, ix + iw - 60, yy, length, 12.5, "muted", w=46, h=44, align="right", mono=True)
        if hovered:
            icon(p, "close", ix + iw - 2, yy + 22, 13, "muted")
        p.setOpacity(1.0)
    p.restore()
    if held:
        p.save()
        p.setClipRect(QRectF(qx, ly, qw, lh))
        heading(held[0], held[1])
        p.restore()
    if y > lh:  # the scroll bar: the list is longer than its room
        th = lh * lh / y
        rect(p, qx + qw - 9, ly + (lh - th) * scroll / (y - lh), 4, th, 2, col("text", 0.28))


def n03_now_queue(p, outside=False):
    window(p)
    g = QRadialGradient(270, 300, 760)
    g.setColorAt(0, col("#0f3b57", 0.85)); g.setColorAt(0.6, col("#2b2450", 0.35)); g.setColorAt(1, col("bg", 0))
    rect(p, 0, 0, W, H - BAR_H, 0, g)
    window_buttons(p)
    np_top(p, None)
    # the song: its cover with the spectrum and the progress line
    cx, cy, sz = 80, 82, 340
    shadow(p, cx, cy, sz, sz, 16, 30)
    art(p, cx, cy, sz, 211 if outside else 11, 16)
    cover_spectrum(p, cx, cy, sz, 0.38)
    if outside:   # a file opened from the system, outside the music root (R1.7.1)
        chip(p, cx, cy + sz + 18, "Not in your library", "warn", "warnSoft", 22, ic="attention", size=11)
        text(p, cx, cy + sz + 46, "Harbor Lights", 30, "text", 800, w=sz)
        text(p, cx, cy + sz + 90, "Mara Okafor", 17, "text", 600, w=sz)
        text(p, cx, cy + sz + 116, "~/Downloads/harbor-lights.flac", 12.5, "muted", w=sz, mono=True)
        button(p, cx, cy + sz + 146, "Add to library…", "ghost", "plus", w=170, h=32, size=12.5)
        chip(p, cx + 182, cy + sz + 151, "FLAC 24-bit / 48 kHz", "muted", "raised", 22, size=10.5)
    else:
        text(p, cx, cy + sz + 22, "NOW PLAYING · TRACK 4 OF 10", 11, "#b9e6f2", 700)
        text(p, cx, cy + sz + 40, "Signal Fires", 30, "text", 800, w=sz)
        text(p, cx, cy + sz + 84, "Lumen Drift", 17, "text", 600, w=sz)
        text(p, cx, cy + sz + 110, "Glass Harbor · 2019 · Electronic", 13, "muted", w=sz)
        stars(p, cx, cy + sz + 150, 5, r=7, gap=19)
        chip(p, cx + 116, cy + sz + 139, "FLAC 16-bit / 44.1 kHz", "muted", "raised", 22, size=10.5)
    # the queue, full size (R7.2), as it opens: the last song played just under Played (#161)
    qx, qy = 480, 82
    queue_panel(p, qx, qy, W - qx - 40, H - BAR_H - qy - 22, QUEUE_OUTSIDE if outside else QUEUE,
                home=not outside, tip=None if outside else "save")
    if outside:
        nowbar(p, np_open=True, title="Harbor Lights", artist="Mara Okafor — not in your library", seed=211, pos=0.38)
    else:
        nowbar(p, np_open=True, sleep="23:40")


def n08_up_next(p):
    """The Up next popup (R7.2, #161) over Albums, from the bar's queue button: the queue as Now
    Playing has it, in the same order and opened on the song playing, without its buttons (Save
    as playlist… and Clear are Now Playing's), on its own fill and shadow as it floats over the
    view, centred over the button and pointing down to it, with no x: a click anywhere outside
    it closes it."""
    l01_albums(p)
    bx, by = W - 280, H - BAR_H + 23  # the queue button: its centre, and its top
    point = 10  # the point down to it, from the popup's foot
    qw, qy = 420, 76
    qx = min(W - 16 - qw, max(16, bx - qw / 2))  # centred over the button, kept in the window
    qh = by - 4 - point - qy
    shadow(p, qx, qy, qw, qh, 14, 26)
    p.setPen(Qt.NoPen)
    p.setBrush(col("surface"))
    p.drawPolygon(QPolygonF([QPointF(bx - point - 2, qy + qh - 1), QPointF(bx + point + 2, qy + qh - 1),
                             QPointF(bx, qy + qh + point)]))
    earlier = [("PLAYED", t, "Lumen Drift · Tide Tables", n, 131)
               for t, n in (("Slack Water", "3:58"), ("Spring Tide", "4:44"), ("Ebb & Flow", "5:02"))]
    later = [(None, t, "Mara Okafor · Salt & Ember", n, 37)
             for t, n in (("Ember Line", "4:12"), ("Salt Road", "3:49"), ("Low Fire", "5:20"))]
    rows = earlier + [(None, *r[1:]) if r[0] == "PLAYED" else r for r in QUEUE] + later  # a longer evening
    queue_panel(p, qx, qy, qw, qh, rows, hover="Parallax", fill=col("surface"), tools=False)
    rect(p, W - 296, H - BAR_H + 23, 32, 36, 8, "hover")  # the queue button, lit while it is open
    icon(p, "queue", W - 280, H - BAR_H + 41, 18, "text")


def n07_now_not_in_library(p):
    n03_now_queue(p, outside=True)


# ------------------------------------------------------------------ the mini player (R15)
def spectrum_values(n, seed=8):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        f = i / (n - 1)
        env = math.exp(-((f - 0.12) ** 2) / 0.008) * 0.9 + math.exp(-((f - 0.4) ** 2) / 0.02) * 0.55 + 0.12
        out.append(min(1.0, env * (0.7 + 0.3 * rnd.random()) * (1 - 0.25 * f)))
    return out


def theme_colour(f):
    """The visualizations' gradient (R6.2) at 0..1: cyan, violet, pink."""
    a, b = (col("cyan"), col("accent")) if f < 0.5 else (col("accent"), col("pink"))
    t = f * 2 if f < 0.5 else f * 2 - 1
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t, a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t)


# The pin's four states (R15.2, #146), in the order a click steps through them: the state, its
# name, its tooltip, and what it does; macOS's words ("spaces"), Linux's say "desktops". Where all
# spaces can't be set (Windows, Linux on Wayland) only the first two.
PIN_STATES = (
    ("off", "Off", "Pin: off", "like any other window"),
    ("top", "On top", "Pin: on top", "above other windows"),
    ("top_spaces", "On top, all spaces", "Pin: on top, all spaces", "above other windows, on every space"),
    ("spaces", "All spaces", "Pin: all spaces", "on every space, not above other windows"),
)
PIN_MINI = "top_spaces"  # the mini player's as it starts; full size's is off


def pin(p, state, cx, cy, size=13, color=None):
    """The pin in `state`: muted while off, the accent otherwise; `color` (white over a picture)
    for all four, the fill and the badge telling them apart."""
    icon(p, f"pin_{state}", cx, cy, size, color or ("muted" if state == "off" else "accentHi"))


def mini_window(p, x, y, w, h, r, fill="side"):
    shadow(p, x, y, w, h, r, 26)
    rect(p, x, y, w, h, r, fill, "borderStrong")


def mini_chrome(p, x, y, w, color="muted", pin_state=PIN_MINI):
    """The pin and close at the top right (R15.4), in the strip that moves the window (#143)."""
    pin(p, pin_state, x + w - 46, y + 19, 14)
    icon(p, "close", x + w - 20, y + 19, 12, color)


def mini_chrome_over(p, x, y, w, pin_state=PIN_MINI):
    """The pin and × over a picture (Cover, Card): white on a dark pill."""
    rect(p, x + w - 66, y + 8, 58, 24, 12, col("#000000", 0.45))
    pin(p, pin_state, x + w - 50, y + 20, 13, "#ffffff")
    icon(p, "close", x + w - 24, y + 20, 11, "#ffffff")


def mini_controls(p, cy, xs, size=15, r=17, light=False, side=None):
    """Every layout's controls (#143): shuffle (on), previous, play/pause, next, repeat (off), then
    ⋮, its menu, at the x-centres `xs`."""
    side = side or size
    fg, dim = ("#ffffff", col("#ffffff", 0.72)) if light else ("text", "muted")
    sh, pv, pl, nx, rp, mo = xs
    icon(p, "shuffle", sh, cy, side, "accentHi")
    icon(p, "prev", pv, cy, size, fg)
    rect(p, pl - r, cy - r, 2 * r, 2 * r, r, "#ffffff" if light else "text")
    icon(p, "pause", pl, cy, size if r >= 17 else size - 1, "#111111" if light else "#0b0d11")
    icon(p, "next", nx, cy, size, fg)
    icon(p, "repeat", rp, cy, side, dim)
    icon(p, "more", mo, cy, side + 1, dim)


def clip_round(p, x, y, w, h, r):
    c = QPainterPath()
    c.addRoundedRect(QRectF(x, y, w, h), r, r)
    p.setClipPath(c, Qt.IntersectClip if p.hasClipping() else Qt.ReplaceClip)


def pointer(p, x, y):
    """The mouse pointer, its tip at (x, y)."""
    pts = ((0, 0), (0, 17), (4.2, 13), (7, 19.4), (9.7, 18.2), (6.9, 12), (12.2, 12))
    p.setPen(QPen(col("#000000"), 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(col("#ffffff"))
    p.drawPolygon(QPolygonF([QPointF(x + a, y + b) for a, b in pts]))


STRIP_W, REMOTE_CUT = 576, 230  # the Remote is the Strip from its spectrum on


def strip_row(p, x, y, w, h, dx, pin_state=PIN_MINI, pin_hover=False):
    """The Strip's row from its spectrum on, `dx` left of where the Strip draws it: the Remote is it."""
    for i, v in enumerate(spectrum_values(10)):
        bh = max(4, v * 24)
        rect(p, x + 246 - dx + i * 5, y + 40 - bh, 3, bh, 1.5, theme_colour(i / 9))
    text(p, x + 246 - dx, y + 44, "1:38", 10.5, "muted", mono=True, h=16)
    mini_controls(p, y + 38, [x + c - dx for c in (330, 368, 408, 448, 486, 522)])
    icon(p, "close", x + w - 20, y + 20, 12, "muted")
    if pin_hover:   # the button's round hover, as every icon button's (MiniPlayer.qml)
        rect(p, x + w - 32, y + 42, 24, 24, 12, col("hover", 0.8))
    pin(p, pin_state, x + w - 20, y + 54, 13)
    p.save()
    clip_round(p, x, y, w, h, 14)
    rect(p, x, y + h - 3, w, 3, 0, col("#000000", 0.4))
    rect(p, x, y + h - 3, w * 0.38, 3, 0, grad(x, 0, x + w * 0.38, 0, [(0, "cyan"), (0.6, "accent"), (1, "pink")]))
    p.restore()


def mini_strip(p, x, y, w=STRIP_W, h=76):
    """1 · Strip: the smallest, a single row."""
    mini_window(p, x, y, w, h, 14)
    art(p, x + 10, y + 10, 56, 11, 9)
    text(p, x + 78, y + 15, "Signal Fires", 14, "text", 600, w=152)
    text(p, x + 78, y + 37, "Lumen Drift · Glass Harbor", 12, "muted", w=152)
    strip_row(p, x, y, w, h, 0)


def mini_remote(p, x, y, w=STRIP_W - REMOTE_CUT, h=76, menu=False, pin_state=PIN_MINI, pin_hover=False):
    """7 · Remote: the right half of the Strip, only the spectrum, time and controls; `menu`, its ⋮
    pressed, its menu open."""
    mini_window(p, x, y, w, h, 14)
    if menu:
        rect(p, x + 522 - REMOTE_CUT - 16, y + 22, 32, 32, 16, "hover")
    strip_row(p, x, y, w, h, REMOTE_CUT, pin_state, pin_hover)


def mini_cover(p, x, y, s=300, hover=True, pin_state=PIN_MINI):
    """2 · Cover: the art edge to edge, with the spectrum and the progress; `hover`, shown after a
    mouse move or a key press (hidden 2 seconds after the mouse stops): the song, its controls, ×
    and the pin over a dark gradient (#143)."""
    shadow(p, x, y, s, s, 16, 26)
    art(p, x, y, s, 11, 16)
    ink = shade_under(p, x, y + s * 0.7, s, s * 0.3)
    p.save()
    clip_round(p, x, y, s, s, 16)
    if hover:
        rect(p, x, y + s * 0.3, s, s * 0.7, 0, grad(0, y + s * 0.3, 0, y + s, [(0, col("#000000", 0.0)),
                                                                              (0.4, col("#000000", 0.55)),
                                                                              (1, col("#000000", 0.88))]))
    vals = spectrum_values(28, 9)
    bw = (s - 28 - 27 * 3) / 28
    for i, v in enumerate(vals):
        bh = max(3, v * s * 0.3)
        shaded_bar(p, x + 14 + i * (bw + 3), y + s - 8 - bh, bw, bh, ink)
    rect(p, x, y + s - 3, s, 3, 0, col("#000000", 0.5))
    rect(p, x, y + s - 3, s * 0.38, 3, 0, "progress")
    p.restore()
    rect(p, x, y, s, s, 16, None, col("#ffffff", 0.08))
    if not hover:
        return
    mini_chrome_over(p, x, y, s, pin_state)
    text(p, x + 18, y + s - 120, "Signal Fires", 18, "#ffffff", 700, w=s - 36)
    text(p, x + 18, y + s - 94, "Lumen Drift · Glass Harbor", 12, col("#ffffff", 0.72), w=s - 36)
    mini_controls(p, y + s - 42, [x + c for c in (30, 76, 122, 168, 214)] + [x + s - 24], light=True)


def shade_under(p, x, y, w, h):
    """The shade the spectrum's bars take over what is drawn at x, y, w, h (R2.6.1, tints.shade_of):
    black where its mean luminance is over 0.179, where black contrasts more than white, else
    white."""
    img = p.device()
    box = p.transform().mapRect(QRectF(x, y, w, h)).toRect().intersected(img.rect())
    total = n = 0
    for py in range(box.top(), box.bottom() + 1, 4):
        for px in range(box.left(), box.right() + 1, 4):
            c = QColor(img.pixel(px, py))
            lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                   for v in (c.redF(), c.greenF(), c.blueF())]
            total += 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
            n += 1
    return "#000000" if n and total / n > (1.05 * 0.05) ** 0.5 - 0.05 else "#ffffff"


def shaded_bar(p, x, y, w, h, ink):
    """A spectrum's bar in `ink` (black or white) at 75 %, over a faint halo a pixel wide in the
    other (spectrumitem.shaded)."""
    other = "#ffffff" if ink == "#000000" else "#000000"
    rect(p, x - 1, y - 1, w + 2, h + 2, 0, col(other, 0.3))
    rect(p, x, y, w, h, 0, col(ink, 0.75))


def playing_cover(p, x, y, s, r, state="playing", pos=0.38):
    """The cover of what's playing where songs are listed (#146, R2.6.1): the mini player's Cover
    layout at rest (M03) on it, sized to the cover (playingcovers.shape). Its spectrum along the
    foot, the levels the mini player's are drawn with, gathered into fewer bars where the cover is
    too small for 28 to read (each the largest of its group, as the spectrum gathers its bands),
    none under 56 pixels; black or white at 75 % as reads on the cover's bottom strip, each over a
    faint halo in the other; the green progress line on its bottom edge, inside its rounded
    corners. `state` "paused": each bar a 2-pixel stub, still, the line where it stopped; "still"
    (Reduce motion, R18.5): no bars, only the line."""
    k = s / 300  # the mini player's Cover is 300 wide
    pad, gap = max(3.0, 14 * k), max(1.0, 3 * k)
    n = max(4, min(28, int((s - 2 * pad + gap) / (3 + gap)))) if s >= 56 else 0
    vals = spectrum_values(28, 9)
    vals = [max(vals[i * 28 // n:(i + 1) * 28 // n]) for i in range(n)]
    bw = (s - 2 * pad - (n - 1) * gap) / n if n else 0
    tall = s * 0.3
    foot = y + s - max(2.0, 8 * k)
    thick = max(2.0, 3 * k)
    ink = shade_under(p, x, y + s - tall, s, tall)
    p.save()
    clip_round(p, x, y, s, s, r)
    if state != "still":
        for i, v in enumerate(vals):
            bh = max(2, v * tall) if state == "playing" else 2
            shaded_bar(p, x + pad + i * (bw + gap), foot - bh, bw, bh, ink)
    rect(p, x, y + s - thick, s, thick, 0, col("#000000", 0.4))
    rect(p, x, y + s - thick, s * pos, thick, 0, "progress")
    p.restore()


def mini_card(p, x, y, w=300, cover=True):
    """3 · Card: everything about the song, upright, the cover edge to edge at its top with × and the
    pin over it (#143), no next song (#150). 6 · Details: the same without the cover."""
    cs = w - 32
    top = y + (w + 16 if cover else 44)
    h = top - y + 196
    mini_window(p, x, y, w, h, 18, "surface")
    p.save()
    clip_round(p, x, y, w, h, 18)
    rect(p, x, y, w, h * 0.7, 0, grad(0, y, 0, y + h * 0.7, [(0, col(art_colour(11), 0.32)), (1, col("surface", 0.0))]))
    if cover:
        art(p, x, y, w, 11, 0, border=False)
        rect(p, x, y + w - 1, w, 1, 0, col("#000000", 0.4))
    p.restore()
    if cover:
        mini_chrome_over(p, x, y, w)
    else:
        mini_chrome(p, x, y, w)
    yy = top
    text(p, x + 16, yy, "TRACK 4 OF 10 · GLASS HARBOR", 10.5, "#b9e6f2", 700, w=cs)
    text(p, x + 16, yy + 18, "Signal Fires", 21, "text", 800, w=cs - 80)
    stars(p, x + w - 16 - 5 * 13, yy + 34, 5, r=5, gap=13)
    text(p, x + 16, yy + 50, "Lumen Drift · 2019 · Electronic", 12.5, "muted", w=cs)
    waveform(p, x + 16, yy + 82, cs, 26, 0.38, seed=11, bar=2, gap=1.2)
    rect(p, x + 16 + cs * 0.38 - 1, yy + 78, 2, 34, 1, "text")
    text(p, x + 16, yy + 112, "1:38", 10.5, "muted", mono=True, h=14)
    text(p, x + w - 66, yy + 112, "4:18", 10.5, "muted", mono=True, h=14, w=50, align="right")
    cy, cx = yy + 152, x + w / 2
    mini_controls(p, cy, (cx - 84, cx - 42, cx, cx + 42, cx + 84, cx + 126), size=17, r=20, side=16)
    return h


def mini_analyzer(p, x, y, w=496, h=170, hover=True):
    """4 · Analyzer: a small 3D analyzer (R11.3) and the progress; `hover`, shown as Cover's are
    (#143): the song over it, its controls, × and the pin."""
    mini_window(p, x, y, w, h, 14, "#0c0b14")
    p.save()
    clip_round(p, x, y, w, h, 14)
    rect(p, x, y, w, h, 0, grad(0, y, 0, y + h, [(0, "#0b0c12"), (1, "#16112b")]))
    rnd = random.Random(5)
    rows, bins = 16, 56
    cx, base, horizon = x + w / 2, y + h - 14, y + 34
    for r in range(rows - 1, -1, -1):
        z = r / (rows - 1)
        sc = 1.0 - 0.55 * z
        yb = base - (base - horizon) * (z ** 0.85)
        wid, amp = (w - 24) * sc, 74 * sc
        pts = []
        for b in range(bins):
            f = b / (bins - 1)
            env = math.exp(-((f - 0.12) ** 2) / 0.006) * 0.95 + math.exp(-((f - 0.35) ** 2) / 0.01) * 0.6 \
                + math.exp(-((f - 0.62) ** 2) / 0.02) * 0.35 + 0.08
            v = env * (0.65 + 0.35 * math.sin(r * 0.7 + f * 9)) * (0.75 + 0.25 * rnd.random()) * (1 - 0.15 * f)
            pts.append(QPointF(cx - wid / 2 + f * wid, yb - v * amp))
        poly = QPolygonF([QPointF(cx - wid / 2, yb)] + pts + [QPointF(cx + wid / 2, yb)])
        c = QColor.fromHsvF((0.52 + 0.33 * z) % 1.0, 0.75, 1.0 - 0.45 * z)
        fill = QColor(c); fill.setAlphaF(0.10 + 0.12 * (1 - z))
        p.setPen(Qt.NoPen); p.setBrush(QColor("#0e0d18")); p.drawPolygon(poly)
        p.setBrush(fill); p.drawPolygon(poly)
        p.setPen(QPen(c, 1.4 if r == 0 else 1.0)); p.setBrush(Qt.NoBrush); p.drawPolyline(QPolygonF(pts))
    rect(p, x, y + h - 2, w * 0.38, 2, 0, grad(x, 0, x + w * 0.38, 0, [(0, "cyan"), (0.6, "accent"), (1, "pink")]))
    p.restore()
    if not hover:
        return
    rect(p, x + 10, y + 10, 236, 50, 12, col("#0b0d11", 0.72), "border")
    art(p, x + 17, y + 17, 36, 11, 6)
    text(p, x + 62, y + 15, "Signal Fires", 13, "text", 600, w=176, h=20)
    text(p, x + 62, y + 34, "Lumen Drift · Glass Harbor", 11, "muted", w=176, h=18)
    pin(p, PIN_MINI, x + w - 46, y + 20, 13)
    icon(p, "close", x + w - 20, y + 20, 11, "muted")
    px, pw = x + w - 12 - 212, 212   # the pill runs to the window's edge, ⋮ at its end
    rect(p, px, y + h - 52, pw, 40, 20, col("#0b0d11", 0.72), "border")
    mini_controls(p, y + h - 32, [px + c for c in (24, 58, 92, 126, 160, 192)], size=14, r=15)


def mini_disc(p, x, y, w=264, h=320, hover_at=None):
    """5 · Disc: the cover as a disc, the spectrum around it, the green progress ring, which seeks
    (#143); `hover_at`, the pointer on the ring at that part of the song: the ring thicker, its time
    in a tip."""
    mini_window(p, x, y, w, h, 22, "side")
    cx, cy, R = x + w / 2, y + 116, 74
    vals = spectrum_values(72, 12)
    for i, v in enumerate(vals):
        a = -math.pi / 2 + i / len(vals) * 2 * math.pi
        r0, r1 = R + 13, R + 13 + 3 + v * 16
        p.setPen(QPen(theme_colour(i / (len(vals) - 1)), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx + r0 * math.cos(a), cy + r0 * math.sin(a)),
                   QPointF(cx + r1 * math.cos(a), cy + r1 * math.sin(a)))
    ring = 5.5 if hover_at is not None else 3
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(col("borderStrong"), ring))
    p.drawEllipse(QPointF(cx, cy), R + 6, R + 6)
    p.setPen(QPen(col("progress"), ring, Qt.SolidLine, Qt.RoundCap))
    p.drawArc(QRectF(cx - R - 6, cy - R - 6, 2 * R + 12, 2 * R + 12), 90 * 16, int(-0.38 * 360 * 16))
    p.save()
    disc = QPainterPath()
    disc.addEllipse(QPointF(cx, cy), R, R)
    p.setClipPath(disc)
    art(p, cx - R, cy - R, 2 * R, 11, 0, border=False)
    p.setBrush(Qt.NoBrush)
    for k in range(3):
        p.setPen(QPen(col("#000000", 0.18), 1)); p.drawEllipse(QPointF(cx, cy), R * (0.55 + k * 0.14), R * (0.55 + k * 0.14))
    p.restore()
    rect(p, cx - 15, cy - 15, 30, 30, 15, col("#000000", 0.35))
    rect(p, cx - 6, cy - 6, 12, 12, 6, "side")
    mini_chrome(p, x, y, w)
    text(p, x, y + 220, "Signal Fires", 16, "text", 700, w=w, align="center")
    text(p, x, y + 244, "Lumen Drift · Glass Harbor", 12, "muted", w=w, align="center")
    mini_controls(p, y + 288, (cx - 76, cx - 40, cx, cx + 40, cx + 76, cx + 110), r=18)
    if hover_at is not None:   # the time under the pointer, as the waveform seek bar's (R11.2)
        a = -math.pi / 2 + hover_at * 2 * math.pi
        hx, hy = cx + (R + 6) * math.cos(a), cy + (R + 6) * math.sin(a)
        s = round(hover_at * 258)
        tip = f"{s // 60}:{s % 60:02d}"
        tw_ = tw(tip, 12, 600, mono=True) + 20
        rect(p, hx - tw_ - 6, hy - 38, tw_, 28, 8, "raised", "borderStrong")
        text(p, hx - tw_ - 6, hy - 38, tip, 12, "text", 600, w=tw_, h=28, align="center", mono=True)
        pointer(p, hx, hy)


def mini_radial(p, x, y, kind, w=264, h=320):
    """A radial layout (R15.3, #170), laid out as the Disc: in the disc's place a small radial
    analyzer of `kind` with 72 rays, then the titles as the Disc's, the progress as a thin
    gradient line as Analyzer's (it doesn't seek), then the controls, ⋮, × and the pin."""
    mini_window(p, x, y, w, h, 22, "side")
    cx, cy = x + w / 2, y + 108
    radial_analyzer(p, cx, cy, 45, 39, kind, bands=72, gap=8, k=0.75)
    mini_chrome(p, x, y, w)
    text(p, x, y + 208, "Signal Fires", 16, "text", 700, w=w, align="center")
    text(p, x, y + 232, "Lumen Drift · Glass Harbor", 12, "muted", w=w, align="center")
    lx, lw = x + 28, w - 56
    rect(p, lx, y + 261, lw, 2, 1, "borderStrong")
    rect(p, lx, y + 261, lw * 0.38, 2, 1, grad(lx, 0, lx + lw * 0.38, 0, [(0, "cyan"), (0.6, "accent"), (1, "pink")]))
    mini_controls(p, y + 290, (cx - 76, cx - 40, cx, cx + 40, cx + 76, cx + 110), r=18)


def desktop(p):
    """The desktop a mini player floats on, MusiKata's own window minimized."""
    rect(p, 0, 0, W, H, 0, grad(0, 0, W, H, [(0, "#161b2b"), (1, "#0a0c12")]))
    for gx, gy, rr, c, a in ((260, 640, 560, "accent", 0.10), (1060, 140, 480, "cyan", 0.07)):
        g = QRadialGradient(gx, gy, rr); g.setColorAt(0, col(c, a)); g.setColorAt(1, col(c, 0.0))
        rect(p, 0, 0, W, H, 0, g)


MINI_LAYOUTS = ("Analyzer", "Card", "Cover", "Details", "Disc", "Radial breath", "Radial cymatic", "Radial ripple",
                "Radial scope", "Radial wave", "Remote", "Strip")   # by name, in alphabetical order, as its menu lists them (R15.4)


def mini_label(p, x, y, n, name, what, w):
    tx = x + text(p, x, y, f"{n}  {name}" if n else name, 13, "text", 700)
    text(p, tx + 10, y + 1, what, 11.5, "muted", w=w - (tx - x) - 10)


def m01_mini_players(p):
    desktop(p)
    a, b, c = 64, 388, 712
    mini_label(p, a, 28, None, "Card", "the cover edge to edge", 300)
    mini_card(p, a, 56)
    mini_label(p, b, 28, None, "Cover", "shown: the song and its controls", 300)
    mini_cover(p, b, 56)
    mini_label(p, b, 384, None, "Details", "the Card without art", 300)
    mini_card(p, b, 412, cover=False)
    mini_label(p, c, 28, None, "Analyzer", "shown: the song over it, its controls", 496)
    mini_analyzer(p, c, 56)
    mini_label(p, c + (496 - 264) / 2, 254, None, "Disc", "progress ring, spectrum rays", 264)
    mini_disc(p, c + (496 - 264) / 2, 282)
    mini_label(p, a, 676, None, "Strip", "the smallest: one row, a tiny spectrum, the progress under it", STRIP_W)
    mini_strip(p, a, 704)
    mini_label(p, a + STRIP_W + 24, 676, None, "Remote", "the Strip's right half", STRIP_W - REMOTE_CUT)
    mini_remote(p, a + STRIP_W + 24, 704)


RADIAL_MINI = (("breath", "its size, the loudness"), ("wave", "ripples round, turning"),
               ("scope", "the sound's own wave"), ("ripple", "rings out on the beats"))


def m05_mini_player_radial(p):
    """The four radial layouts (R15.3, #170) on the desktop, as M01 draws the others."""
    desktop(p)
    gap = 40
    x0 = (W - 4 * 264 - 3 * gap) / 2
    for i, (kind, what) in enumerate(RADIAL_MINI):
        x = x0 + i * (264 + gap)
        mini_label(p, x, 212, None, f"Radial {kind}", what, 264)
        mini_radial(p, x, 240, kind)


RADIAL_WHOLE = 96   # the radial layouts' whole radius: the ring 45, the gap 8, the rays to 39 (M05)


def radial_cymatic_disc(p, cx, cy, note="D♯"):
    """Radial cymatic's disc (R15.3, #172): the sand plate half the whole's radius, its faint disc
    and thin rim, in the ring's place, the radial layouts' 72 rays round it."""
    rp, gap = RADIAL_WHOLE * 0.5, 6
    keep = globals()["inner_ring"]
    globals()["inner_ring"] = lambda *a, **kw: None
    radial_analyzer(p, cx, cy, rp, RADIAL_WHOLE - rp - gap - 3, "wave", bands=72, gap=gap, k=0.75)
    globals()["inner_ring"] = keep
    g = QRadialGradient(cx, cy, rp - 1)
    g.setColorAt(0, col("accent", 0.10)); g.setColorAt(0.7, col("accent", 0.05)); g.setColorAt(1, col("cyan", 0.03))
    p.setPen(QPen(col("#ffffff", 0.07), 1)); p.setBrush(g); p.drawEllipse(QPointF(cx, cy), rp - 1, rp - 1)
    draw_sand(p, cx, cy, rp - 1, disc_sand(note, 2000), 0.8)


def mini_radial_cymatic(p, x, y, w=264, h=320):
    """The Radial cymatic layout (R15.3, #172), laid out as the other radial layouts (M05)."""
    mini_window(p, x, y, w, h, 22, "side")
    cx = x + w / 2
    radial_cymatic_disc(p, cx, y + 108)
    mini_chrome(p, x, y, w)
    text(p, x, y + 208, "Signal Fires", 16, "text", 700, w=w, align="center")
    text(p, x, y + 232, "Lumen Drift · Glass Harbor", 12, "muted", w=w, align="center")
    lx, lw = x + 28, w - 56
    rect(p, lx, y + 261, lw, 2, 1, "borderStrong")
    rect(p, lx, y + 261, lw * 0.38, 2, 1, grad(lx, 0, lx + lw * 0.38, 0, [(0, "cyan"), (0.6, "accent"), (1, "pink")]))
    mini_controls(p, y + 290, (cx - 76, cx - 40, cx, cx + 40, cx + 76, cx + 110), r=18)


def m06_mini_player_radial_cymatic(p):
    """Radial cymatic (R15.3, #172) beside Radial wave at the same size, on the desktop, centred
    as M05 lays out its layouts."""
    desktop(p)
    gap = 40
    x0 = (W - 2 * 264 - gap) / 2
    mini_label(p, x0, 212, None, "Radial wave", "for comparison (M05)", 264)
    mini_radial(p, x0, 240, "wave")
    x1 = x0 + 264 + gap
    mini_label(p, x1, 212, None, "Radial cymatic", "sand in the ring, rays round it", 264)
    mini_radial_cymatic(p, x1, 240)


def menu_h(items):
    return 16 + sum(22 if it[0].startswith("^") else 9 if it[0] == "-" else 30 for it in items)


def menu(p, mx, my, mw, items, hover=None):
    """A menu as the mini player's is drawn (M02), the style every ⋮ menu takes (#143): `items` are
    (label, opts) rows, ("-",) separators and ("^HEAD",) section heads; opts: check, icon, num,
    key, value (in the accent), sub (a submenu's chevron) and note (muted, after the label)."""
    mh = menu_h(items)
    shadow(p, mx, my, mw, mh, 10, 14)
    rect(p, mx, my, mw, mh, 10, "raised", "borderStrong")
    yy = my + 8
    for it in items:
        lab, o = it[0], (it[1] if len(it) > 1 else {})
        if lab.startswith("^"):
            text(p, mx + 14, yy, lab[1:], 10, "faint", 700, h=22); yy += 22; continue
        if lab == "-":
            line(p, mx + 8, yy + 4.5, mx + mw - 8, yy + 4.5, "borderStrong"); yy += 9; continue
        if lab == hover:
            rect(p, mx + 6, yy, mw - 12, 30, 7, "hover")
        if o.get("check"):
            icon(p, "check", mx + 22, yy + 15, 13, "accentHi", 2)
        if o.get("icon"):
            icon(p, o["icon"], mx + 22, yy + 15, 13, "accentHi")
        lw = text(p, mx + 40, yy, lab, 13, "text", h=30)
        if o.get("note"):
            text(p, mx + 40 + lw + 6, yy, o["note"], 13, "muted", h=30)
        if o.get("num"):
            text(p, mx + mw - 40, yy, o["num"], 11, "faint", h=30, w=26, align="right", mono=True)
        if o.get("key"):
            text(p, mx + mw - 110, yy, o["key"], 11, "faint", h=30, w=98, align="right")
        if o.get("value"):   # R7.10: the sleep timer's time left
            text(p, mx + mw - 96, yy, o["value"], 11, "accentHi", 600, h=30, w=60, align="right", mono=True)
        if o.get("sub"):
            icon(p, "chev_right", mx + mw - 22, yy + 15, 12, "faint")
        yy += 30
    return mh


def pin_items(state, word="spaces"):
    """The pin in the menus (#146): two checkboxes, On top and All spaces (All desktops on Linux),
    in a section of their own, checked as `state` has them."""
    return [("On top", {"check": state in ("top", "top_spaces")}),
            (f"All {word}", {"check": state in ("spaces", "top_spaces")})]


def m02_mini_player_menu(p):
    desktop(p)
    # someone else's windows, plain shapes, under the mini player
    for wx, wy, ww, wh in ((90, 70, 640, 430), (520, 210, 560, 360)):
        shadow(p, wx, wy, ww, wh, 10, 20)
        rect(p, wx, wy, ww, wh, 10, "#1a1d24", "#2a2e38")
        rect(p, wx, wy, ww, 34, 10, "#20242c")
        rect(p, wx, wy + 24, ww, 10, 0, "#20242c")
        for k in range(3):
            rect(p, wx + 14 + k * 18, wy + 12, 10, 10, 5, "#3a3f4b")
        for k in range(7):
            rect(p, wx + 28, wy + 62 + k * 34, (ww - 56) * (0.9 - 0.08 * (k % 4)), 10, 5, "#272b34")
    # the Remote in the screen's corner, its ⋮ pressed and its menu open above it
    rw = STRIP_W - REMOTE_CUT
    rx, ry = W - 24 - rw, H - 24 - 76
    mini_remote(p, rx, ry, menu=True)
    mw = 264
    items = [("^LAYOUT",)] + [(n, {"check": n == "Remote"}) for n in MINI_LAYOUTS] + \
        [("-",), ("Sleep timer", {"icon": "moon", "value": "23:40", "sub": True}),
         ("Move", {"icon": "move4"}), ("Size", {"icon": "resize"}), ("-",)] + pin_items(PIN_MINI) + \
        [("-",), ("Full-size mode", {"key": "F6"})]
    mx = rx + rw - mw - 6
    menu(p, mx, ry - menu_h(items) - 8, mw, items, hover="Full-size mode")
    # the tooltip that names the song, since the Remote doesn't
    tx, ty = rx - 236, ry + 22
    rect(p, tx, ty, 222, 34, 8, "raised", "borderStrong")
    text(p, tx + 12, ty, "Signal Fires — Lumen Drift", 12, "text", h=34, w=200)


def tooltip(p, x, y, words):
    """A tooltip as the mini player's are drawn (M02), its left edge at x; returns its width."""
    w = tw(words, 12) + 24
    rect(p, x, y, w, 30, 8, "raised", "borderStrong")
    text(p, x + 12, y, words, 12, "text", h=30, w=w - 20)
    return w


def zoomed(p, x, y, region, draw, k=2):
    """`region` (x, y, w, h) of what `draw(p)` paints, drawn k times as large with its top left at
    (x, y): the interface at 200 %."""
    rx, ry, rw, rh = region
    p.save()
    p.translate(x, y)
    p.scale(k, k)
    p.translate(-rx, -ry)
    p.setClipRect(QRectF(rx, ry, rw, rh))
    draw(p)
    p.restore()
    rect(p, x, y, rw * k, rh * k, 0, None, col("#ffffff", 0.12))


def m04_pin_states(p):
    """The pin's four states (R15.2, #146), one to a row in the order a click steps through them:
    the state and what it does; the Remote at 100 % with the pointer on its pin and the tooltip
    naming the state; the Remote's right end at 200 %; the pin over a cover (Cover, Card) at 200 %."""
    desktop(p)
    a, b, c, d = 64, 330, 724, 1000
    rw = STRIP_W - REMOTE_CUT
    for x, head in ((a, "STATE · A CLICK STEPS DOWN"), (b, "THE REMOTE, 100 %, THE POINTER ON THE PIN"),
                    (c, "THE STRIP'S END, 200 %"), (d, "OVER A COVER, 200 %")):
        text(p, x, 18, head, 10.5, "faint", 700, h=20, w=380)
    for i, (key, words, tip, what) in enumerate(PIN_STATES):
        y0 = 56 + i * 176
        nxt = PIN_STATES[(i + 1) % len(PIN_STATES)][1]
        text(p, a, y0 + 22, f"{i + 1}  {words}", 14, "text", 700, w=250, h=22)
        text(p, a, y0 + 46, what[0].upper() + what[1:], 12, "muted", w=250, h=20)
        text(p, a, y0 + 66, f"A click: {nxt.lower() if nxt == 'Off' else nxt}", 12, "muted", w=250, h=20)
        starts = {"top_spaces": "The mini player starts here", "off": "Full size starts here"}.get(key)
        if starts:
            text(p, a, y0 + 90, starts, 12, "accentHi", 600, w=250, h=20)
        mini_remote(p, b, y0 + 20, pin_state=key, pin_hover=True)
        px, py = b + rw - 20, y0 + 20 + 54
        tw_ = tw(tip, 12) + 24
        tooltip(p, px + 16 - tw_, py + 24, tip)
        pointer(p, px + 7, py + 7)   # on the button, clear of the pin it hovers
        zoomed(p, c, y0 + 8, (rw - 120, 0, 120, 76), lambda q, key=key: mini_remote(q, 0, 0, pin_state=key))
        zoomed(p, d, y0 + 30, (300 - 110, 0, 110, 44), lambda q, key=key: mini_cover(q, 0, 0, pin_state=key))
    text(p, a, 752, "macOS's words. On Linux the pin says desktops: \"Pin: on top, all desktops\", "
         "\"Pin: all desktops\".", 12, "muted", w=1150, h=20)
    text(p, a, 772, "Windows and Linux on Wayland can't put a window on all spaces: there the pin has only 1 "
         "and 2, a click switches between them, and the mini player's menu shows On top alone.", 12, "muted", w=1150, h=20)


def drag_mark(p, x0, y0, x1, y1, label, side="above"):
    """The mockup's own note of where a window is moved from: a bracket outside the window, not
    part of MusiKata (#143 draws no hint of its own)."""
    pen = QPen(col("warn"), 1.4)
    pen.setDashPattern([3, 3])
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
    if side == "above":
        text(p, x0, y0 - 24, label, 11.5, "warn", 600, w=400, h=20)
    else:
        text(p, x1 + 10, (y0 + y1) / 2 - 10, label, 11.5, "warn", 600, w=300, h=20)


def m03_mini_player_states(p):
    """What M01 can't show (#143): Cover and Analyzer at rest, Disc with the pointer on its ring,
    and the strips the window is moved by."""
    desktop(p)
    mini_label(p, 64, 28, None, "Cover", "at rest: the art, the spectrum, the progress", 300)
    mini_cover(p, 64, 56, hover=False)
    mini_label(p, 388, 28, None, "Analyzer", "at rest: the analyzer and the progress", 496)
    mini_analyzer(p, 388, 56, hover=False)
    mini_label(p, 940, 28, None, "Disc", "the pointer on its ring", 290)
    mini_disc(p, 940, 56, hover_at=170 / 258)
    # the drag strips: along the top, and at the right end of Strip's and Remote's one row
    mini_label(p, 64, 404, None, "Moving the window",
               "only by the strip where × and the pin sit. MusiKata draws no hint of it: the dashed lines "
               "are this mockup's", 1150)
    mini_strip(p, 64, 470)
    drag_mark(p, 64 + STRIP_W - 40, 470, 64 + STRIP_W, 546, "drag strip")
    rw = STRIP_W - REMOTE_CUT
    mini_remote(p, 64, 620)
    drag_mark(p, 64 + rw - 40, 620, 64 + rw, 696, "drag strip")
    mini_card(p, 720, 470, cover=False)
    drag_mark(p, 720, 470, 1020, 508, "drag strip", side="right")


PLAYING_STATES = (
    ("Playing", "playing", ("The bars move with the music.", "The line is how far the song has played.")),
    ("Paused", "paused", ("The bars drop to stubs and stay still.", "The line stays where it stopped.")),
    ("Reduce motion", "still", ("No bars, playing or paused.", "Only the line, as it plays.")),
)


def l20_playing_covers(p):
    """The cover of what's playing where songs are listed (#146), in its three states side by side:
    an album tile (Albums, an artist's or a genre's page), a Folders tile, the album page's cover,
    and the small covers of a Folders card, a Folders list row and an Albums list row."""
    window(p)
    text(p, 40, 22, "The cover of what's playing", 20, "text", 700)
    text(p, 40, 52, "Wherever songs are listed or presented, the mini player's Cover on it, sized to the cover. "
         "Not the mini player or Now Playing, which have their own; the outline stays.", 12.5, "muted", w=1200)
    gap = 16
    cw = (W - 80 - 2 * gap) / 3
    for i, (head, state, words) in enumerate(PLAYING_STATES):
        px = 40 + i * (cw + gap)
        rect(p, px, 90, cw, 556, 14, "surface", "border")
        text(p, px + 20, 104, head, 15, "text", 700)
        # Albums' tile and Folders' (Small images), at their size
        ax = px + (cw - 324) / 2
        fx = ax + 172
        text(p, ax, 134, "ALBUMS", 10.5, "faint", 700)
        text(p, fx, 134, "FOLDERS", 10.5, "faint", 700)
        art(p, ax, 156, 152, 11)
        playing_cover(p, ax, 156, 152, 10, state)
        rect(p, ax - 3, 153, 158, 158, 12, None, "accent", 2)
        text(p, ax, 316, "Glass Harbor", 13.5, "text", 600, w=152)
        text(p, ax, 336, "Lumen Drift · 2019", 12, "muted", w=152)
        mosaic(p, fx, 156, 152, [11, 301, 131], 10)
        playing_cover(p, fx, 156, 152, 10, state)
        rect(p, fx - 3, 153, 158, 158, 12, None, "accent", 2)
        state_dot(p, fx + 152 - 13, 169, ("warn", "2 to fix"))
        text(p, fx, 316, "Lumen Drift", 13.5, "text", 600, w=152)
        text(p, fx, 336, "3 folders · 37 songs", 12, "muted", w=152)
        # the album page's cover, 220 there, at 80 %
        text(p, ax, 376, "ALBUM PAGE, AT 80 %", 10.5, "faint", 700)
        p.save()
        p.translate(ax, 398)
        p.scale(0.8, 0.8)
        shadow(p, 0, 0, 220, 220, 12, 22)
        art(p, 0, 0, 220, 11, 12)
        playing_cover(p, 0, 0, 220, 12, state)
        p.restore()
        # the small covers: a Folders card's, a Folders list row's, an Albums list row's
        sx = ax + 176 + 28
        text(p, sx, 376, "SMALL COVERS", 10.5, "faint", 700)
        mosaic(p, sx, 398, 72, [11, 301, 131], 8)
        playing_cover(p, sx, 398, 72, 8, state)
        text(p, sx, 472, "Folders card · 72", 10.5, "muted", w=130)
        art(p, sx, 500, 56, 11, 7)
        playing_cover(p, sx, 500, 56, 7, state)
        art(p, sx + 72, 520, 36, 11, 5)
        playing_cover(p, sx + 72, 520, 36, 5, state)
        text(p, sx, 558, "List row · 56", 10.5, "muted", w=66)
        text(p, sx + 72, 558, "Row · 36", 10.5, "muted", w=60)
        for j, w_ in enumerate(words):
            text(p, px + 20, 592 + j * 20, w_, 12.5, "#c9cdd8" if j == 0 else "muted", w=cw - 40)
    text(p, 40, 666, "Sized to the cover: 28 bars on Albums' tiles (152) and up, as the mini player's 300; on a "
         "smaller cover, fewer, each the largest of its group: 16 on 72, 12 on 56; under 56, only the line.",
         12, "muted", w=1200)
    text(p, 40, 688, "Black or white, as reads on the cover's foot, each with a faint halo in the other. "
         "On a Folders tile the bars take the place of its small playing mark.", 12, "muted", w=1200)


# ------------------------------------------------------------------ online lookups (R16) and lyrics (R17)
def sends_line(p, x, y, w, what):
    """The footer line every lookup dialog has: what it sends, and to whom (R16.3)."""
    icon(p, "globe", x + 8, y + 18, 14, "faint")
    text(p, x + 22, y, what, 11.5, "faint", h=36, w=w - 22)


def t04_find_cover(p):
    l07_folders_list(p)
    w, h = 960, 586
    x, y = dialog(p, w, h, "Album art · Kindling",
                  "Mara Okafor · 10 songs. Nothing in the folder or the songs; these were found online.")
    ix = x + 28
    no_art(p, ix, y + 92, 220, 12)
    text(p, ix, y + 322, "Current · none", 12, "muted", w=220)
    chip(p, ix, y + 348, "No cover", "warn", "warnSoft", ic="image")
    cx = ix + 250
    cw = x + w - 28 - cx
    text(p, cx, y + 92, "FOUND ONLINE · MUSICBRAINZ AND THE COVER ART ARCHIVE", 11, "faint", 700, w=cw)
    cands = [(149, "Kindling", "2015 · GB · CD", "1200 × 1200", True, "Best match"),
             (157, "Kindling", "2015 · US · Digital", "3000 × 3000", False, None),
             (163, "Kindling (Deluxe)", "2016 · GB · CD", "1500 × 1500", False, "12 tracks"),
             (167, "Kindling", "2015 · DE · Vinyl", "1000 × 1000", False, None)]
    tw_ = (cw - 3 * 14) / 4
    for i, (seed, name, rel, size, on, badge) in enumerate(cands):
        tx = cx + i * (tw_ + 14)
        ty = y + 116
        if on:
            rect(p, tx - 5, ty - 5, tw_ + 10, tw_ + 10, 13, None, "accent", 2)
        art(p, tx, ty, tw_, seed, 10)
        if badge:
            chip(p, tx + 8, ty + 8, badge, "#ffffff", col("#000000", 0.6), 20, size=10.5)
        radio(p, tx + tw_ - 26, ty + tw_ - 26, on)
        text(p, tx, ty + tw_ + 10, name, 13, "text", 600, w=tw_)
        text(p, tx, ty + tw_ + 30, rel, 11.5, "muted", w=tw_)
        text(p, tx, ty + tw_ + 48, size, 11.5, "faint", w=tw_, mono=True)
    dy = y + 116 + tw_ + 84
    rect(p, cx, dy, cw, 52, 10, col("accent", 0.05), "borderStrong", 1.2, dash=[5, 4])
    icon(p, "image", cx + 26, dy + 26, 18, "muted")
    text(p, cx + 46, dy, "Drop an image here, paste it, or", 12.5, "#c9cdd8", h=52)
    text(p, cx + 46 + tw("Drop an image here, paste it, or ", 12.5), dy, "Choose file…", 12.5, "accentHi", 600, h=52)
    oy = y + h - 132
    checkbox(p, ix, oy + 2, True); text(p, ix + 24, oy, "Embed in every song of the album", 12.5, "text", h=20)
    checkbox(p, ix + 300, oy + 2, True); text(p, ix + 324, oy, "Save as cover.jpg in the folder", 12.5, "text", h=20)
    checkbox(p, ix, oy + 30, True); text(p, ix + 24, oy + 28, "Shrink to 1200 × 1200 before embedding", 12.5, "text", h=20)
    fy = y + h - 62
    line(p, x, fy - 12, x + w, fy - 12, "border")
    sends_line(p, ix, fy, 520, "Sent: the album artist and title to musicbrainz.org; the release's id to coverartarchive.org")
    button(p, x + w - 28 - 150, fy, "Save cover", "primary", "check", w=150)
    button(p, x + w - 28 - 260, fy, "Cancel", "ghost", w=100)


def t05_look_up_tags(p):
    l08_folder_songs(p)
    w, h = 1040, 640
    x, y = dialog(p, w, h, "Look up tags · Tide Tables",
                  "Releases on MusicBrainz that fit the 9 songs of this album. Nothing is written until you save.")
    ix, iw = x + 28, w - 56
    text(p, ix, y + 86, "RELEASES", 11, "faint", 700)
    rels = [("Tide Tables", "Lumen Drift · 2022 · Digital · Glasswork Records · 9 tracks", "9 of 9 songs · lengths within 2 s", "ok", True),
            ("Tide Tables (Deluxe Edition)", "Lumen Drift · 2023 · Digital · Glasswork Records · 12 tracks", "9 of 12 tracks · 3 extra", "warn", False),
            ("Tide Tables", "Lumen Drift · 2022 · GB · Vinyl · 9 tracks", "9 of 9 songs · 2 in another order", "warn", False)]
    for i, (t, sub, fit, st, on) in enumerate(rels):
        ry = y + 108 + i * 48
        rect(p, ix, ry, iw, 44, 9, "accentSoft" if on else "raised", "accent" if on else "border", 1.4 if on else 1)
        radio(p, ix + 14, ry + 14, on)
        text(p, ix + 42, ry, t, 13, "text", 600, h=44, w=230)
        text(p, ix + 280, ry, sub, 12, "muted", h=44, w=420)
        chip(p, ix + iw - 16 - tw(fit, 11, 600) - 34, ry + 11, fit, st, st + "Soft", 22, ic="check" if st == "ok" else "attention", size=11)
    oy = y + 262
    radio(p, ix, oy + 2, False); text(p, ix + 24, oy, "Only fill empty tags", 12.5, "#c9cdd8", h=20)
    radio(p, ix + 190, oy + 2, True); text(p, ix + 214, oy, "Correct tags that differ", 12.5, "text", 600, h=20)
    checkbox(p, ix + 420, oy + 2, True); text(p, ix + 444, oy, "Keep my genres", 12.5, "text", h=20)
    checkbox(p, ix + 590, oy + 2, True); text(p, ix + 614, oy, "Save MusicBrainz ids", 12.5, "text", h=20)
    ty = y + 296
    rect(p, ix, ty, iw, 268, 10, "input", "border")
    cols = [("FILE", ix + 40, 200, "left"), ("#", ix + 250, 24, "right"), ("TITLE", ix + 290, 200, "left"),
            ("ARTIST", ix + 500, 160, "left"), ("YEAR", ix + 670, 60, "left"), ("LENGTH · ON RELEASE", ix + 760, 180, "left")]
    for lab, cx_, cw_, al in cols:
        text(p, cx_, ty + 4, lab, 11, "faint", 700, w=cw_, h=28, align=al)
    line(p, ix, ty + 32, ix + iw, ty + 32, "border")
    rows = [("01 - Neap Tide.flac", "1", ("Neap Tide",), ("Lumen Drift",), ("2022",), "4:31 · 4:31", False),
            ("03 - Slack Water.flac", "3", ("Slack Water",), ("Lumen Drift",), ("(empty)", "2022"), "5:02 · 5:01", True),
            ("04 - Moonpull.flac", "4", ("Moonpull",), ("lumen drift", "Lumen Drift"), ("2022",), "4:44 · 4:44", True),
            ("07 - Bore.flac", "7", ("Bore", "Tidal Bore"), ("Lumen Drift",), ("2022",), "3:49 · 3:50", True)]
    for i, (fn, n, title, artist, year, length, on) in enumerate(rows):
        ry = ty + 34 + i * 46
        if i:
            line(p, ix + 10, ry, ix + iw - 10, ry, "border")
        checkbox(p, ix + 14, ry + 15, on)
        text(p, ix + 40, ry, fn, 12.5, "text" if on else "muted", h=46, w=200)
        text(p, ix + 250, ry, n, 12.5, "muted", h=46, w=24, align="right")
        for vals, cx_, cw_ in ((title, ix + 290, 200), (artist, ix + 500, 160), (year, ix + 670, 80)):
            if len(vals) == 1:
                text(p, cx_, ry, vals[0], 12.5, "#c9cdd8", h=46, w=cw_)
            else:
                old, new = vals
                ow = text(p, cx_, ry + 4, old, 11.5, "err" if old != "(empty)" else "faint", h=18, w=cw_)
                if old != "(empty)":
                    line(p, cx_, ry + 13.5, cx_ + ow, ry + 13.5, "err", 1.2)
                text(p, cx_, ry + 22, new, 13, "ok", 600, h=20, w=cw_)
        text(p, ix + 760, ry, length, 12, "faint", h=46, w=130, mono=True)
    text(p, ix + 40, ty + 34 + 4 * 46 + 12, "+ 5 more songs, unchanged", 12, "faint", h=24)
    fy = y + h - 62
    line(p, x, fy - 12, x + w, fy - 12, "border")
    sends_line(p, ix, fy, 420, "Sent: the album artist and title to musicbrainz.org")
    text(p, ix + 440, fy, "3 files · 3 changes · Undo puts them back", 12.5, "muted", h=36)
    button(p, x + w - 28 - 150, fy, "Save 3 files", "primary", "check", w=150)
    button(p, x + w - 28 - 260, fy, "Cancel", "ghost", w=100)


LYRICS = [  # made up for the mockup; "Signal Fires" by Lumen Drift isn't a real song
    ("1:05", "Lanterns on the water line", -2),
    ("1:11", "counting ships that never came", -2),
    ("1:18", "every harbour keeps a light", -1),
    ("1:24", "every light a different name", -1),
    ("1:31", "We were signal fires, burning on the shore", 0),
    ("1:38", "calling out to no one, calling out for more", 1),
    ("1:45", "and the tide came in to take the words away", 1),
    ("1:52", "still I kept the embers for another day", 1),
    ("2:04", "Salt across the windows", 2),
    ("2:10", "static on the line", 2),
    ("2:16", "every wave a question", 2),
]


def n04_now_lyrics(p):
    window(p)
    g = QRadialGradient(270, 300, 760)
    g.setColorAt(0, col("#0f3b57", 0.85)); g.setColorAt(0.6, col("#2b2450", 0.35)); g.setColorAt(1, col("bg", 0))
    rect(p, 0, 0, W, H - BAR_H, 0, g)
    window_buttons(p)
    np_top(p, None, lyrics=True)
    cx, cy, sz = 80, 82, 340
    shadow(p, cx, cy, sz, sz, 16, 30)
    art(p, cx, cy, sz, 11, 16)
    cover_spectrum(p, cx, cy, sz, 0.38)
    text(p, cx, cy + sz + 22, "NOW PLAYING · TRACK 4 OF 10", 11, "#b9e6f2", 700)
    text(p, cx, cy + sz + 40, "Signal Fires", 30, "text", 800, w=sz)
    text(p, cx, cy + sz + 84, "Lumen Drift", 17, "text", 600, w=sz)
    text(p, cx, cy + sz + 110, "Glass Harbor · 2019 · Electronic", 13, "muted", w=sz)
    stars(p, cx, cy + sz + 150, 5, r=7, gap=19)
    qx, qy = 480, 82
    qw, qh = W - qx - 40, H - BAR_H - qy - 22
    rect(p, qx, qy, qw, qh, 16, col("surface", 0.55), "border")
    ix, iw = qx + 32, qw - 64
    text(p, ix, qy + 18, "Lyrics", 18, "text", 700)
    chip(p, ix, qy + 46, "Timed · from 04 - Signal Fires.lrc", "muted", "raised", 22, ic="check", size=11)
    bx = qx + qw - 24
    bx -= button(p, bx - 96, qy + 22, "Edit…", "ghost", w=96, h=32, size=12.5) + 8
    button(p, bx - 140, qy + 22, "Find online…", "quiet", "globe", w=140, h=32, size=12.5)
    p.save()
    p.setClipRect(QRectF(qx, qy + 86, qw, qh - 96))
    y = qy + 104
    for t, words, rel in LYRICS:
        if rel == 0:
            y += 8
            text(p, ix, y, words, 27, "text", 800, w=iw, h=40)
            y += 52
            continue
        if words.startswith("Salt"):
            y += 16
        hover = words.startswith("and the tide")
        if hover:
            rect(p, ix - 12, y - 2, iw + 24, 34, 8, col("hover", 0.8))
            text(p, ix + iw - 50, y, t, 11.5, "accentHi", 600, w=46, h=30, align="right", mono=True)
        colr = "faint" if rel < 0 else ("#c9cdd8" if rel == 1 else "muted")
        text(p, ix, y, words, 19, colr, 600 if rel == 1 else 500, w=iw - 60, h=30)
        y += 38
    p.restore()
    fade = grad(0, qy + qh - 70, 0, qy + qh - 2, [(0, col("#14171e", 0.0)), (1, col("#14171e", 0.95))])
    rect(p, qx + 1, qy + qh - 70, qw - 2, 68, 15, fade)
    nowbar(p, np_open=True)


# ------------------------------------------------------------------ the equalizer (R19), Needs attention (R2.8), encodings (R4.10)
EQ_BANDS = ("31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
EQ_CAR = (4.0, 3.5, 1.5, 0.0, -1.0, 0.0, 1.0, 2.0, 2.5, 2.0)
# The built-in Electronic preset, parametric (R19.3): type, frequency, gain, Q
EQ_PARAM = (("Low shelf", 80, 5.0, 0.7), ("Bell", 250, -1.5, 1.0), ("Bell", 1200, -1.0, 1.4),
            ("Bell", 4000, 2.5, 1.2), ("High shelf", 9000, 3.5, 0.7))


def biquad_db(kind, f0, gain, q, f, fs=48000.0):
    """The band's response in dB at f (the Audio EQ Cookbook's biquads, as A4.4 builds them)."""
    a = 10 ** (gain / 40)
    w0 = 2 * math.pi * f0 / fs
    cw, sw = math.cos(w0), math.sin(w0)
    al = sw / (2 * q)
    if kind == "Bell":
        b, aa = (1 + al * a, -2 * cw, 1 - al * a), (1 + al / a, -2 * cw, 1 - al / a)
    elif kind in ("Low shelf", "High shelf"):
        sa = 2 * math.sqrt(a) * al
        s = 1 if kind == "Low shelf" else -1
        b = (a * ((a + 1) - s * (a - 1) * cw + sa), s * 2 * a * ((a - 1) - s * (a + 1) * cw),
             a * ((a + 1) - s * (a - 1) * cw - sa))
        aa = ((a + 1) + s * (a - 1) * cw + sa, -s * 2 * ((a - 1) + s * (a + 1) * cw), (a + 1) + s * (a - 1) * cw - sa)
    w = 2 * math.pi * f / fs
    z1, z2 = complex(math.cos(-w), math.sin(-w)), complex(math.cos(-2 * w), math.sin(-2 * w))
    h = (b[0] + b[1] * z1 + b[2] * z2) / (aa[0] + aa[1] * z1 + aa[2] * z2)
    return 20 * math.log10(max(abs(h), 1e-9))


def seg_ctl(p, x, y, opts, on, h=34):
    sw = sum(tw(o, 12, 600) + 24 for o in opts) + 6
    rect(p, x, y, sw, h, 9, "input", "border")
    xx = x + 3
    for i, o in enumerate(opts):
        ow = tw(o, 12, 600) + 24
        if i == on:
            rect(p, xx, y + 3, ow, h - 6, 7, "hover")
        text(p, xx, y + 3, o, 12, "text" if i == on else "muted", 600, w=ow, h=h - 6, align="center")
        xx += ow
    return sw


def eq_panel(p, pw, ph, preset, note, note_fg, kind, actions):
    """The Equalizer panel's frame, preset row and Choose by genre (R19.2, R19.4); returns its box."""
    n01_now_waveform(p)
    rect(p, 0, 0, W, H - BAR_H, 0, col("scrim", 0.45))
    np_top(p, "Waveform", eq=True)
    px, py = (W - pw) / 2, 56
    shadow(p, px, py, pw, ph, 16, 28)
    rect(p, px, py, pw, ph, 16, "surface", "borderStrong")
    ix = px + 28
    text(p, ix, py + 20, "Equalizer", 18, "text", 700)
    toggle(p, ix + 112, py + 24, True)
    icon(p, "close", px + pw - 28, py + 33, 14, "muted")
    rect(p, ix, py + 62, 262, 34, 10, "input", "border")
    icon(p, "eq", ix + 20, py + 79, 15, "accentHi")
    text(p, ix + 38, py + 62, preset, 13, "text", 600, h=34)
    chip(p, ix + 38 + tw(preset, 13, 600) + 8, py + 68, note, note_fg, "accentSoft", 22, size=10.5)
    icon(p, "chev_down", ix + 246, py + 79, 14, "muted")
    seg_ctl(p, ix + 274, py + 62, ["Parametric", "Graphic"], kind)
    bx = px + pw - 28
    for lab, w in reversed(actions):
        bx -= w
        button(p, bx, py + 62, lab, "ghost", w=w, h=34, size=12.5)
        bx -= 6
    fy = py + ph - 56
    line(p, px, fy - 10, px + pw, fy - 10, "border")
    toggle(p, ix, fy + 8, True)
    text(p, ix + 46, fy, "Choose by genre", 13, "text", 600, h=36)
    return px, py, ix, fy


def n05_equalizer(p):
    pw, ph = 820, 568
    px, py, ix, fy = eq_panel(p, pw, ph, "Electronic", "chosen by genre", "accentHi", 0,
                              [("Duplicate", 96), ("Import…", 88), ("Export…", 88)])
    text(p, ix + 46 + tw("Choose by genre", 13, 600) + 12, fy, "Signal Fires is Electronic, so it plays with Electronic",
         12, "muted", h=36, w=380)
    button(p, px + pw - 28 - 120, fy, "Genres…", "ghost", "genre", w=120, h=34, size=12.5)
    # the graph: 20 Hz to 20 kHz across, −12 to +12 dB up
    gx, gy, gw, gh = ix + 40, py + 112, pw - 56 - 40, 200
    rect(p, gx, gy, gw, gh, 10, "input", "border")
    def xf(f):
        return gx + 10 + (math.log10(f) - math.log10(20)) / 3 * (gw - 20)
    def yd(db):
        return gy + gh / 2 - db / 12 * (gh / 2 - 12)
    for db in (12, 6, 0, -6, -12):
        line(p, gx + 1, yd(db), gx + gw - 1, yd(db), "borderStrong" if db == 0 else "border")
        lab = ("+" if db > 0 else "−" if db < 0 else "") + str(abs(db))
        text(p, ix - 6, yd(db) - 9, lab, 10.5, "faint", w=40, h=18, align="right", mono=True)
    for f, lab in ((20, "20 Hz"), (50, "50"), (100, "100"), (200, "200"), (500, "500"), (1000, "1k"), (2000, "2k"),
                   (5000, "5k"), (10000, "10k"), (20000, "20k")):
        if 20 < f < 20000:
            line(p, xf(f), gy + 1, xf(f), gy + gh - 1, "border")
        text(p, xf(f) - 24, gy + gh + 4, lab, 10.5, "faint", w=48, align="center", mono=True)
    fs = [20 * 1000 ** (i / 240) for i in range(241)]
    # the selected band's own shape, then the sum of all of them
    sel = 3
    kind, f0, g0, q0 = EQ_PARAM[sel]
    own = QPainterPath(QPointF(xf(fs[0]), yd(biquad_db(kind, f0, g0, q0, fs[0]))))
    for f in fs[1:]:
        own.lineTo(xf(f), yd(biquad_db(kind, f0, g0, q0, f)))
    p.setPen(QPen(col("accentHi", 0.55), 1.3, Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawPath(own)
    pts = [QPointF(xf(f), yd(sum(biquad_db(k, a, g, q, f) for k, a, g, q in EQ_PARAM))) for f in fs]
    path_ = QPainterPath(pts[0])
    for pt in pts[1:]:
        path_.lineTo(pt)
    fill = QPainterPath(path_); fill.lineTo(xf(fs[-1]), yd(0)); fill.lineTo(xf(fs[0]), yd(0)); fill.closeSubpath()
    p.setPen(Qt.NoPen); p.setBrush(col("accent", 0.12)); p.drawPath(fill)
    p.setPen(QPen(grad(gx, 0, gx + gw, 0, [(0, "cyan"), (0.5, "accent"), (1, "pink")]), 2.4)); p.setBrush(Qt.NoBrush)
    p.drawPath(path_)
    for i, (k, f, g, q) in enumerate(EQ_PARAM):
        hx, hy = xf(f), yd(biquad_db(k, f, g, q, f))   # on the band's own curve: a shelf's is at half its gain
        on = i == sel
        if on:
            rect(p, hx - 15, hy - 15, 30, 30, 15, col("accent", 0.25))
        rect(p, hx - 10, hy - 10, 20, 20, 10, "accent" if on else "surface", "accentHi" if on else "text", 1.6)
        text(p, hx - 10, hy - 10, str(i + 1), 11, "#ffffff" if on else "text", 700, w=20, h=20, align="center")
    # the selected band, in four columns (R19.2): its handle and Delete; its type; frequency and preamp; gain and Q
    y0 = gy + gh + 34
    sh = 5 * 26 + 6
    rect(p, gx, y0, 32, 32, 16, "accent", "accentHi", 1.6)
    text(p, gx, y0, "4", 13, "#ffffff", 700, w=32, h=32, align="center")
    rect(p, gx, y0 + sh - 32, 32, 32, 8, "surface", "borderStrong")
    icon(p, "trash", gx + 16, y0 + sh - 16, 15, "muted")
    sx, sw_ = gx + 48, 120
    rect(p, sx, y0, sw_, sh, 9, "input", "border")
    for i, o in enumerate(("Bell", "Low shelf", "High shelf", "Low cut", "High cut")):
        oy = y0 + 3 + i * 26
        if i == 0:
            rect(p, sx + 3, oy, sw_ - 6, 26, 7, "hover")
        text(p, sx + 14, oy, o, 12, "text" if i == 0 else "muted", 600, h=26)
    c3 = sx + sw_ + 28
    cw = (px + pw - 28 - c3 - 28) / 2
    def hslider(x, y, label, frac, zero, value):
        text(p, x, y, label, 12, "muted", 600, h=28)
        rect(p, x + cw - 80, y, 80, 28, 7, "input", "border")
        text(p, x + cw - 80, y, value, 12, "text", w=80, h=28, align="center", mono=True)
        tx0, tx1 = x + 8, x + cw - 8
        ty = y + 46
        rect(p, tx0, ty - 2, tx1 - tx0, 4, 2, "borderStrong")
        a, b = sorted((tx0 + zero * (tx1 - tx0), tx0 + frac * (tx1 - tx0)))
        rect(p, a, ty - 2, max(2, b - a), 4, 2, "accent")
        if 0 < zero < 1:
            line(p, tx0 + zero * (tx1 - tx0), ty - 8, tx0 + zero * (tx1 - tx0), ty + 8, "borderStrong")
        rect(p, tx0 + frac * (tx1 - tx0) - 8, ty - 8, 16, 16, 8, "text")
    hslider(c3, y0, "Frequency", math.log10(4000 / 20) / 3, 0, "4.00 kHz")
    hslider(c3, y0 + 74, "Preamp", (12 - 5) / 24, 0.5, "−5.0 dB")
    c4 = c3 + cw + 28
    hslider(c4, y0, "Gain", (2.5 + 12) / 24, 0.5, "+2.5 dB")
    hslider(c4, y0 + 74, "Q", math.log10(1.2 / 0.1) / 2, 0, "1.20")


def n06_equalizer_graphic(p):
    pw, ph = 820, 476
    px, py, ix, fy = eq_panel(p, pw, ph, "Car", "for this song", "accentHi", 1,
                              [("Update", 80), ("Rename…", 92), ("Delete", 76)])
    text(p, ix + 46 + tw("Choose by genre", 13, 600) + 12, fy,
         "Car was chosen for this song; the next song takes its genre's preset", 12, "muted", h=36, w=420)
    button(p, px + pw - 28 - 120, fy, "Genres…", "ghost", "genre", w=120, h=34, size=12.5)
    # the sliders: preamp, then ten bands, the curve across them
    top, bot = py + 146, py + 338
    mid = (top + bot) / 2
    def yv(db):
        return mid - db / 12 * (bot - top) / 2
    for db, lab in ((12, "+12"), (0, "0 dB"), (-12, "−12")):
        text(p, ix - 4, yv(db) - 9, lab, 10.5, "faint", w=40, h=18, mono=True)
    line(p, ix + 92, top - 10, ix + 92, bot + 34, "border")
    def slider(x, db, lab, val, hi=False):
        rect(p, x - 2, top, 4, bot - top, 2, "borderStrong")
        y0, y1 = sorted((yv(0), yv(db)))
        rect(p, x - 2, y0, 4, max(2, y1 - y0), 2, "accent")
        rect(p, x - 9, yv(db) - 9, 18, 18, 9, "text", "accentHi" if hi else None, 2)
        text(p, x - 30, bot + 12, lab, 11.5, "muted", 600, w=60, align="center")
        text(p, x - 30, top - 30, val, 11, "accentHi" if hi else "faint", 600, w=60, align="center", mono=True)
    slider(ix + 60, -2.0, "Preamp", "−2.0")
    xs = [ix + 132 + i * ((pw - 56 - 150) / 9) for i in range(10)]
    pts = [QPointF(x, yv(v)) for x, v in zip(xs, EQ_CAR)]
    path_ = QPainterPath(pts[0])
    for a, b in zip(pts, pts[1:]):
        mx = (a.x() + b.x()) / 2
        path_.cubicTo(QPointF(mx, a.y()), QPointF(mx, b.y()), b)
    fill = QPainterPath(path_); fill.lineTo(xs[-1], yv(0)); fill.lineTo(xs[0], yv(0)); fill.closeSubpath()
    p.setPen(Qt.NoPen); p.setBrush(col("accent", 0.10)); p.drawPath(fill)
    for x, v, lab in zip(xs, EQ_CAR, EQ_BANDS):
        slider(x, v, lab, f"{v:+.1f}".replace("-", "−"), hi=lab == "8k")
    p.setPen(QPen(grad(xs[0], 0, xs[-1], 0, [(0, "cyan"), (0.5, "accent"), (1, "pink")]), 2.4)); p.setBrush(Qt.NoBrush)
    p.drawPath(path_)
    text(p, xs[0] - 30, bot + 28, "Hz", 10.5, "faint", w=60, align="center")
    # the preamp plus Car's largest boost (+4.7 dB) passes full scale, so the level is held down (R19.1)
    text(p, ix, bot + 52, "−2.7 dB more, to keep from clipping", 11.5, "muted", w=pw - 56)


ATTENTION_CHIPS = ("All", "Copies", "Names", "Paths", "Encoding", "Unreadable", "Extensions", "Unnamed", "Albums")
COLS = (44, 232, 372)   # a song's row: its title, artist and third column, from the card's left (L09)


def chip_label(name, n):
    """A filter's label (#155 item 4): its word and its count, the word alone at 0."""
    return f"{name} ({n:,})" if n else name


def attention_filters(p, x0, y, w, counts, chosen, songs, chips=ATTENTION_CHIPS):
    """Needs attention's filters (#155 item 4): each its word and how many problems it lists, then,
    after a separator, Suggestions and Ignored; on one line that scrolls sideways, as Albums' genre
    chips do (#156's walk thru), cut short of the count with the rest out of view; at the bar's
    right end the songs the chosen filter covers; `chips`, the kinds', Sync after Albums while the
    library is paired (R2.8, R20.23). Returns where the list starts."""
    sw = tw(songs, 12.5)
    text(p, x0 + w - sw - 2, y, songs, 12.5, "muted", w=sw + 4, h=28, align="right")
    right = x0 + w - sw - 20   # the chips' row ends short of the count
    names = list(chips) + ["|", "Suggestions", "Ignored"]

    def chip_w(name):
        return 14 if name == "|" else tw(chip_label(name, counts.get(name, 0)), 12, 600 if name == chosen else 500) + 26

    end = x0 + sum(chip_w(n) for n in names[:names.index(chosen) + 1])   # the chosen chip's end, and its gap
    p.save()
    p.setClipRect(QRectF(x0, y - 2, right - x0, 32), Qt.IntersectClip)
    cx = x0 - max(0, end - right + 24)   # scrolled sideways as far as the chosen chip needs to be in view
    for name in names:
        if name == "|":   # the separator before Suggestions and Ignored
            line(p, cx + 2, y + 5, cx + 2, y + 23, "borderStrong")
            cx += 14
            continue
        lab = chip_label(name, counts.get(name, 0))
        on = name == chosen
        cx += chip(p, cx, y, lab, "text" if on else "muted", "accentSoft" if on else "surface", 28,
                   border=None if on else "border", size=12, weight=600 if on else 500) + 8
    p.restore()
    return y + 44


def link_text(p, x, y, s, size, hovered, w=2000, h=30, weight=400):
    """A link (#155 item 1, as L30's): in the accent at rest, underlined under the pointer; returns
    its width."""
    fw = text(p, x, y, s, size, "accentHi", weight, w=w, h=h, middle=True)
    if hovered:
        line(p, x, y + h / 2 + size * 0.62, x + fw, y + h / 2 + size * 0.62, "accentHi", 1.1)
    return fw


def values_cell(p, x, y, w, values, cover=None):
    """An album's song's own values for the fields its album differs in (#155 item 8), in field
    order, a small thumbnail first when the cover differs; a value most of the album doesn't share
    in amber (a cover, an amber ring)."""
    if cover:
        seed, odd = cover
        art(p, x, y + 5, 20, seed, 4)
        if odd:
            rect(p, x - 1.5, y + 3.5, 23, 23, 5, None, "warn", 1.5)
        x += 28
    for i, (v, odd) in enumerate(values):
        if i:
            x += text(p, x, y, " · ", 12.5, "faint", h=30)
        x += text(p, x, y, v, 12.5, "warn" if odd else "#c9cdd8", 600 if odd else 400, h=30)


CANT_PLAY = ("Couldn't be read", "Wrong extension")   # headings whose files don't play (#156's walk thru)


def attention_group(p, x0, y, cw, k, g, st, at):
    """One heading of Needs attention and its songs; returns its height. `g`: tone, its name, its
    line (segments, ("Tide Tables", True) a link), its buttons (FIXES' icons, Ignore last), its rows
    (title, artist, third column, its kind: album, folder, values or path, selected) and "…and N
    more"; `st`, what is under the pointer and the current row; `at`, where things are drawn."""
    tone, head, words, icons, rows, more = g[:6]
    cols = g[6] if len(g) > 6 else COLS
    gh = 44 + 32 * len(rows) + (28 if more else 0) + 8
    rect(p, x0, y, cw, gh, 12, "surface", "border")
    icon(p, "attention", x0 + 22, y + 22, 15, tone, 1.8)
    tx = x0 + 40 + text(p, x0 + 40, y + 8, head, 14, "text", 700, h=28) + 10
    tx += text(p, tx, y + 8, "·", 12.5, "muted", h=28) + 4
    for seg, is_link in words:
        if is_link:
            hov = st.get("hover") == ("link", k)
            fw = link_text(p, tx, y + 8, seg, 12.5, hov, h=28)
            at[("link", k)] = (tx + fw * 0.55, y + 22)
            tx += fw
        else:
            tx += text(p, tx, y + 8, seg, 12.5, "muted", h=28)
    bx = x0 + cw - 12 - 34 * len(icons) - 8 * (len(icons) - 1)
    for ic in icons:   # the fixes, icon-only (#155 item 5: their tooltips say what they do), Ignore last
        icon_button(p, bx, y + 7, ic, hover=st.get("hover") == ("icon", k, ic))
        at[("icon", k, ic)] = (bx + 17, y + 22)
        bx += 42
    ry = y + 44
    for i, (title, artist, where, kind, on) in enumerate(rows):
        hov = st.get("hover") == ("row", k, i)
        if on:
            rect(p, x0 + 6, ry, cw - 12, 30, 7, "sel")
        elif hov:
            rect(p, x0 + 6, ry, cw - 12, 30, 7, "hover")
        line(p, x0 + 12, ry - 0.5, x0 + cw - 12, ry - 0.5, "border")
        checkbox(p, x0 + 16, ry + 7, on)
        text(p, x0 + cols[0], ry, title, 13, "text", 500 if on else 400, w=cols[1] - cols[0] - 8, h=30)
        warn_line = kind == "folder" and isinstance(artist, tuple)
        if warn_line:   # a line in amber in the artist's place: why the file is left alone
            text(p, x0 + cols[1], ry, artist[0], 12.5, "warn", w=cols[2] - cols[1] - 10, h=30)
        else:
            text(p, x0 + cols[1], ry, artist or "—", 12.5, "#c9cdd8" if artist else "faint", w=cols[2] - cols[1] - 10,
                 h=30)
        wx, ww = x0 + cols[2], cw - cols[2] - 52
        if kind == "folder":   # a link to the file in Folders (#155 item 1)
            fw = link_text(p, wx, ry, where, 12.5, hov, w=ww)
            at[("row", k, i)] = (wx + fw * 0.55, ry + 16)
        elif kind == "values":
            values_cell(p, wx, ry, ww, *where)
        elif kind == "path":   # the tag's value, then the path's (#155 item 8)
            tw_ = text(p, wx, ry, where[0], 12.5, "#c9cdd8", h=30)
            icon(p, "move", wx + tw_ + 15, ry + 15, 13, "muted", 1.6)
            tw_ += 30
            text(p, wx + tw_, ry, where[1], 12.5, "#c9cdd8", h=30)
        else:
            text(p, wx, ry, where, 12.5, "muted", w=ww, h=30)
        if hov or st.get("current") == (k, i):   # ▶ under the pointer or on the current row (#155 item 7)
            if head in CANT_PLAY:   # a file that can't play: its ▶ faded, its tooltip says why (#156's walk thru)
                round_icon(p, x0 + cw - 30, ry + 15, "play", color=col("accentHi", 0.4))
            else:
                round_icon(p, x0 + cw - 30, ry + 15, "play", hover=hov, color="accentHi")
            at[("play", k, i)] = (x0 + cw - 30, ry + 15)
        ry += 32
    if more:
        text(p, x0 + 44, ry, more, 12.5, "accentHi", 600, h=26)
    return gh


def attention_page(p, counts, chosen, songs, groups, badge, panel=True, st=None, top=0):
    """Needs attention as #152 drew it and #155 changes it: the title alone in the header, the
    filters with their counts and the songs the chosen one covers, the problems as headings with
    their songs; the list from `top` (scrolled). Returns where things are drawn."""
    st = st or {}
    window(p)
    sidebar(p, "Needs attention", attention=badge)
    x1 = W - PANEL_W if panel else W
    header(p, "Needs attention", None, x1=x1, toggles=False, sort=None, search="Search", search_w=32)
    if not panel:
        window_buttons(p)
    x0 = SIDE_W + 28
    cw = x1 - x0 - 28
    y = attention_filters(p, x0, 72, cw, counts, chosen, songs) - top
    at = {"x0": x0, "cw": cw}
    p.save()
    p.setClipRect(QRectF(SIDE_W, y + top - 4, x1 - SIDE_W, H - BAR_H - y - top + 4), Qt.IntersectClip)
    for k, g in enumerate(groups):
        y += attention_group(p, x0, y, cw, k, g, st, at) + 10
    p.restore()
    return at


def tip_under(p, at, words, right=W - 12, dx=-20):
    """The pointer at `at` and its tooltip under it, kept inside `right`."""
    x, y = at
    tooltip(p, min(x + dx, right - tw(words, 12) - 24), y + 22, words)
    pointer(p, x + 5, y + 5)


INCOMING = "_Incoming/Tide Tables (2019 rip)"
L09_COUNTS = {"All": 14, "Copies": 1, "Names": 1, "Paths": 2, "Unreadable": 1, "Extensions": 3, "Albums": 6,
              "Suggestions": 31, "Ignored": 4}   # 1 + 1 + 2 + 1 + 3 + 6 = 14; Encoding and Unnamed at 0
L09_GROUPS = [
    # tone, the problem, its line, its buttons (FIXES), its songs (title, artist, third column, its kind,
    # selected), and "…and N more"
    ("warn", "Artist spelled 2 ways", [("415 songs", False)], ("merge", "ear_off"),
     [("Neap Tide", "Lumen Drift", "Tide Tables", "album", False),
      ("Moonpull", "Lumen drift", "Tide Tables", "album", False)], "…and 413 more"),
    ("warn", "Same song more than once", [("Signal Fires · 3 files", False)], ("wrench", "ear_off"),
     [("Signal Fires", "Lumen Drift", "Lumen Drift/Tide Tables", "folder", False),
      ("Signal Fires", "Lumen Drift", INCOMING, "folder", True),
      ("Signal Fires", "Lumen Drift", "Old rips/Lumen Drift", "folder", False)], None),
    ("warn", "Tags differ from the path", [("2 songs", False)], ("wand", "ear_off"),
     [("Signal Fires", "Lumen Drift", ("2012", "2021"), "path", True),
      ("Ebb", "Lumen Drift", ("2012", "2021"), "path", True)], None),
    ("err", "Couldn't be read", [("1 file", False)], ("refresh", "ear_off"),
     [("03 - Slack Water.mp3", "", INCOMING, "folder", False)], None),
]


def l09_needs_attention(p, tip=True):
    """Needs attention as #152 decides it and #155 changes it: the header the title alone; the
    filters with their counts, Extensions among them, and the songs the chosen one covers at the
    bar's right end; the copies' folders links; two songs selected (Signal Fires under both its
    problems), the selection bar, and the Problems panel on the song last clicked, its row the
    current one with its ▶; the pointer on Merge…, its tooltip saying what it does (`tip`). Inset,
    a copy's row under the pointer: its folder underlined, its ▶."""
    at = attention_page(p, L09_COUNTS, "All", "427 songs", L09_GROUPS, "14", st={"current": (1, 1)})
    x0, cw = at["x0"], at["cw"]
    selection_bar(p, x0 + cw / 2, H - BAR_H - 58, "2 songs", [("Play", "play"), ("Infer…", "wand"), ("Edit tags", "genre")])
    problems_panel(p)
    nowbar(p)
    # inset, in the panel's empty foot: the pointer on a copy's folder instead (one pointer can't be on both)
    attention_inset(p, W - PANEL_W + 14, H - BAR_H - 70, PANEL_W - 28)
    if tip:   # the pointer on Merge…: what it does (#155 item 5)
        tip_under(p, at[("icon", 0, "merge")], "Choose the spelling you want for all 415 songs",
                  right=W - PANEL_W - 8)   # kept off the panel's card


def attention_inset(p, x, y, w):
    """A copy's row under the pointer, drawn apart: its folder underlined, its ▶."""
    h = 62
    rect(p, x, y, w, h, 10, "bg", "accent", 1.2, dash=[4, 3])
    text(p, x + 12, y + 3, "INSTEAD, UNDER THE POINTER: A COPY'S ROW", 10, "faint", 700, h=20)
    ry = y + 25
    rect(p, x + 6, ry, w - 12, 30, 7, "hover")
    text(p, x + 16, ry, "Signal Fires", 13, "text", w=90, h=30)
    fx = x + 112
    fw = link_text(p, fx, ry, "Old rips/Lumen Drift", 12.5, True, w=w - 112 - 52)
    round_icon(p, x + w - 30, ry + 15, "play", color="accentHi")
    pointer(p, fx + fw * 0.55, ry + 16)


L36_COUNTS = {"All": 5, "Paths": 2, "Unreadable": 1, "Albums": 2, "Suggestions": 31, "Ignored": 4}
L36_GROUPS = [
    ("warn", "Tags differ from the path", [("2 songs", False)], ("wand", "ear_off"),
     [("Signal Fires", "Lumen Drift", ("2012", "2021"), "path", False),
      ("Ebb", "Lumen Drift", ("2012", "2021"), "path", False)], None),
    ("warn", "Album's songs differ in year, genre", [("Tide Tables", True), (" · 9 songs", False)],
     ("genre", "globe", "ear_off"),
     [("Neap Tide", "Lumen Drift", ([("2022", False), ("Electronic", False)],), "values", False),
      ("Spring Tide", "Lumen Drift", ([("2022", False), ("Electronic", False)],), "values", False),
      ("Signal Fires", "Lumen Drift", ([("2019", True), ("Ambient", True)],), "values", False),
      ("Ebb", "Lumen Drift", ([("2022", False), ("Ambient", True)],), "values", False)], "…and 5 more"),
    ("warn", "Album's songs differ in year, cover", [("Glass Harbor", True), (" · 10 songs", False)],
     ("genre", "globe", "image", "ear_off"),
     [("Tidewater", "Lumen Drift", ([("2019", False)], (11, False)), "values", False),
      ("Glass Harbor", "Lumen Drift", ([("2019", False)], (11, False)), "values", False),
      ("Small Hours", "Lumen Drift", ([("2018", True)], (211, True)), "values", False)], "…and 7 more"),
    ("err", "Couldn't be read", [("1 file", False)], ("refresh", "ear_off"),
     [("03 - Slack Water.mp3", "", INCOMING, "folder", True)], None),
]


def l36_attention_values(p):
    """Needs attention, All chosen, in a library whose problems are a path's, two albums' and a file
    that couldn't be read (#155 item 8): under Tags differ from the path the tag's value and the
    path's; under an album's heading each song's own values for the fields the album differs in, a
    value most of the album doesn't share in amber, a thumbnail first when the cover differs; the
    album's name in its heading a link, under the pointer with its tooltip; the file that couldn't be
    read selected, the current row, its ▶ faded as it doesn't play (#156's walk thru)."""
    at = attention_page(p, L36_COUNTS, "All", "22 songs", L36_GROUPS, "5", panel=False, st={
        "hover": ("link", 1), "current": (3, 0)}, top=30)   # scrolled a little: the last row in view
    nowbar(p)
    tip_under(p, at[("link", 1)], "Go to this album")


L37_COUNTS = {"All": 23, "Copies": 1, "Names": 1, "Paths": 2, "Unreadable": 1, "Extensions": 12, "Albums": 6,
              "Suggestions": 31, "Ignored": 4}   # 1 + 1 + 2 + 1 + 12 + 6 = 23
EXT_COLS = (44, 206, 410)   # a wrong extension's row: the file, its line, its folder
L37_GROUPS = [
    ("warn", "Wrong extension", [("12 files", False)], ("rename", "ear_off"),
     [("01 - Spore Theory.m4a", "A FLAC file named .m4a", "Orbital Fern/Spore Theory", "folder", False),
      ("02 - Breakwater.mp3", "An M4A file named .mp3", "Hollow Coast/Breakwater", "folder", False),
      ("04 - Velvet Hours.mp3", "An M4A file named .mp3", "Juniper Sixes/Velvet Hours", "folder", False),
      ("06 - Afterlight.m4a", "A FLAC file named .m4a", "Ghost Meridian/Afterlight", "folder", False),
      ("Low Orbit (demo).mp3", "An M4A file named .mp3", "_Incoming/Singles", "folder", False),
      ("Signal Fires.mp3", "An M4A file named .mp3", "_Incoming/Singles", "folder", True),
      ("Signal Fires.mp3", ("Signal Fires.m4a already exists",), "Old rips/Lumen Drift", "folder", False)],
     "…and 5 more", EXT_COLS),
]


def l37_attention_extensions(p):
    """Needs attention with Extensions chosen (#155 item 6): Wrong extension, its files each with
    what it is and is named, one left alone as its name is taken, their folders links; Rename,
    icon-only, under the pointer with its tooltip, and Ignore; the Problems panel on one of them."""
    at = attention_page(p, L37_COUNTS, "Extensions", "12 songs", L37_GROUPS, "23", st={"current": (0, 5)})
    px, pw = problems_frame(p, "Signal Fires", "Lumen Drift · Signal Fires.mp3", seed=11)
    problem_card(p, px, 160, pw, "Wrong extension", body="An M4A file named .mp3", icons=("rename", "ear_off"))
    window_buttons(p)
    nowbar(p)
    tip_under(p, at[("icon", 0, "rename")], "Rename 12 files to the correct extension for their format",
              right=W - PANEL_W - 8)   # kept off the panel's card


def folder_dot_view(q):
    """Folders at the root in Small images, the problem marks on its folders' dots: amber, red where
    a file beneath couldn't be read; the pointer on _Incoming's, its tooltip counting what is beneath."""
    window(q)
    sidebar(q, "Folders", attention="14")
    header(q, "Your music folders", "42 folders · 1,412 songs", search="Search folders", search_w=170,
           modes=FOLDER_MODES, mode=1, sort="Name")
    window_buttons(q)
    x0, y0 = SIDE_W + 32, 80
    folder_grid(q, FOLDERS, x0, y0, playing="Lumen Drift")
    nowbar(q)
    cols, card, _h, across, _down = grid(W - SIDE_W, "small")
    i = [f[0] for f in FOLDERS].index("_Incoming")
    dx, dy = x0 + (i % cols) * across + card - 13, y0 + (i // cols) * _down + 13
    words = "3 songs with copies · 2 whose tags differ from the path · 1 file couldn't be read"
    tooltip(q, min(dx - 20, W - 12 - tw(words, 12) - 24), dy + 18, words)
    pointer(q, dx + 1, dy + 1)


MARKED_SONGS = [  # title, artist, album, time, mark (#152): "warn", "err" or None
    (t, "Lumen Drift", "Glass Harbor", length, "warn" if t == "Signal Fires" else None)
    for t, length in zip(GLASS, GLASS_LEN)]
MARKED_SONGS[6] = ("07 - Lowlight.mp3", "", "", "—", "err")   # a file that couldn't be read: no tags


def songs_marks_view(q):
    """Songs in List with its narrow mark column: one song's amber mark, one file's red; the pointer
    on the amber mark, its tooltip listing the song's problems."""
    window(q)
    sidebar(q, "Songs", attention="14")
    header(q, "Songs", "1,412 songs", sort="Artist", search="Search the library")
    x0 = SIDE_W + 20
    wt = W - x0 - 16
    cols = [("", x0 + 6, 16, "left"), ("", x0 + 30, 20, "left"), ("TITLE", x0 + 60, 150, "left"),
            ("ARTIST", x0 + 216, 120, "left"), ("ALBUM", x0 + 342, 130, "left"), ("TIME", x0 + 478, 40, "right")]
    ty = 70
    table_header(q, x0, ty, cols, wt)
    checkbox(q, x0 + 6, ty + 8, False)
    icon(q, "attention", x0 + 40, ty + 16, 12, "faint", 1.6)   # the mark column's head
    tip = None
    for i, (title, artist, album, length, mark) in enumerate(MARKED_SONGS):
        y = ty + 34 + i * 36
        checkbox(q, x0 + 6, y + 10, False)
        if mark:
            icon(q, "attention", x0 + 40, y + 18, 14, mark, 1.8)
            if mark == "warn":
                tip = (x0 + 40, y + 18)
        text(q, x0 + 60, y, title, 13, "text", w=150, h=36)
        text(q, x0 + 216, y, artist or "—", 12.5, "#c9cdd8" if artist else "faint", w=120, h=36)
        text(q, x0 + 342, y, album or "—", 12.5, "#c9cdd8" if album else "faint", w=130, h=36)
        text(q, x0 + 478, y, length, 12.5, "muted", w=40, h=36, align="right", mono=True)
        line(q, x0, y + 35.5, x0 + wt, y + 35.5, "border")
    nowbar(q)
    if tip:
        tooltip(q, tip[0] - 14, tip[1] + 16, "2 copies · tags differ from the path · Year changed on two computers")
        pointer(q, tip[0] + 1, tip[1] + 1)


def albums_dots_view(q):
    """Albums in Small images (as L01), the problem marks on its tiles' dots: each album's rolls up
    its songs', as a folder's does; the pointer on Tide Tables', its tooltip counting them."""
    window(q)
    sidebar(q, "Albums", attention="14")
    header(q, "Albums", "128 albums")
    _cols, card, _h, across, _down = grid(W - SIDE_W, "small")
    x0, y0 = SIDE_W + 32, 80
    tip = None
    for i, (album, artist, seed, st) in enumerate((("Glass Harbor", "Lumen Drift", 11, None),
                                                   ("Tide Tables", "Lumen Drift", 131, ("warn", "")),
                                                   ("Kindling", "Mara Okafor", None, ("warn", "")))):
        x = x0 + i * across
        if seed:
            art(q, x, y0, card, seed)
        else:
            no_art(q, x, y0, card)
        state_dot(q, x + card - 13, y0 + 13, st)
        text(q, x, y0 + card + 8, album, 13.5, "text", 600, w=card)
        text(q, x, y0 + card + 27, artist, 12, "muted", w=card)
        if album == "Tide Tables":
            tip = (x + card - 13, y0 + 13)
    words = "2 songs with copies · the album's songs differ in year"
    tooltip(q, min(tip[0] - 20, SIDE_W + 560 - 8 - tw(words, 12) - 24), tip[1] + 18, words)   # inside L33's crop
    pointer(q, tip[0] + 1, tip[1] + 1)


def l33_problem_marks(p):
    option_sheet(p, "Problem marks in the library views", "#152, decided Dec 4 (decision 3): problems mark a "
                 "song, amber, red for a file that couldn't be read; a folder's or an album's dot covers every song in it",
                 [], W, 0)
    k = 0.68
    labelled(p, 24, 62, "Folders at the root", "a folder's dot, its tooltip counting the songs beneath", w=W * k)
    zoomed(p, 24, 86, (0, 0, W, H), folder_dot_view, k)
    k2 = 0.61
    rx = 24 + W * k + 20
    labelled(p, rx, 62, "Songs in List", "the mark column", w=W - rx - 24)
    zoomed(p, rx, 86, (SIDE_W, 0, 560, 520), songs_marks_view, k2)
    ay = 86 + 520 * k2 + 18
    labelled(p, rx, ay, "Albums", "an album's dot, as a folder's", w=W - rx - 24)
    zoomed(p, rx, ay + 24, (SIDE_W, 0, 560, 310), albums_dots_view, k2)
    nx, ny = 24, 86 + H * k + 16   # what to notice, under the Folders
    text(p, nx, ny, "TO NOTICE", 10.5, "faint", 700, h=20)
    ny += 24
    for n in ("A song's mark is its own column in List, the glyph on its tile in the image modes.",
              "The mark's tooltip lists the song's problems in words; a folder's or an album's dot rolls up the "
              "songs in it, with counts. Artists' tiles have none.",
              "Suggestions (no cover, a small one, an album in one file) mark nothing: they show in the Problems "
              "panel only.",
              "A sync problem marks its song too (R20.23), its words in the tooltip with the others'."):
        rect(p, nx, ny + 7, 4, 4, 2, "accent")
        ny += para(p, nx + 12, ny, W * k - 12, n, 12, "#c9cdd8") + 6


def unreadable_view(q):
    """L29's folder with the file that couldn't be read selected, and its Problems panel: the short
    sentence, the exact error to select or Copy, Retry, Show in folder, Move to trash and Ignore."""
    e_view(q, "rip", 1, selected={"03 - Slack Water.mp3"}, x1=W - PANEL_W, attention="14")
    xr = W - PANEL_W
    rect(q, xr, 0, PANEL_W, H - BAR_H, 0, "side")
    line(q, xr + 0.5, 0, xr + 0.5, H - BAR_H, "border")
    px, pw = xr + 22, PANEL_W - 44
    text(q, px, 58, "PROBLEMS", 11, "faint", 700)
    icon(q, "close", xr + PANEL_W - 28, 66, 14, "muted")
    rect(q, px, 86, 56, 56, 7, "raised", "border")   # nothing read from it: no cover, no tags
    icon(q, "song", px + 28, 114, 22, "faint", 1.5)
    text(q, px + 70, 88, "03 - Slack Water.mp3", 15, "text", 700, w=pw - 70)
    text(q, px + 70, 110, "_Incoming/Tide Tables (2019 rip)", 12, "muted", w=pw - 70)
    y = 160
    _h, at = unreadable_card(q, px, y, pw, hover="ear_off")
    window_buttons(q)
    nowbar(q, seed=131, title="Neap Tide", artist="Lumen Drift — Tide Tables", pos=0.21)
    bx, by = at["ear_off"]   # the pointer on Ignore
    words = FIXES["ear_off"]
    tooltip(q, min(bx - 30, W - 12 - tw(words, 12) - 24), by + 22, words)
    pointer(q, bx + 2, by + 3)


def l34_problems_unreadable(p):
    option_sheet(p, "A file that couldn't be read", "#152, decided Dec 4 (decision 4): a short sentence with no "
                 "app name, the exact error to select or Copy, Retry; once ignored the file stays listed, dimmed",
                 [], W, 0)
    k = 0.74
    labelled(p, 24, 62, "Its Problems panel", "03 - Slack Water.mp3 selected in L29's folder", w=W * k)
    zoomed(p, 24, 86, (0, 0, W, H), unreadable_view, k)
    rx = 24 + W * k + 20
    rw = W - rx - 24
    labelled(p, rx, 62, "After Ignore", "the tile dimmed", w=rw)
    rect(p, rx, 86, rw, 300, 0, "bg")
    rect(p, rx, 86, rw, 300, 0, None, col("#ffffff", 0.12))
    tx, ty = rx + (rw - 150) / 2, 110
    song_tile(p, tx, ty, 150, "03 - Slack Water.mp3", "—", None, ("ok", ""), False)
    rect(p, tx - 2, ty - 2, 154, 196, 0, col("bg", 0.55))   # dimmed, its name and time too
    words = "File cannot be read; its problem is ignored"
    tooltip(p, rx + rw - 12 - tw(words, 12) - 24, ty + 96, words)
    pointer(p, tx + 90, ty + 78)

def t06_fix_encoding(p):
    l09_needs_attention(p, tip=False)
    w, h = 980, 560
    x, y = dialog(p, w, h, "Fix encoding · 08 - Ìàÿê.mp3",
                  "These tags were saved as Latin-1 but read better another way. Choose the reading that is right.")
    ix, iw = x + 28, w - 56
    cols = [("READ AS", ix + 44, 230, "left"), ("ARTIST", ix + 290, 220, "left"), ("ALBUM", ix + 520, 210, "left"),
            ("TITLE", ix + 740, 160, "left")]
    ty = y + 92
    for lab, cx_, cw_, al in cols:
        text(p, cx_, ty, lab, 11, "faint", 700, w=cw_, h=24)
    rows = [
        ("Cyrillic (Windows-1251)", "Most likely", ("Северный Ветер", "Тихая Гавань", "Маяк"), True),
        ("As it is (Latin-1)", None, ("Ñåâåðíûé Âåòåð", "Òèõàÿ Ãàâàíü", "Ìàÿê"), False),
        ("Central European (Windows-1250)", None, ("Ńĺâĺđíűé Âĺňĺđ", "Ňčőŕ˙ Ăŕâŕíü", "Ěŕ˙ę"), False),
        ("Greek (Windows-1253)", None, None, False),
        ("Japanese (Shift-JIS)", None, None, False),
        ("Chinese (GBK, Big5)", None, None, False),
    ]
    for i, (enc, badge, vals, on) in enumerate(rows):
        ry = ty + 28 + i * 50
        rect(p, ix, ry, iw, 44, 9, "accentSoft" if on else "raised", "accent" if on else "border", 1.4 if on else 1)
        radio(p, ix + 14, ry + 14, on)
        text(p, ix + 44, ry + (4 if badge else 0), enc, 13, "text", 600 if on else 400, h=22 if badge else 44, w=236)
        if badge:
            text(p, ix + 44, ry + 22, badge, 11, "ok", 600, h=18)
        if vals:
            for v, (lab, cx_, cw_, al) in zip(vals, cols[1:]):
                text(p, cx_, ry, v, 13.5, "text" if on else "muted", 600 if on else 400, h=44, w=cw_)
        else:
            text(p, ix + 290, ry, "Can't be read this way", 12.5, "faint", h=44)
    oy = ty + 28 + 6 * 50 + 6
    checkbox(p, ix, oy + 2, True)
    text(p, ix + 24, oy, "The same for every song of the album (9 songs)", 12.5, "text", h=20)
    fy = y + h - 62
    line(p, x, fy - 12, x + w, fy - 12, "border")
    text(p, ix, fy, "9 files · artist, album and title · written as Unicode; Undo puts the old bytes back", 12.5,
         "muted", h=36, w=560)
    button(p, x + w - 28 - 150, fy, "Save 9 files", "primary", "check", w=150)
    button(p, x + w - 28 - 260, fy, "Cancel", "ghost", w=100)


def s01_settings(p):
    l01_albums(p)
    w, h = 900, 620
    x, y = dialog(p, w, h, "Settings")
    settings_nav(p, x, y, h, "Tags")
    cx = x + 236
    cw = w - 236 - 28
    text(p, cx, y + 70, "Tags", 17, "text", 700)

    def row(yy, head, sub, ctl):
        text(p, cx, yy, head, 13.5, "text", 600, w=cw - 200)
        text(p, cx, yy + 22, sub, 12, "muted", w=cw - 200)
        ctl(yy)
        line(p, cx, yy + 54, cx + cw, yy + 54, "border")

    def seg(yy, opts, on):
        sw = sum(tw(o, 12, 600) + 24 for o in opts) + 6
        sx = cx + cw - sw
        rect(p, sx, yy + 6, sw, 30, 8, "input", "border")
        xx = sx + 3
        for i, o in enumerate(opts):
            ow = tw(o, 12, 600) + 24
            if i == on:
                rect(p, xx, yy + 9, ow, 24, 6, "hover")
            text(p, xx, yy + 9, o, 12, "text" if i == on else "muted", 600, w=ow, h=24, align="center")
            xx += ow

    yy = y + 110
    row(yy, "ID3 version for MP3", "2.4 keeps UTF-8 and multiple values; 2.3 for older players and car stereos.",
        lambda v: seg(v, ["2.3", "2.4"], 1)); yy += 66
    row(yy, "Write ratings into the files", "POPM for MP3, a RATING field for FLAC and Ogg, so other players see them.",
        lambda v: toggle(p, cx + cw - 36, v + 12, True)); yy += 66
    row(yy, "Rating scale in files", "How 1–5 stars are written to POPM: the values most players read.",
        lambda v: seg(v, ["Windows Media", "MusiKata"], 0)); yy += 66
    row(yy, "Keep a history of tag changes", "Every save can be undone, file by file, for 90 days.",
        lambda v: toggle(p, cx + cw - 36, v + 12, True)); yy += 66
    row(yy, "Genre list", "Suggested while typing; merging and renaming are on the Genres page.",
        lambda v: button(p, cx + cw - 120, v + 4, "Edit list…", "ghost", h=32, w=120, size=12.5)); yy += 66
    row(yy, "Leave file modification times alone", "Some backup tools use them; the tags still change.",
        lambda v: toggle(p, cx + cw - 36, v + 12, False)); yy += 66
    text(p, cx, yy + 4, "Changes apply to the next save; files already written are not rewritten.", 12, "faint", w=cw)



def s05_settings_appearance(p):
    """Settings › Appearance (R13.8) in Ember, the palette chosen: under Theme the colour palettes
    (R6.2.3, #218), a card each with a small waveform in its colours, the chosen one outlined and
    ticked, the pointer on Sunset's; Rotate palette (R6.2.4), Never as it starts; then the rows as built, those past the dialog's foot scrolled to.
    The group's rows are preferences.py's; the group's pill says which file they are in (R13.9)."""
    from musikata import palettes
    l01_albums(p)
    w, h = 900, 784
    x, y = dialog(p, w, h, "Settings")
    settings_nav(p, x, y, h, "Appearance")
    cx = x + 236
    cw = w - 236 - 28
    tx = text(p, cx, y + 70, "Appearance", 17, "text", 700)
    chip(p, cx + tx + 12, y + 73, "Shared", "muted", "raised", 22)   # the file its rows are in (R13.9)

    def row(yy, head, sub, ctl, ctl_w, later=False):
        hw = text(p, cx, yy, head, 13.5, "text", 600, w=cw - ctl_w - 24)
        if later:   # its effect comes in a later version
            chip(p, cx + hw + 10, yy + 1, "Later", "muted", "raised", 20, size=10.5)
        sh = para(p, cx, yy + 22, cw - ctl_w - 24, sub, 12, "muted")   # wrapped where long, as built
        rh = max(54, 22 + sh + 12)
        ctl(yy + (rh - 54) / 2)
        line(p, cx, yy + rh, cx + cw, yy + rh, "border")
        return rh + 8

    def seg(yy, opts, on, right=None):
        sw = sum(tw(o, 12, 600) + 24 for o in opts) + 6
        sx = (cx + cw if right is None else right) - sw
        rect(p, sx, yy + 6, sw, 30, 8, "input", "border")
        xx = sx + 3
        for i, o in enumerate(opts):
            ow = tw(o, 12, 600) + 24
            if i == on:
                rect(p, xx, yy + 9, ow, 24, 6, "hover")
            text(p, xx, yy + 9, o, 12, "text" if i == on else "muted", 600, w=ow, h=24, align="center")
            xx += ow

    def seg_w(opts):
        return sum(tw(o, 12, 600) + 24 for o in opts) + 6

    def switch(v):
        toggle(p, cx + cw - 36, v + 12, True)

    def switch_off(v):
        toggle(p, cx + cw - 36, v + 12, False)

    often, following = ["Never", "Hourly", "Daily"], ["Random", "Cycle"]   # Rotate palette (R6.2.4)

    def rotate(v):   # how often, and beside it how the next is picked, dimmed while Never
        seg(v, often, 0, cx + cw - seg_w(following) - 10)
        p.setOpacity(0.45)
        seg(v, following, 0)
        p.setOpacity(1)

    themes, bands, speeds = ["Match system", "Dark", "Light"], ["48", "96", "128"], ["0.5×", "1×", "2×"]
    sands = ["Fine", "Medium", "Coarse"]   # Cymatic's sand (R11.6.3)
    cycles = ["10 s", "15 s", "30 s", "60 s"]   # Cymatic cycle (R11.6.5)
    sizes = ["80 %", "90 %", "100 %", "110 %", "125 %", "150 %", "175 %", "200 %"]   # TEXT_STEPS
    motion = ["Match system", "On", "Off"]

    def cards(yy):
        """The palettes, six to a row under the row's words; returns where the pointer is, and
        where they end."""
        text(p, cx, yy, "Color palette", 13.5, "text", 600)
        text(p, cx, yy + 22, "The visualizations, progress, buttons and selection.", 12, "muted")
        gap, high = 10, 70
        wide = (cw - 5 * gap) / 6
        at = None
        for i, card in enumerate(palettes.cards()):
            x1, y1 = cx + (i % 6) * (wide + gap), yy + 48 + (i // 6) * (high + gap)
            on, under = card["value"] == "ember", card["value"] == "sunset"
            rect(p, x1, y1, wide, high, 10, "hover" if under else "input",
                 "accent" if on else "borderStrong" if under else "border", 1.8 if on else 1)
            own = {k: C[k] for k in ("cyan", "accent", "pink")}
            C.update({k: palettes.of(card["value"])["dark"][k] for k in own})
            waveform(p, x1 + 12, y1 + 8, wide - 24, 30, 0.75, seed=11)
            C.update(own)
            text(p, x1 + 12, y1 + 44, card["label"], 12, "text" if on or under else "muted", 600, h=18)
            if on:
                icon(p, "check", x1 + wide - 16, y1 + 53, 12, "accentHi", 2)
            if under:
                at = x1 + wide * 0.62, y1 + 34
        foot = yy + 52 + (i // 6 + 1) * (high + gap)
        line(p, cx, foot, cx + cw, foot, "border")
        return at, foot + 8

    p.save()
    p.setClipRect(QRectF(x, y + 60, w, h - 62))
    yy = y + 110
    _h = row(yy, "Theme", "Match system follows the system's light or dark.", lambda v: seg(v, themes, 1),
             seg_w(themes)); yy += _h
    at, yy = cards(yy)
    _h = row(yy, "Rotate palette", "Palettes take turns, hourly or daily.", rotate,
             seg_w(often) + 10 + seg_w(following)); yy += _h
    _h = row(yy, "Analyzer bands", "How many bands the 3D analyzer draws, from 32 Hz to 16 kHz.",
             lambda v: seg(v, bands, 1), seg_w(bands)); yy += _h
    _h = row(yy, "Analyzer speed", "How fast the analyzer's landscape moves back.", lambda v: seg(v, speeds, 1),
             seg_w(speeds)); yy += _h
    _h = row(yy, "Cymatic sand", "Fine is more grains and smaller; Coarse fewer and larger.",
             lambda v: seg(v, sands, 1), seg_w(sands)); yy += _h
    _h = row(yy, "Cycle pattern", "Cymatic's patterns take turns, C up to B and back, instead of following "
             "the music.", switch_off, 36); yy += _h
    _h = row(yy, "Cymatic cycle", "How long each pattern holds while Cycle pattern is on.",
             lambda v: seg(v, cycles, 1), seg_w(cycles)); yy += _h
    _h = row(yy, "Tint views with the cover's color",
             "An album's page, Now Playing and Folders' cards take their cover's color.", switch, 36); yy += _h
    _h = row(yy, "Text size", "Scales the whole window.", lambda v: seg(v, sizes, 2), seg_w(sizes)); yy += _h
    _h = row(yy, "Smooth scrolling", "Glide when the wheel scrolls; faster when it turns quickly", switch, 36); yy += _h
    _h = row(yy, "Open on double-click", "A click selects a folder, album, artist or genre; a double click opens it",
             switch, 36); yy += _h
    _h = row(yy, "Reduce motion", "Views change without sliding or fading, and the moving visualizations stand still.",
             lambda v: seg(v, motion, 0), seg_w(motion), later=True); yy += _h
    p.restore()
    rect(p, x + w - 12, y + 70, 4, 480, 2, "borderStrong")
    pointer(p, *at)


def general_rows(p, cx, cw, yy, first=False):
    """Settings › General's rows (R13.2, R20.8), each with the pill of the file it is in (R13.9), from
    `yy`: the music folder, Watch for changes and the folders to skip, or, at the first start
    (`first`), "Choose your music folder first" in their place; then Keep running when no window is
    open and Start at login, both off. Returns where they end."""

    def row(yy, head, sub, ctl, ctl_w, where="Shared"):
        hw = text(p, cx, yy, head, 13.5, "text", 600, w=cw - ctl_w - 24)
        chip(p, cx + hw + 10, yy + 1, where, "muted", "raised", 20, size=10.5)
        sh = para(p, cx, yy + 22, cw - ctl_w - 24, sub, 12, "muted")
        rh = max(54, 22 + sh + 12)
        ctl(yy + (rh - 54) / 2)
        line(p, cx, yy + rh, cx + cw, yy + rh, "border")
        return rh + 8

    def switch(on):
        return lambda v: toggle(p, cx + cw - 36, v + 12, on)

    if first:
        text(p, cx, yy, "Choose your music folder first", 14, "muted", w=cw, h=24)
        yy += 34
        line(p, cx, yy, cx + cw, yy, "border")
        yy += 14
    else:
        def folder(v):
            rw = tw("Rescan", 12.5, 600) + 32
            cw_ = tw("Change…", 12.5, 600) + 32
            button(p, cx + cw - rw, v + 6, "Rescan", "ghost", h=32, w=rw, size=12.5)
            button(p, cx + cw - rw - 8 - cw_, v + 6, "Change…", "ghost", h=32, w=cw_, size=12.5)
        yy += row(yy, "Music folder", "~/Music", folder, 200)
        yy += row(yy, "Watch for changes", "Files added, changed or removed by other programs appear within seconds.",
                  switch(True), 36)
        hw = text(p, cx, yy, "Folders to skip", 13.5, "text", 600)
        chip(p, cx + hw + 10, yy + 1, "Root", "muted", "raised", 20, size=10.5)
        text(p, cx, yy + 22, "Kept out of the library, their files left as they are. Exclude, in Folders, adds one.",
             12, "muted", w=cw, h=18)
        ly, lh = yy + 48, 34
        skip = (("_Incoming/Unsorted", None), ("Audiobooks", "Excluded"))   # R2.3.1, then R2.11.1's
        rect(p, cx, ly, cw, lh * len(skip), 8, "surface", "border")
        for i, (f, mark) in enumerate(skip):
            fy = ly + i * lh
            if i:
                line(p, cx + 10, fy, cx + cw - 10, fy, "border")
            icon(p, "folder", cx + 20, fy + lh / 2, 14, "muted")
            fw = text(p, cx + 36, fy, f, 12.5, "text", h=lh)
            if mark:   # a .musikataignore keeps it out
                chip(p, cx + 36 + fw + 10, fy + 7, mark, "muted", "raised", 20, size=10.5)
            icon(p, "close", cx + cw - 20, fy + lh / 2, 12, "faint")
        ay = ly + lh * len(skip) + 8
        aw = tw("Add", 12.5, 600) + 32
        rect(p, cx, ay, cw - aw - 8, 32, 8, "input", "border")
        text(p, cx + 12, ay, "A folder under the music folder, such as _Incoming/Unsorted", 12.5, "faint", h=32,
             w=cw - aw - 32)
        button(p, cx + cw - aw, ay, "Add", "ghost", h=32, w=aw, size=12.5)
        yy = ay + 32 + 14
        line(p, cx, yy, cx + cw, yy, "border")
        yy += 14
    yy += row(yy, "Keep running when no window is open",
              "Closing the window keeps the music playing and sync running, with an icon in the tray (the menu bar on macOS).",
              switch(False), 36)
    yy += row(yy, "Start at login", "Starts when you log in: to the tray with Keep running on, with its window otherwise.",
              switch(False), 36)
    return yy


def s04_settings_first_start(p):
    """Settings over the first start's window (R13.1): General chosen, first in the list: its music
    folder rows wait for one ("Choose your music folder first", as the root's own groups and Sync
    do), Keep running when no window is open and Start at login below it working; Playback,
    Appearance and Online have their rows."""
    x01_first_run(p)
    w, h = 900, 620
    x, y = dialog(p, w, h, "Settings")
    settings_nav(p, x, y, h, "General")
    cx = x + 236
    text(p, cx, y + 70, "General", 17, "text", 700)
    general_rows(p, cx, w - 236 - 28, y + 110, first=True)


def s07_settings_general(p):
    """Settings › General (R13.1), first in the list, in Library's place: the music folder with
    Change… and Rescan, Watch for changes and the folders to skip, one of them excluded (R13.2), then
    Keep running when no window is open and Start at login, both off (R20.8); each row's pill says
    which file it is in (R13.9)."""
    l01_albums(p)
    w, h = 900, 590
    x, y = dialog(p, w, h, "Settings")
    settings_nav(p, x, y, h, "General")
    cx = x + 236
    text(p, cx, y + 70, "General", 17, "text", 700)
    general_rows(p, cx, w - 236 - 28, y + 110)


def t03_organize(p):
    l04_folders(p)
    w, h = 1000, 560
    x, y = dialog(p, w, h, "Organize files",
                  "Rename and move files to match their tags. Every move is listed first, and Undo puts them back.")
    ix, iw = x + 28, w - 56
    text(p, ix, y + 86, "Layout under ~/Music", 11.5, "muted", 600)
    rect(p, ix, y + 106, iw, 40, 9, "input", "border")
    text(p, ix + 12, y + 106, "{albumartist}/{year} - {album}/{disc-}{track:02} - {title}", 13, "text", h=40, mono=True,
         w=iw - 24)
    py = y + 164
    rect(p, ix, py, iw, 250, 10, "bg", "border")
    moves = [("_Incoming/new rips/track01.mp3", "Kestrel Union/2022 - Low Orbit/01 - Low Orbit.mp3"),
             ("_Incoming/new rips/track02.mp3", "Kestrel Union/2022 - Low Orbit/02 - Perihelion.mp3"),
             ("_Incoming/new rips/track03.mp3", "Kestrel Union/2022 - Low Orbit/03 - Night Burn.mp3"),
             ("Lumen Drift/Tide Tables/01 - Neap Tide.flac", "Lumen Drift/2022 - Tide Tables/01 - Neap Tide.flac"),
             ]
    for i, (a, b) in enumerate(moves):
        yy = py + 12 + i * 46
        checkbox(p, ix + 14, yy + 14, True)
        text(p, ix + 42, yy, a, 12, "muted", h=22, w=iw - 60, mono=True)
        icon(p, "move", ix + 52, yy + 33, 12, "accentHi")
        text(p, ix + 66, yy + 22, b, 12, "text", h=22, w=iw - 80, mono=True)
    text(p, ix + 14, py + 250 - 28, "+ 10 more moves · 2 empty folders will be removed", 11.5, "faint", h=20)
    rect(p, ix, py + 262, iw, 36, 8, "warnSoft")
    icon(p, "attention", ix + 18, py + 280, 14, "warn")
    text(p, ix + 34, py + 262, "Playlists that list these files are updated too: Road Trip, Workout Mix.", 12, "warn",
         h=36, w=iw - 50)
    fy = y + h - 62
    line(p, x, fy - 12, x + w, fy - 12, "border")
    text(p, ix, fy, "14 files · no name conflicts", 12.5, "muted", h=36)
    button(p, x + w - 28 - 170, fy, "Move 14 files", "primary", "move", w=170)
    button(p, x + w - 28 - 280, fy, "Cancel", "ghost", w=100)


# ------------------------------------------------------------------ the macOS .dmg's window (X06)
def dmg_app_icon(p, x, y, s):
    """MusiKata's icon at size s, as X05-about draws it at 64."""
    k = s / 64
    rect(p, x, y, s, s, 18 * k, grad(x, y, x, y + s, [(0, "icon0"), (0.55, "icon1"), (1, "icon2")]))
    for i, hh in enumerate((13, 26, 37, 20, 30, 15)):
        rect(p, x + (9 + i * 8) * k, y + (32 - hh / 2) * k, 4 * k, hh * k, 2 * k, "#ffffff")


def dmg_folder(p, x, y, s):
    """The Applications link: Finder shows the Applications folder's own icon there."""
    w, h = s, s * 0.78
    top = y + (s - h) / 2
    rect(p, x + s * 0.04, top - s * 0.06, s * 0.4, s * 0.14, s * 0.05, "#3d8be0")
    rect(p, x, top, w, h, s * 0.07, grad(x, top, x, top + h, [(0, "#6cb4f5"), (1, "#3d8be0")]))
    rect(p, x, top + s * 0.08, w, h - s * 0.08, s * 0.07, grad(x, top, x, top + h, [(0, "#8cc8fb"), (1, "#4d9ae8")]))
    cx, cy, g = x + w / 2, top + h * 0.58, s * 0.2
    p.setPen(QPen(col("#2a6fc0"), s * 0.035, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(cx - g, cy + g), QPointF(cx, cy - g))
    p.drawLine(QPointF(cx + g, cy + g), QPointF(cx, cy - g))
    p.drawLine(QPointF(cx - g * 0.75, cy + g * 0.35), QPointF(cx + g * 0.75, cy + g * 0.35))


# Finder's window around the .dmg's layout and background (scripts/dmg_window.py), as the owner's
# Mac draws it in Dark mode: the title bar, and the path bar and status bar, 28 points each, which
# Finder shows when the user's own View settings have them, whatever the .dmg asks
DMG_CHROME = {"title": "#1d1d1d", "path": "#2b2c2d", "status": "#1d1d1e", "rule": "#333334",
              "edge": "#010101", "words": "#9d9d9d", "slider": "#4f7bf8", "track": "#323233"}


def dmg_window(p, x, y, s, bars):
    """Finder's window of the .dmg, its bounds dmg_window.WINDOW drawn at scale s from (x, y): the
    title bar with the disk's name; the background dmg_window.py paints, with the items where its
    layout puts them, each at Finder's one size for the window (the app's and the folder's art
    inset in their squares as macOS draws them, the bottom row's pages small in theirs), and their
    names in black as Finder draws them over a picture even in Dark mode, with their extensions as
    the owner's Mac shows them; and with `bars` Finder's path bar and status bar at the foot."""
    import dmg_window as d

    (w, h), k = d.WINDOW, DMG_CHROME
    p.save()
    p.translate(x, y)
    p.scale(s, s)
    shadow(p, 0, 0, w, h, 10, 30)
    rect(p, 0, 0, w, h, 10, k["title"], "#3a3a3c")
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(col(c)))
        p.drawEllipse(QRectF(9 + i * 20, 7, 13, 13))
    dmg_app_icon(p, 82, 5, 16)
    text(p, 104, 4, d.VOLUME, 13, k["words"], 700, h=20)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(1, 1, w - 2, h - 2), 9, 9)
    p.save()
    p.setClipPath(clip)
    p.translate(0, d.TITLE_BAR)
    d.paint(p)
    half = d.ICON / 2
    for name, (ix, iy) in d.PLACES.items():
        if name == d.APP:
            dmg_app_icon(p, ix - half + 14, iy - half + 14, d.ICON - 28)
        elif name == d.APPLICATIONS:
            dmg_folder(p, ix - half + 10, iy - half + 10, d.ICON - 20)
        else:
            d.paint_page(p, ix - half, iy - half, d.ICON, name == d.HELP)
        p.setFont(font(d.TEXT))
        p.setPen(col("#000000"))
        box = QRectF(ix - half, iy + half + d.NAME_GAP, d.ICON, 2 * d.NAME_LINE)
        p.drawText(box, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, name)
    p.restore()
    if bars:
        top = h - d.BARS
        p.save()
        p.setClipPath(clip)
        rect(p, 0, top, w, 28, 0, k["path"])
        line(p, 0, top, w, top, k["rule"])
        dmg_app_icon(p, 12, top + 6, 16)
        text(p, 33, top + 5, d.VOLUME, 11, k["words"], h=18)
        rect(p, 0, top + 28, w, 28, 0, k["status"])
        line(p, 0, top + 28, w, top + 28, k["edge"])
        text(p, 0, top + 33, f"{len(d.PLACES)} items", 11, k["words"], w=w, h=18, align="center")
        p.setPen(QPen(col(k["words"]), 1.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(10, top + 37), QPointF(18, top + 45))
        p.drawLine(QPointF(18, top + 37), QPointF(10, top + 45))
        rect(p, w - 95, top + 40, 80, 4, 2, k["track"])
        rect(p, w - 95, top + 40, 40, 4, 2, k["slider"])
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(col("#ffffff")))
        p.drawEllipse(QRectF(w - 63, top + 35, 15, 15))
        p.restore()
    rect(p, 0, 0, w, h, 10, None, "#3a3a3c")
    p.restore()


def x06_dmg_window(p):
    """The macOS .dmg opened (R1.4.1, A6.5.3), as scripts/dmg_window.py builds it: Finder's window
    on its one grey, with nothing on it but the arrow and "Drag" above it in the Applications
    folder's blue, darkened; beside it, smaller, the same window with Finder's path and status bars
    on, everything still in view; the mounted disk on the desktop."""
    import dmg_window as d

    rect(p, 0, 0, W, H, 0, grad(0, 0, W, H, [(0, "#1b1f3a"), (0.5, "#2a2450"), (1, "#123a4a")]))
    rect(p, 0, 0, W, 26, 0, col("#0b0d11", 0.72))
    mx = 20 + text(p, 20, 3, "Finder", 13, "text", 700) + 20
    for m in ("File", "Edit", "View", "Go", "Window", "Help"):
        mx += text(p, mx, 3, m, 13, "text") + 20
    dmg_app_icon(p, W - 92, 50, 56)
    text(p, W - 120, 112, d.VOLUME, 12, "text", 600, w=112, align="center")
    (w, h), a, b, small = d.WINDOW, 56, 720, 0.56
    mini_label(p, a, 160, 1, "The window", f"{w} × {h} with its title bar, as the .dmg asks", 620)
    dmg_window(p, a, 188, 1, False)
    text(p, a, 188 + h + 16, f"One grey, {d.GREY}: Finder's black names 5.0:1 on it, white 4.2:1.",
         12, "muted", w=640)
    text(p, a, 188 + h + 36, f"Drag and the arrow {d.BLUE}, the Applications folder's blue "
         f"({d.FOLDER_BLUE}) darkened: 3.2:1.", 12, "muted", w=640)
    mini_label(p, b, 160, 2, "With Finder's bars", "on in the user's View settings: all in view",
               420)
    dmg_window(p, b, 188, small, True)


# ------------------------------------------------------------------ sync (R20)
# the sync icon's colour on the root's card, by its state (R20.7): bright while songs move, amber when
# stopped, faint while paused or while another computer syncs a shared folder
SYNC_ICON = {"receiving": "accentHi", "sending": "accentHi", "synced": "muted", "look": "muted",
             "paused": "faint", "stopped": "warn", "shared": "faint", "newer": "warn", "alone": "faint"}
CARD = (12, H - BAR_H - 76, SIDE_W - 24, 62)   # the root's card in the sidebar: x, y, w, h


def card_sync(p, y0, state, progress=None):
    """The root's card once the library is paired (R2.1.1, R20.7): its sync icon left of its dot,
    and the green line along its bottom edge, inside its corners, while songs are sent or received
    (`progress`, how far)."""
    icon(p, "sync", SIDE_W - 62, y0 + 19, 16, SYNC_ICON[state], 1.7)
    if progress is not None:
        p.save()
        clip_round(p, 12, y0, SIDE_W - 24, 62, 10)
        rect(p, 12, y0 + 59, SIDE_W - 24, 3, 0, col("#000000", 0.4))
        rect(p, 12, y0 + 59, (SIDE_W - 24) * progress, 3, 0, "progress")
        p.restore()


SETTINGS_GROUPS = (("General", "home"), ("Tags", "genre"), ("Path patterns", "wand"), ("Album art", "image"),
                   ("Playlists", "playlist"), ("Playback", "play"), ("Appearance", "gear"), ("Online", "globe"),
                   ("Lyrics", "lyrics"), ("Sync", "sync"))   # Sync after the others (R13.12)


def settings_nav(p, x, y, h, chosen):
    """Settings' groups down the left (R13.1), `chosen` marked."""
    nx = x + 16
    for i, (lab, ic) in enumerate(SETTINGS_GROUPS):
        yy, on = y + 70 + i * 38, lab == chosen
        if on:
            rect(p, nx, yy, 180, 34, 8, "accentSoft")
        icon(p, ic, nx + 20, yy + 17, 15, "accentHi" if on else "muted")
        text(p, nx + 38, yy, lab, 13, "text" if on else "#c9cdd8", 600 if on else 400, h=34)
    line(p, x + 212, y + 64, x + 212, y + h - 20, "border")


def runs(p, x, y, parts, size=12, h=None, w=2000):
    """Text in runs of their own colours, (words, colour) each, from (x, y); returns its width."""
    x0 = x
    for words, fg in parts:
        x += text(p, x, y, words, size, fg, h=h, w=max(10, w - (x - x0)))
    return x - x0


COPIES_LIST = (   # the cluster's other copies (R20.12) on Studio-PC: its state, its name, the rest of its line
    ("warn", "Laptop", [(" · Last seen yesterday · ", "muted"), ("Laptop has a new key. Pair it again.", "warn")]),
    ("faint", "Desktop", [(" · Last seen Dec 9 · 12 changes to send", "muted")]),
    ("warn", "Media-PC", [(" · Online · ", "muted"), ("Media-PC's clock is 3 hours off", "warn")]),
)
# the keys Studio-PC refused (A8.6, R20.12, #178's walk thru of Dec 11, item 1), latest first: the
# line, its tries, Pair again (only for a new key), and Explain's time left when it is explaining
REFUSALS_LIST = (
    ("A computer at 192.168.1.52 tried to connect as Kitchen-PC, which was unpaired", "1 try, last 10:44 AM",
     False, "Explaining · 8 min left"),
    ("A computer at 192.168.1.41 tried to connect as Laptop, with a new key", "3 tries, last 10:42 AM",
     True, None),
)
# Laptop's copies (S08): Laptop has a new key, so the copies it reaches refuse it; told no reason,
# each line says, under it, where to see why (#178's walk thru of Dec 11, item 1)
COPIES_REFUSED = (
    ("warn", "Desktop", [(" · ", "muted"), ("Desktop refused this computer", "warn")],
     "Look at Desktop's Sync page to see why"),
    ("warn", "Studio-PC", [(" · ", "muted"), ("Studio-PC refused this computer", "warn")],
     "Look at Studio-PC's Sync page to see why"),
    ("faint", "Media-PC", [(" · Last seen yesterday", "muted")]),
)
EXPLAIN_TIP = "Tell that computer why for the next 10 minutes"
# what Find computers found on Studio-PC (R20.10): a paired copy, one to pick, and an address added by hand
STUDIO_FOUND = (("Media-PC", "192.168.1.45", "Paired", False), ("Den-PC", "192.168.1.60", None, False),
                ("Office-PC", "10.8.0.6:22718", "Added", False))


def sync_page(p, me="Studio-PC", address="192.168.1.20:22718", copies=COPIES_LIST, refusals=(), h=680, own=True,
              found=(), notice=None, card="synced", scroll=0, paused=False, speed=None):
    """Settings › Sync on `me` (R13.12, R20.6), its rows in R20.6's order: `own`, the row Unpair this
    computer while paired (R20.12); `found`, what Find computers found (R20.10): (name, address,
    pill or None, picked) each; `notice`, in the list's place once this computer is out of the
    cluster (R20.12): (title, line); `scroll`, how far the page is scrolled down; `paused`, Resume in
    Pause sync's place (R20.19); `speed`, the limit in MB/s, None for Off. The page scrolls past the
    dialog's foot. Returns the content's
    left and width, and where things were drawn for a tooltip: {"swatch": {name: (x, y)},
    "explain": [(x, y), …], "copy": {name: (y, h)}, "own": (x, y), "close": (x, y)}."""
    l01_albums(p, sync=card)
    w = 900
    x, y = dialog(p, w, h, "Settings")
    settings_nav(p, x, y, h, "Sync")
    cx, cw = x + 236, w - 236 - 28
    at = {"swatch": {}, "explain": [], "copy": {}}
    p.save()   # what passes the dialog's foot is scrolled out of view
    p.setClipRect(QRectF(cx - 4, y + 56, cw + 16, h - 70))
    tx = text(p, cx, y + 70 - scroll, "Sync", 17, "text", 700)
    chip(p, cx + tx + 12, y + 73 - scroll, "Shared", "muted", "raised", 22)   # in the shared settings (R13.9)

    def row(yy, head, sub, ctl, ctl_w):
        text(p, cx, yy, head, 13.5, "text", 600, w=cw - ctl_w - 24)
        runs(p, cx, yy + 21, sub if isinstance(sub, list) else [(sub, "muted")], 12, w=cw - ctl_w - 24)
        ctl(yy)
        line(p, cx, yy + 46, cx + cw, yy + 46, "border")
        return 52

    def box(xr, v, bw, words, mono=False):
        rect(p, xr - bw, v + 6, bw, 32, 8, "input", "border")
        text(p, xr - bw + 12, v + 6, words, 13, "text", h=32, w=bw - 24, mono=mono)

    def switch(on):
        return lambda v: toggle(p, cx + cw - 36, v + 12, on)

    def swatch(sx, sy, comp):   # the computer's colour in Sync's listings: a click picks another
        rect(p, sx, sy, 14, 14, 4, CCOL[comp], col("#ffffff", 0.25))
        at["swatch"][comp] = (sx + 7, sy + 7)

    def dropdown(v, words, bw=110):
        rect(p, cx + cw - bw, v + 6, bw, 32, 8, "surface", "border")
        text(p, cx + cw - bw + 12, v + 6, words, 12.5, "#c9cdd8", h=32)
        icon(p, "chev_down", cx + cw - 16, v + 22, 14, "muted")

    yy = y + 108 - scroll
    yy += row(yy, "Sync", "Keep this library in step on your other computers.", switch(True), 36)

    def name_port(v):
        box(cx + cw, v, 82, "22718", mono=True)
        text(p, cx + cw - 82 - 44, v + 6, "Port", 12, "muted", h=32, w=36, align="right")
        box(cx + cw - 82 - 52, v, 150, me)
        swatch(cx + cw - 82 - 52 - 150 - 22, v + 15, me)
    yy += row(yy, "Name and port", [("This computer: ", "muted"), (address, "text")], name_port, 330)
    if own:   # while paired (R20.12)
        ow = tw("Unpair", 12.5, 600) + 32

        def own_button(v):
            button(p, cx + cw - ow, v + 6, "Unpair", "ghost", h=32, w=ow, size=12.5)
            at["own"] = (cx + cw - ow / 2, v + 22)
        yy += row(yy, "Unpair this computer", "Take it out of this library's sync on every copy. The music stays here.",
                  own_button, ow)
    bw = button(p, cx, yy + 2, "Find computers", "primary", "search", h=34, size=12.5)
    button(p, cx + bw + 10, yy + 2, "Add by address…", "ghost", "plus", h=34, size=12.5)
    yy += 50
    if found:   # what Find computers found, a click picks one (R20.10)
        fh = 34
        rect(p, cx, yy - 6, cw, len(found) * fh, 10, "bg", "border")
        for i, (name, addr, pill_, picked) in enumerate(found):
            fy = yy - 6 + i * fh
            if picked:
                rect(p, cx + 4, fy + 3, cw - 8, fh - 6, 7, "sel")
            if i:
                line(p, cx + 12, fy, cx + cw - 12, fy, "border")
            icon(p, "computer", cx + 22, fy + fh / 2, 15, "accentHi" if picked else "muted")
            nw = text(p, cx + 40, fy, name, 12.5, "text", 600, h=fh)
            text(p, cx + 40 + nw, fy, f" · {addr}", 12, "muted", h=fh)
            if pill_:
                fg, bg = {"Paired": ("muted", "raised"), "Added": ("accentHi", "accentSoft")}[pill_]
                chip(p, cx + cw - 12 - tw(pill_, 11, 600) - 18, fy + 7, pill_, fg, bg, 20, size=11)
        yy += len(found) * fh + 10
    text(p, cx, yy, "COPIES", 10.5, "faint", 700, h=18)
    yy += 22
    if notice:   # this computer out of the cluster: the notice in the list's place, closed by its × (R20.12)
        title, words = notice
        nh = 30 + 18 + 12
        rect(p, cx, yy, cw, nh, 10, "warnSoft", col("warn", 0.4))
        icon(p, "attention", cx + 22, yy + 21, 15, "warn", 1.7)
        text(p, cx + 42, yy + 10, title, 13.5, "text", 600, h=22, w=cw - 90)
        text(p, cx + 42, yy + 33, words, 12, "#c9cdd8", h=18, w=cw - 70)
        icon(p, "close", cx + cw - 20, yy + 20, 12, "muted")
        at["close"] = (cx + cw - 20, yy + 20)
        copies = ()
        yy += nh + 6
        at["copies_end"] = yy
    heights = [52 if len(c) > 3 else 36 for c in copies]   # a line with a hint under it is taller
    if copies:
        rect(p, cx, yy, cw, sum(heights), 10, "surface", "border")
    ly = yy
    for i, (copy_, lh) in enumerate(zip(copies, heights)):
        tone, name, rest = copy_[:3]
        if i:
            line(p, cx + 12, ly, cx + cw - 12, ly, "border")
        copy_line(p, cx, ly, cw, lh, tone, name, rest, swatch, hint=copy_[3] if len(copy_) > 3 else "")
        at["copy"][name] = (ly, lh)
        ly += lh
    if copies:
        yy = ly + 6
        at["copies_end"] = ly
        text(p, cx, yy, "Unpairing doesn't take the music off that computer.", 12, "faint", h=20, w=cw)
        yy += 30
    if refusals:   # shown only while there are any (A8.6)
        text(p, cx, yy - 4, "REFUSED", 10.5, "faint", 700, h=18)
        yy += 18
        rh = 48
        rect(p, cx, yy, cw, rh * len(refusals), 10, "surface", "border")
        for i, (words, tries, pair_again, explaining) in enumerate(refusals):
            ry = yy + i * rh
            if i:
                line(p, cx + 12, ry, cx + cw - 12, ry, "border")
            text(p, cx + 16, ry + 5, words, 12.5, "text", h=20, w=cw - 32)
            text(p, cx + 16, ry + 25, tries, 11.5, "muted", h=18, w=200)
            bx = cx + cw - 10
            bx -= button(p, bx - tw("Dismiss", 11.5, 600) - 32, ry + 23, "Dismiss", "ghost", h=22, size=11.5)
            if explaining:
                ew = tw(explaining, 11.5, 600) + 20
                bx -= ew + 8
                rect(p, bx, ry + 23, ew, 22, 11, "accentSoft")
                text(p, bx + 10, ry + 23, explaining, 11.5, "accentHi", 600, h=22)
            else:
                bx -= tw("Explain", 11.5, 600) + 32 + 8
                button(p, bx, ry + 23, "Explain", "ghost", h=22, size=11.5)
                at["explain"].append((bx + tw("Explain", 11.5, 600) + 22, ry + 38))
            if pair_again:
                bx -= tw("Pair again", 11.5, 600) + 32 + 8
                button(p, bx, ry + 23, "Pair again", "ghost", h=22, size=11.5)
        yy += rh * len(refusals) + 16
    line(p, cx, yy - 4, cx + cw, yy - 4, "border")
    pause_word = "Resume" if paused else "Pause sync"
    pw = tw(pause_word, 12.5, 600) + 54

    def pause_button(v):
        button(p, cx + cw - pw, v + 6, pause_word, "ghost", "play" if paused else "pause", h=32, w=pw, size=12.5)
        at["pause"] = (cx + cw - pw / 2, v + 22)
    yy += row(yy, "Sending and receiving",
              [("Paused. ", "warn"), ("Resume carries on where it stopped.", "muted")] if paused
              else "A pause lasts until you resume, across restarts.", pause_button, pw)

    def speed_ctl(v):   # Off, or a number of MB/s, over what is sent and received together (R20.19)
        dropdown(v, "MB/s" if speed else "Off", 96)
        if speed:
            box(cx + cw - 96 - 8, v, 64, str(speed))
        at["speed"] = (cx + cw - 48, v + 22)
    yy += row(yy, "Speed limit", "Off, or how fast this computer sends and receives, together.", speed_ctl, 172)
    text(p, cx, yy, "Firewall", 13.5, "text", 600, w=cw)
    text(p, cx, yy + 21, "ufw is on here. If your other computers can't reach this one, open sync's port and mDNS's:",
         12, "muted", w=cw)
    cy_ = yy + 46
    rect(p, cx, cy_, cw, 34, 8, "input", "border")
    text(p, cx + 12, cy_, "sudo ufw allow 22718/tcp && sudo ufw allow 5353/udp", 12.5, "text", h=34, w=cw - 60,
         mono=True)
    icon(p, "copy", cx + cw - 20, cy_ + 17, 15, "muted")
    at["end"] = cy_ + 34
    p.restore()
    if at["end"] > y + h - 14 or scroll:   # the page scrolls: its bar at the right
        whole = at["end"] + scroll - y - 56 + 20
        rect(p, x + w - 10, y + 60 + (h - 78) * scroll / whole, 4, (h - 78) * (h - 70) / whole, 2, "borderStrong")
    return cx, cw, at


def copy_line(p, cx, ly, cw, lh, tone, name, rest, swatch=None, buttons=("Unpair",), hint=""):
    """One copy's line in the list (R20.12): its dot, or the warning glyph for a line that needs a
    look (R20.4), its colour swatch, its name and the rest, and its buttons at the right end; a
    `hint` under it, quiet, where its line is taller (where to see why it refused this computer)."""
    if hint:
        text(p, cx + 56, ly + 30, hint, 11.5, "muted", h=16, w=cw - 200)
        lh = 36   # the line itself on its first 36 px, as the others
    if tone == "warn":
        icon(p, "attention", cx + 20, ly + lh / 2, 14, "warn", 1.7)
    else:
        rect(p, cx + 16, ly + lh / 2 - 4, 8, 8, 4, tone)
    if swatch:
        swatch(cx + 34, ly + lh / 2 - 7, name)
    else:
        rect(p, cx + 34, ly + lh / 2 - 7, 14, 14, 4, CCOL[name], col("#ffffff", 0.25))
    nw = text(p, cx + 56, ly, name, 13, "text", 600, h=lh)
    bx, used = cx + cw - 10, 0
    for b in reversed(buttons):
        bw = tw(b, 12, 600) + 32
        bx -= bw
        button(p, bx, ly + (lh - 26) / 2, b, "ghost", h=26, w=bw, size=12)
        bx -= 8
    runs(p, cx + 56 + nw, ly, rest, 12.5, h=lh, w=bx - (cx + 56 + nw) - 8)


# Studio-PC's copies as S06 draws them (R20.12): each line's state, how far behind, and the lines
# that say why a copy waits: a new key, its clock, too far behind, a newer version
COPIES_S06 = (
    ("warn", "Laptop", [(" · Last seen yesterday · ", "muted"), ("Laptop has a new key. Pair it again.", "warn")]),
    ("faint", "Desktop", [(" · Last seen Dec 9 · 12 changes to send", "muted")]),
    ("warn", "Media-PC", [(" · Online · ", "muted"), ("Media-PC's clock is 3 hours off", "warn")]),
    ("warn", "Attic-PC", [(" · Online · ", "muted"), ("Too far behind: comparing it with this copy", "warn")]),
    ("warn", "Garage-PC", [(" · Online · ", "muted"),
                           ("Garage-PC has a newer version. Update here to keep syncing.", "warn")]),
)


def colour_picker(p, x, y, chosen, hover=None):
    """A swatch's picker (R20.12): the set's colours, two rows of four, the computer's own checked."""
    d, g = 24, 8
    w, h = 4 * d + 3 * g + 24, 2 * d + g + 24
    shadow(p, x, y, w, h, 10, 14)
    rect(p, x, y, w, h, 10, "raised", "borderStrong")
    for i, c in enumerate(PALETTE):
        sx, sy = x + 12 + (i % 4) * (d + g), y + 12 + (i // 4) * (d + g)
        if c == hover:
            rect(p, sx - 3, sy - 3, d + 6, d + 6, 8, None, "text", 1.4)
        rect(p, sx, sy, d, d, 6, c, col("#ffffff", 0.25))
        if c == chosen:
            icon(p, "check", sx + d / 2, sy + d / 2, 14, "#0b0d11", 2.4)
    return w, h


def s06_settings_sync(p):
    """Settings › Sync on Studio-PC (R13.12, R20.6), scrolled down past its first rows to the copies,
    paused: each copy's line with its colour swatch and what it waits on (12 changes to send, a new key,
    a clock off, too far behind, a newer version); the keys refused; Sending and receiving paused,
    with Resume; the speed limit at 5 MB/s; the firewall help. Desktop's swatch clicked, its picker
    open, the pointer on pink. Inset at the foot: the same page on Den-PC, which shares this folder
    with Studio-PC (R20.20): "Synced by Studio-PC" and Sync here."""
    cx, cw, at = sync_page(p, copies=COPIES_S06, refusals=REFUSALS_LIST, h=764, scroll=258, paused=True,
                           speed=5, card="paused")
    sx, sy = at["swatch"]["Desktop"]
    pw_, ph_ = colour_picker(p, sx - 12, sy + 14, CCOL["Desktop"], hover="#f472b6")
    pointer(p, sx - 12 + 12 + 14, sy + 14 + 12 + 32 + 14)   # on pink
    # inset: the row a computer sharing this folder shows while Studio-PC syncs it (R20.20)
    iy = at["end"] + 20
    ih = H - 22 - 14 - iy
    shadow(p, cx - 8, iy, cw + 16, ih, 12, 18)
    rect(p, cx - 8, iy, cw + 16, ih, 12, "bg", "accent", 1.2, dash=[4, 3])
    text(p, cx + 4, iy + 6, "ON DEN-PC, WHICH SHARES THIS MUSIC FOLDER WITH STUDIO-PC", 10, "faint", 700, h=20)
    bw = tw("Sync here", 12.5, 600) + 32
    text(p, cx + 4, iy + 30, "Shared folder", 13.5, "text", 600, w=cw - bw - 24)
    runs(p, cx + 4, iy + 51, [("Synced by Studio-PC. ", "text"),
                              ("This computer sends and receives nothing itself.", "muted")], 12,
         w=cw - bw - 24)
    button(p, cx + cw - bw - 4, iy + 34, "Sync here", "ghost", h=32, w=bw, size=12.5)
    para(p, cx + 4, iy + 80, cw - 8, "Its card's sync icon is faint, its tooltip \"Synced by Studio-PC\" "
         "(L39). Sync here takes the claim at once; Studio-PC stops before its next batch.",
         12, "faint")


def s08_sync_refused(p):
    """Settings › Sync on Laptop, which has a new key, refused by the copies it reached (A8.6, R20.12,
    #178's walk thru of Dec 11, item 1): "Desktop refused this computer", in amber, as told with no
    reason; the pointer on Laptop's swatch, its tooltip. Inset over the rows below, the same line once
    Desktop's owner pressed Explain: the reason, and Pair, which starts pairing with Desktop again
    (R20.10)."""
    cx, cw, at = sync_page(p, me="Laptop", address="192.168.1.41:22718", copies=COPIES_REFUSED, h=764)
    sx, sy = at["swatch"]["Laptop"]
    # inset: Desktop's line explained, over the rows under the list
    iy = at["copies_end"] + 40
    ih = min(at["end"] + 10, H - 30) - iy
    shadow(p, cx - 8, iy, cw + 16, ih, 12, 18)
    rect(p, cx - 8, iy, cw + 16, ih, 12, "bg", "accent", 1.2, dash=[4, 3])
    text(p, cx + 4, iy + 8, "DESKTOP'S LINE WHEN DESKTOP EXPLAINS (ITS EXPLAIN, FOR 10 MINUTES)", 10, "faint",
         700, h=20)
    bh = 62
    rect(p, cx + 4, iy + 36, cw - 8, bh, 10, "surface", "border")
    icon(p, "attention", cx + 24, iy + 36 + 20, 14, "warn", 1.7)
    rect(p, cx + 38, iy + 36 + 13, 14, 14, 4, CCOL["Desktop"], col("#ffffff", 0.25))
    nw = text(p, cx + 60, iy + 36 + 10, "Desktop", 13, "text", 600, h=20)
    bx = cx + cw - 14
    for b in ("Unpair", "Pair"):
        bw = tw(b, 12, 600) + 32
        bx -= bw
        button(p, bx, iy + 36 + 18, b, "ghost", h=26, w=bw, size=12)
        bx -= 8
    runs(p, cx + 60 + nw, iy + 36 + 10, [(" · ", "muted"), ("Desktop refused this computer: it knows this", "warn")],
         12.5, h=20, w=bx - cx - 60 - nw)
    text(p, cx + 60, iy + 36 + 31, "computer by another key. Pair it again.", 12.5, "warn", h=20, w=bx - cx - 68)
    para(p, cx + 4, iy + 36 + bh + 14, cw - 8, "Pair opens the pairing request with Desktop, the same three words on "
         "both (R20.10); Desktop takes this computer's new key in place, keeping its plays and history (R20.12). "
         "Once Explain's 10 minutes are up, the next refusal reads \"Desktop refused this computer\" again.", 12,
         "faint")
    tooltip(p, sx + 14, sy - 44, "Color in Sync's listings")
    pointer(p, sx + 2, sy + 2)


PAIR_W, PAIR_H = 540, 300


def para_h(w, s, size=12, weight=400):
    """The height `para` gives `s` wrapped to `w`, without drawing it."""
    return QFontMetricsF(font(size, weight)).boundingRect(QRectF(0, 0, w, 2000), Qt.TextWordWrap, s).height()


def pair_dialog(p, x, y, same_name=False, who="Desktop", addr="192.168.1.37", words="otter · plank · zesty",
                sub="It gets your whole library and can change it on every computer.", title=None):
    """The pairing request (R20.10): the question, the address it came from on a line of its own
    (a name can't pass for it: the review of S3, finding 13), the three words large and plain, Pair,
    and Cancel as the default button; `same_name`, the line when a paired copy already has that
    name; `title` and `sub`, a computer the cluster knows by another key asking again."""
    w = PAIR_W
    sub_h = para_h(w - 56, sub, 13.5)
    h = PAIR_H + (34 if same_name else 0) + (sub_h - para_h(w - 56, "It gets your whole library.", 13.5))
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "surface", "borderStrong")
    text(p, x + 28, y + 22, title or f"Pair with '{who}'?", 18, "text", 700, w=w - 56)
    icon(p, "computer", x + 36, y + 64, 14, "muted")
    text(p, x + 50, y + 53, f"From {addr}", 13, "muted", h=22, w=w - 78)
    yy = y + 82
    yy += para(p, x + 28, yy, w - 56, sub, 13.5, "#c9cdd8") + 12
    if same_name:
        icon(p, "attention", x + 36, yy + 11, 15, "warn", 1.8)
        text(p, x + 52, yy, f"You already have a computer named {who}. Is this a new one?", 13, "warn", 600,
             w=w - 80, h=22)
        yy += 34
    rect(p, x + 28, yy, w - 56, 96, 12, "bg", "border")
    text(p, x + 28, yy + 10, words, 32, "text", 700, w=w - 56, h=52, align="center")
    text(p, x + 28, yy + 64, f"{who} shows the same three words", 12, "muted", w=w - 56, h=20, align="center")
    fy = y + h - 74
    line(p, x, fy, x + w, fy, "border")
    cw = button(p, x + w - 28 - 110, fy + 17, "Cancel", "primary", w=110, h=40)   # the default button
    button(p, x + w - 28 - cw - 12 - 100, fy + 17, "Pair", "ghost", w=100, h=40)
    return h


REKEY = {"who": "Laptop", "addr": "192.168.1.41", "words": "bison · amber · quote",
         "title": "Pair 'Laptop' again?", "sub": "It has a new key."}


def x09_pair_request(p):
    """The pairing request over the library (R20.10), at any time: "Pair with 'Desktop'?", "From
    192.168.1.37" on its own line, what pairing means, the three words, Cancel the default; beside
    it, smaller, the same dialog when a
    paired copy is already named Desktop, and when a computer the cluster knows by another key asks
    again."""
    l01_albums(p, sync="synced")
    rect(p, 0, 0, W, H, 0, col("scrim", 0.62))
    x, y = 150, (H - PAIR_H) / 2   # left of the middle, to leave the insets room
    pair_dialog(p, x, y)
    k, ix = 0.62, x + PAIR_W + 64
    rekey_h = pair_dialog_h(**REKEY)
    for iy, ih, label, draw in (
            (92, PAIR_H + 34, "WITH A COMPUTER OF THAT NAME PAIRED ALREADY", lambda q: pair_dialog(q, 0, 0, same_name=True)),
            (92 + (PAIR_H + 34) * k + 74, rekey_h, "A COMPUTER KNOWN BY ANOTHER KEY", lambda q: pair_dialog(q, 0, 0, **REKEY))):
        rect(p, ix - 12, iy - 40, PAIR_W * k + 24, ih * k + 52, 12, "bg", "accent", 1.2, dash=[4, 3])
        text(p, ix + 2, iy - 33, label, 10, "faint", 700, h=20)
        zoomed(p, ix, iy, (0, 0, PAIR_W, ih), draw, k)


def pair_dialog_h(**kw):
    img = QImage(8, 8, QImage.Format_RGB32)
    q = QPainter(img)
    try:
        return pair_dialog(q, 0, 0, **kw)
    finally:
        q.end()


# ------------------------------------------------------------------ the pairing panel (R20.10, R20.11)
PANEL_DW = 520   # the panel's width
WORDS = "maple · drift · onion"


def status_h(w, st):
    return 34 + para_h(w - 64, st[2], 12.5) + 14 if st[2] else 46


def status_box(p, x, y, w, st):
    """What the pairing came to, in the panel: its glyph by its tone, its words and what follows."""
    tone, title, sub = st
    h = status_h(w, st)
    fill, stroke, ic, fg = {"warn": ("warnSoft", col("warn", 0.4), "attention", "warn"),
                            "ok": ("okSoft", col("ok", 0.4), "check", "ok"),
                            "wait": ("raised", "border", "sync", "accentHi"),
                            "ask": ("accentSoft", col("accent", 0.45), "merge", "accentHi")}[tone]
    rect(p, x, y, w, h, 10, fill, stroke)
    icon(p, ic, x + 22, y + 23, 15, fg, 1.8)
    text(p, x + 42, y + 12, title, 13.5, "text", 600, h=22, w=w - 56)
    if sub:
        para(p, x + 42, y + 36, w - 64, sub, 12.5, "#c9cdd8")
    return h


def pair_panel_h(words=None, status=None, **_):
    return 92 + (112 if words else 0) + (status_h(PANEL_DW - 56, status) + 16 if status else 0) + 74


def pair_panel(p, x, y, who="Desktop", addr="192.168.1.37", words=None, status=None,
               buttons=(("Cancel", "ghost"), ("Pair", "primary")), press=None, paired=False):
    """The pairing panel (R20.10, S09): the computer picked and its address, the three words and
    what to check, then what the pairing came to (`status`: its tone, words and what follows), and
    its buttons, the last the default. Returns its height and where its buttons are."""
    w, h = PANEL_DW, pair_panel_h(words, status)
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "surface", "borderStrong")
    text(p, x + 28, y + 22, f"Pair with {who}", 18, "text", 700, w=w - 56)
    icon(p, "computer", x + 36, y + 70, 15, "accentHi")
    nw = text(p, x + 52, y + 58, who, 13, "text", 600, h=24)
    tx = x + 52 + nw + text(p, x + 52 + nw, y + 58, f" · {addr}", 12.5, "muted", h=24)
    if paired:
        chip(p, tx + 10, y + 59, "Paired", "ok", "okSoft", 22)
    yy = y + 92
    if words:
        rect(p, x + 28, yy, w - 56, 96, 12, "bg", "border")
        text(p, x + 28, yy + 10, words, 30, "text", 700, w=w - 56, h=52, align="center")
        text(p, x + 28, yy + 64, f"Check that {who} shows the same three words, then press Pair on both.", 12,
             "muted", w=w - 56, h=20, align="center")
        yy += 112
    if status:
        yy += status_box(p, x + 28, yy, w - 56, status) + 16
    fy = y + h - 74
    line(p, x, fy, x + w, fy, "border")
    at = {}
    bx = x + w - 28
    for label, kind in reversed(buttons):
        bw = max(100, tw(label, 13, 600) + 40)
        bx -= bw
        button(p, bx, fy + 17, label, kind, w=bw, h=40)
        at[label] = (bx + bw / 2, fy + 37)
        bx -= 12
    if press:
        pointer(p, at[press][0] + 4, at[press][1] + 4)
    return h, at


def panel_inset(p, x, y, k, label, **kw):
    """A smaller pairing panel in a dashed frame under its label; returns the frame's height."""
    h = pair_panel_h(**kw)
    rect(p, x - 12, y - 34, PANEL_DW * k + 24, h * k + 46, 12, "bg", "accent", 1.2, dash=[4, 3])
    text(p, x + 2, y - 28, label, 10, "faint", 700, h=20, w=PANEL_DW * k)
    zoomed(p, x, y, (0, 0, PANEL_DW, h), lambda q: pair_panel(q, 0, 0, **kw), k)
    return h * k + 46


WAITING = {"words": WORDS, "status": ("wait", "Waiting for Desktop to press Pair", ""), "buttons": (("Cancel", "ghost"),)}
PAIRED = {"status": ("ok", "Paired with Desktop: 212 GB needed, 640 GB free", "The library arrives an album at a time."),
          "buttons": (("Done", "primary"),), "paired": True}
LAPTOP_FOUND = (("Desktop", "192.168.1.37", None, True), ("Studio-PC", "192.168.1.20", None, False),
                ("Media-PC", "10.8.0.6:22718", "Added", False))
LAPTOP_PAGE = {"me": "Laptop", "address": "192.168.1.41:22718", "copies": (), "own": False, "card": None}


def s09_sync_pairing(p):
    """The pairing panel on the computer where Find computers was pressed (R20.10, R20.11): Laptop,
    its folder empty and not yet paired, picked Desktop from what Find computers found; the three
    words, the pointer on Pair. Beside it, smaller, the panel once Pair is pressed, waiting for
    Desktop's, and once both pressed it, paired, with the room line beside "Paired"."""
    sync_page(p, found=LAPTOP_FOUND, **LAPTOP_PAGE)
    rect(p, 0, 0, W, H, 0, col("scrim", 0.55))
    h = pair_panel_h(words=WORDS)
    pair_panel(p, 70, (H - h) / 2, words=WORDS, press="Pair")
    k, ix = 0.78, 70 + PANEL_DW + 70
    y = 120
    y += panel_inset(p, ix, y, k, "PAIR PRESSED HERE: WAITING FOR DESKTOP", **WAITING) + 40
    panel_inset(p, ix, y, k, "BOTH PRESSED PAIR: PAIRED, WITH ROOM", **PAIRED)


ENDINGS = (   # what ends a pairing, as the panel says it (R20.10, R20.11), each closed by Close
    ("THE WORDS DIDN'T MATCH", ("warn", "The words didn't match", "Nothing changed. Pair again for new words.")),
    ("DESKTOP PRESSED CANCEL", ("warn", "Desktop canceled", "Nothing changed.")),
    ("NO ANSWER IN A MINUTE", ("warn", "Desktop didn't answer", "Nothing changed.")),
    ("DESKTOP PAIRING WITH ANOTHER", ("warn", "Desktop is busy.", "Press Find computers there and pick this computer.")),
    ("NO ANSWER AT ITS ADDRESS", ("warn", "Couldn't reach Desktop.", "Press Find computers there.")),
    ("NOT ENOUGH ROOM HERE", ("warn", "212 GB needed, 180 GB free", "There isn't room here for Desktop's library. "
                              "Nothing was written.")),
    ("THIS LIBRARY IN ANOTHER CLUSTER", ("warn", "This folder's library syncs with other computers.",
                                         "Unpair it there first.")),
)


def s10_sync_pairing_ended(p):
    """The pairing panel's endings (R20.10, R20.11) on Laptop, each with Close and nothing changed on
    either computer: the words didn't match, Desktop cancelled or didn't answer, Desktop busy,
    Desktop not reached, no room for Desktop's library, a library in another cluster. A folder holding
    another library isn't an ending: it asks to combine (S13)."""
    sync_page(p, found=LAPTOP_FOUND, **LAPTOP_PAGE)
    rect(p, 0, 0, W, H, 0, col("scrim", 0.94))
    k, cols = 0.7, 3
    cw_ = PANEL_DW * k
    gx = (W - cols * cw_) / (cols + 1)
    row_y = [62, 0, 0]
    tallest = max(pair_panel_h(status=st) for _, st in ENDINGS)
    for r in (1, 2):
        row_y[r] = row_y[r - 1] + tallest * k + 64
    for i, (label, st) in enumerate(ENDINGS):
        r, c = divmod(i, cols)
        panel_inset(p, gx + c * (cw_ + gx), row_y[r], k, label, status=st, buttons=(("Close", "primary"),))
    x, y = gx + (cw_ + gx), row_y[2]
    para(p, x, y, cw_, "Each ends the pairing on both computers. The other computer's request closes, saying the "
         "same where it applies: the room's sizes, or \"Laptop's library syncs with other computers.\" A folder "
         "holding another library asks to combine instead (S13).", 12.5, "#c9cdd8")


UNPAIRED = ("Desktop unpaired this computer on Dec 11",
            "It no longer syncs with the others. The music stays here; Find computers pairs it again.")
LEFT = ("This computer left sync on Dec 11", "The music stays here; Find computers pairs it again.")


ASK_SUB = "Songs on one side go to the other; songs that differ are listed to settle."
ASK_L = ("ask", "Desktop's library and this one will become one", f"1,020 songs here, 1,412 there. {ASK_SUB}")
COMBINE_TIP = "Make one library of the two, on every computer"
PAIRED_L = ("ok", "Paired with Desktop", "Comparing 1,020 songs here with 1,412 there. Songs that differ are "
            "listed in Needs attention.")
PAIRED_D = ("ok", "Paired with Laptop", "Comparing 1,412 songs here with 1,020 there. Songs that differ are "
            "listed in Needs attention.")


def request_done_h(status):
    return 56 + status_h(PAIR_W - 56, status) + 16 + 74


def request_done(p, x, y, status, who="Laptop"):
    """The request (X09) once its pairing came to something: its title, what it came to in the
    panel's box, and Done."""
    w, h = PAIR_W, request_done_h(status)
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "surface", "borderStrong")
    text(p, x + 28, y + 22, f"Pair with {who}", 18, "text", 700, w=w - 56)
    status_box(p, x + 28, y + 56, w - 56, status)
    fy = y + h - 74
    line(p, x, fy, x + w, fy, "border")
    button(p, x + w - 28 - 100, fy + 17, "Done", "primary", w=100, h=40)


def s13_sync_combine(p):
    """The first pairing of two different libraries (R20.22, A8.8, #179 and #180's decision 11), on
    Laptop, which asked: both pressed Pair, so the panel asks Laptop alone, "Desktop's library and
    this one will become one" with both song counts, Cancel and Combine, the pointer on Combine and
    its tooltip. Beside it, smaller: Combine pressed, paired and comparing; and Desktop's request,
    which showed the words and Pair as X09 draws it, once paired, saying the same of its side."""
    sync_page(p, found=LAPTOP_FOUND, **LAPTOP_PAGE)
    rect(p, 0, 0, W, H, 0, col("scrim", 0.55))
    h = pair_panel_h(status=ASK_L)
    px, py = 70, (H - h) / 2 - 20
    _, at = pair_panel(p, px, py, status=ASK_L, buttons=(("Cancel", "ghost"), ("Combine", "primary")),
                       press="Combine")
    bx, by = at["Combine"]
    tooltip(p, bx + 50 - tw(COMBINE_TIP, 12) - 24, by + 28, COMBINE_TIP)
    k, ix = 0.78, 70 + PANEL_DW + 70
    y = 120
    y += panel_inset(p, ix, y, k, "COMBINE PRESSED: PAIRED, COMPARING", status=PAIRED_L,
                     buttons=(("Done", "primary"),), paired=True) + 40
    rh = request_done_h(PAIRED_D)
    rect(p, ix - 12, y - 34, PAIR_W * k + 24, rh * k + 46, 12, "bg", "accent", 1.2, dash=[4, 3])
    text(p, ix + 2, y - 28, "ON DESKTOP: ITS REQUEST (X09), ONCE PAIRED", 10, "faint", 700, h=20, w=PAIR_W * k)
    zoomed(p, ix, y, (0, 0, PAIR_W, rh), lambda q: request_done(q, 0, 0, PAIRED_D), k)


def s11_sync_unpaired(p):
    """Settings › Sync on Laptop once Desktop unpaired it (R20.12): the notice in the list's place,
    the pointer on its ×, its tooltip; no Unpair this computer, as it isn't paired. Inset, the notice
    after Unpair this computer, and the card with no sync icon."""
    cx, cw, at = sync_page(p, me="Laptop", address="192.168.1.41:22718", copies=(), own=False, notice=UNPAIRED,
                           card=None)
    iy = at["copies_end"] + 46
    ih = 196
    shadow(p, cx - 8, iy, cw + 16, ih, 12, 18)
    rect(p, cx - 8, iy, cw + 16, ih, 12, "bg", "accent", 1.2, dash=[4, 3])
    text(p, cx + 4, iy + 8, "AFTER UNPAIR THIS COMPUTER, ITS NOTICE INSTEAD", 10, "faint", 700, h=20)
    nh = 60
    rect(p, cx + 4, iy + 34, cw - 8, nh, 10, "warnSoft", col("warn", 0.4))
    icon(p, "attention", cx + 26, iy + 34 + 21, 15, "warn", 1.7)
    text(p, cx + 46, iy + 34 + 10, LEFT[0], 13.5, "text", 600, h=22, w=cw - 100)
    text(p, cx + 46, iy + 34 + 33, LEFT[1], 12, "#c9cdd8", h=18, w=cw - 80)
    icon(p, "close", cx + cw - 24, iy + 34 + 20, 12, "muted")
    text(p, cx + 4, iy + 108, "ITS CARD: NO SYNC ICON", 10, "faint", 700, h=20)
    zoomed(p, cx + 4, iy + 130, (CARD[0] - 4, CARD[1] - 4, CARD[2] + 8, CARD[3] + 8),
           lambda q: sidebar(q, "Albums", fold=True, sync=None), 0.85)
    para(p, cx + 4 + (CARD[2] + 8) * 0.85 + 20, iy + 134, cw - (CARD[2] + 8) * 0.85 - 36,
         "Each notice lasts across restarts until its × closes it, and goes once this computer is paired again.", 12,
         "faint")
    xx, xy = at["close"]
    tooltip(p, xx - tw("Close", 12) - 10, xy + 18, "Close")
    pointer(p, xx + 2, xy + 3)


def confirm(p, x, y, w, title, words, action="Unpair"):
    """A question before an action (R20.12): its title, what follows, the action and Cancel, the
    default."""
    h = 64 + para_h(w - 56, words, 13.5) + 24 + 74
    shadow(p, x, y, w, h, 16, 28)
    rect(p, x, y, w, h, 16, "surface", "borderStrong")
    text(p, x + 28, y + 22, title, 18, "text", 700, w=w - 56)
    para(p, x + 28, y + 60, w - 56, words, 13.5, "#c9cdd8")
    fy = y + h - 74
    line(p, x, fy, x + w, fy, "border")
    cw = button(p, x + w - 28 - 110, fy + 17, "Cancel", "primary", w=110, h=40)   # the default button
    button(p, x + w - 28 - cw - 12 - 100, fy + 17, action, "ghost", w=100, h=40)
    return h


def s12_sync_unpair(p):
    """The questions Unpair asks first (R20.12), over Settings › Sync on Laptop: Unpair this computer's,
    naming the computers it stops syncing with, and a copy's line's, saying it takes that computer out
    of sync on every copy."""
    sync_page(p, me="Laptop", address="192.168.1.41:22718",
              copies=(("ok", "Desktop", [(" · Online", "muted")]), ("ok", "Studio-PC", [(" · Online", "muted")]),
                      ("faint", "Media-PC", [(" · Last seen yesterday", "muted")])))
    rect(p, 0, 0, W, H, 0, col("scrim", 0.72))
    w = 470
    for x, label, title, words in (
            (60, "UNPAIR THIS COMPUTER", "Unpair this computer?",
             "It stops syncing with Desktop, Studio-PC and Media-PC. The music stays here."),
            (W - 60 - w, "UNPAIR ON MEDIA-PC'S LINE", "Unpair Media-PC?",
             "It takes Media-PC out of sync on every copy. The music stays on Media-PC.")):
        y = 300
        rect(p, x - 14, y - 40, w + 28, 260, 12, "bg", "accent", 1.2, dash=[4, 3])
        text(p, x, y - 33, label, 10, "faint", 700, h=20)
        confirm(p, x, y, w, title, words)


def x10_first_run_pair(p):
    """The first start's last step (R20.10), the music folder chosen (X01): "Have MusiKata on another
    computer?…" with Find computers and Not now; under it, what Find computers found, Laptop picked;
    then, smaller, the pairing panel as S09 draws it: the words, waiting for Laptop, and paired."""
    window(p)
    window_buttons(p, pin_state=None)  # no player yet: no pin
    g = QRadialGradient(W / 2, 200, 520)
    g.setColorAt(0, col("accent", 0.16)); g.setColorAt(1, col("accent", 0.0))
    rect(p, 0, 0, W, H, 0, g)
    cw_ = tw("~/Music", 12.5, 600) + 66   # the folder chosen in the step before
    rect(p, W / 2 - cw_ / 2, 26, cw_, 28, 14, "surface", "border")
    icon(p, "folder", W / 2 - cw_ / 2 + 18, 40, 14, "accentHi")
    text(p, W / 2 - cw_ / 2 + 32, 26, "~/Music", 12.5, "text", 600, h=28)
    icon(p, "check", W / 2 + cw_ / 2 - 18, 40, 13, "ok", 2)
    rect(p, W / 2 - 26, 66, 52, 52, 16, grad(0, 66, 0, 118, [(0, "cyan"), (0.55, "accent"), (1, "pink")]))
    for i, hh in enumerate((10, 21, 30, 16, 24, 12)):
        rect(p, W / 2 - 17 + i * 6.4, 92 - hh / 2, 3.3, hh, 1.6, "#ffffff")
    text(p, 0, 130, "Have MusiKata on another computer?", 28, "text", 700, w=W, align="center")
    text(p, 0, 172, "Pair with it to keep your library in step.", 15, "muted", w=W, align="center")
    button(p, W / 2 - 180, 210, "Find computers", "primary", "search", w=170, h=38)
    button(p, W / 2 + 10, 210, "Not now", "ghost", w=170, h=38)
    # what Find computers found, a click picks one
    lw, fh = 480, 36
    lx, ly = W / 2 - lw / 2, 266
    found = (("Desktop", "192.168.1.37", False), ("Laptop", "192.168.1.41", True))
    rect(p, lx, ly, lw, len(found) * fh, 10, "surface", "border")
    for i, (name, addr, picked) in enumerate(found):
        fy = ly + i * fh
        if picked:
            rect(p, lx + 4, fy + 3, lw - 8, fh - 6, 7, "sel")
        if i:
            line(p, lx + 12, fy, lx + lw - 12, fy, "border")
        icon(p, "computer", lx + 22, fy + fh / 2, 15, "accentHi" if picked else "muted")
        nw = text(p, lx + 40, fy, name, 12.5, "text", 600, h=fh)
        text(p, lx + 40 + nw, fy, f" · {addr}", 12, "muted", h=fh)
    # the panel, as on the Sync page (S09), with Laptop picked
    lap = {"who": "Laptop", "addr": "192.168.1.41"}
    states = (("LAPTOP PICKED: THE WORDS", {"words": "cedar · quilt · lunar"}),
              ("PAIR PRESSED: WAITING", {"words": "cedar · quilt · lunar",
                                         "status": ("wait", "Waiting for Laptop to press Pair", ""),
                                         "buttons": (("Cancel", "ghost"),)}),
              ("PAIRED: DONE OPENS THE LIBRARY", {"status": ("ok", "Paired with Laptop: 212 GB needed, 640 GB free",
                                                            "The library arrives an album at a time."),
                                                 "buttons": (("Done", "primary"),), "paired": True}))
    k = 0.66
    gx = (W - 3 * PANEL_DW * k) / 4
    for i, (label, kw) in enumerate(states):
        panel_inset(p, gx + i * (PANEL_DW * k + gx), 400, k, label, **lap, **kw)
    text(p, 0, H - 36, "A pairing that ends says why, as S10 draws it, and Close comes back to this step.", 12.5,
         "faint", w=W, align="center")


L39_STATES = (   # the card's other states (R20.7) and their tooltips
    ("look", "Fully synced · 3 to look at"),
    (("sending", 0.62), "Sending to Laptop: 12 changes"),
    ("paused", "Paused"),
    ("stopped", "Stopped: disk nearly full. 18 GB more needed."),
    ("shared", "Synced by Studio-PC"),
    ("newer", "Desktop has a newer version. Update here to keep syncing."),
    ("alone", "No other computer reachable"),
)


def l39_sync_card(p):
    """The music folder's card with its sync icon (R2.1.1, R20.7), an empty folder filling from
    Desktop (R20.18): the green line along the card's bottom, the pointer on the icon and its tooltip;
    Albums scrolled to its end as albums arrive, a whole album at a time in Desktop's folder order.
    Beside it, smaller, the card in its other states with their tooltips."""
    window(p)
    sidebar(p, "Albums", fold=True, sync=("receiving", 1204 / 8310), said="1,204 songs · 98 albums · 7.1 GB")
    header(p, "Albums", "98 albums")
    window_buttons(p)
    x0, y0 = SIDE_W + 28, 76
    cx = x0
    for i, g in enumerate(("All", "Electronic", "Indie Rock", "Soul", "Jazz", "More…")):
        on = i == 0
        cx += chip(p, cx, y0, g, "text" if on else "muted", "accentSoft" if on else "surface", 28,
                   border=None if on else "border", size=12, weight=600 if on else 500) + 8
    cols, card, _h, across, down = grid(W - SIDE_W, "small")
    x0 += 4
    arrived = sorted(ALBUMS[:14], key=lambda a: (a[0], a[2]))   # the last 14 of 98 arrived, by artist
    p.save()
    p.setClipRect(QRectF(SIDE_W, y0 + 40, W - SIDE_W, H - BAR_H - y0 - 40))
    y = y0 + 60 - 140   # scrolled to the end: the first row's foot, then two rows
    for i, (artist, album, year, genre, seed, n) in enumerate(arrived):
        r, c = divmod(i, cols)
        x, yy = x0 + c * across, y + r * down
        art(p, x, yy, card, seed)
        text(p, x, yy + card + 8, album, 13.5, "text", 600, w=card)
        text(p, x, yy + card + 28, f"{artist} · {year}", 12, "muted", w=card)
    p.restore()
    # beside it, smaller: the card's other states, each with its tooltip
    ix, iy, iw = SIDE_W + 28 + 2 * across + 20, H - BAR_H - 10 - 362, 0
    iw = W - 20 - ix
    ih = H - BAR_H - 10 - iy
    rect(p, ix, iy, iw, ih, 12, "bg", "accent", 1.2, dash=[4, 3])
    text(p, ix + 16, iy + 8, "THE CARD'S OTHER STATES, SMALLER, WITH THEIR TOOLTIPS", 10, "faint", 700, h=20)
    k = 0.62
    for i, (state, words) in enumerate(L39_STATES):
        sy = iy + 34 + i * 45
        zoomed(p, ix + 16, sy, CARD, lambda q, s_=state: sidebar(q, "Albums", sync=s_), k)
        tooltip(p, ix + 16 + CARD[2] * k + 14, sy + (CARD[3] * k - 30) / 2, words)
    # the pointer on the sync icon, its tooltip above the card
    sx, sy = SIDE_W - 62, CARD[1] + 19
    tooltip(p, 40, CARD[1] - 40, "Receiving from Desktop: 1,204 of 8,310 songs · 41 GB to go")
    nowbar(p, playing=False)
    pointer(p, sx + 2, sy + 3)


# ------------------------------------------------------------------ Sync's listings (R20.23), as #176 decided
# Needs attention with Sync chosen: a grid of problems, one a row in words with the pills of the computers
# involved, and the selected problem's panel docked at the window's right. Drawn as the conflict frames
# draw it (docs/mockups/conflicts, conflicts.py), whose grid, pills, pin and panel these are.
# each computer's own colour, set by its swatch on the Sync page (R20.12): distinct in the dark theme, none
# of them the red of errors or the green of progress
CCOL = {"Desktop": "#60a5fa", "Laptop": "#f59e0b", "Media-PC": "#c084fc", "Studio-PC": "#2dd4bf",
        "Attic-PC": "#f472b6", "Garage-PC": "#a3e635"}
# the set a swatch's picker offers (R20.12): the defaults in turn, kept apart in both themes (R6.2)
PALETTE = ("#60a5fa", "#f59e0b", "#c084fc", "#2dd4bf", "#f472b6", "#a3e635", "#e5e7eb", "#d4a373")
COMPS = tuple(CCOL)
SYNC_PW = 372   # the panel's width


def wrap(s, size, w, weight=400):
    """`s` cut into lines no wider than `w`, at spaces."""
    out, cur = [], ""
    for word in s.split(" "):
        t = (cur + " " + word) if cur else word
        if cur and tw(t, size, weight) > w:
            out.append(cur)
            cur = word
        else:
            cur = t
    return out + [cur]


def cpill(p, x, y, comp):
    """A computer's pill: its name in its own colour on a soft fill of it; returns its width."""
    w = tw(comp, 11, 600) + 16
    rect(p, x, y, w, 20, 10, col(CCOL[comp], 0.16), col(CCOL[comp], 0.5))
    text(p, x, y, comp, 11, CCOL[comp], 600, w=w, h=20, align="center")
    return w


def pills_w(comps):
    return sum(tw(c, 11, 600) + 16 for c in comps) + 5 * max(0, len(comps) - 1)


def pills(p, x_right, y, comps):
    x = x_right - pills_w(comps)
    for c in comps:
        x += cpill(p, x, y, c) + 5


def here_pin(p, cx, cy, color="accentHi"):
    """This computer's own choice: a map pin, its point at the foot."""
    d = QPainterPath()
    d.moveTo(cx, cy + 7)
    d.cubicTo(cx - 2.5, cy + 3.5, cx - 5.5, cy + 0.5, cx - 5.5, cy - 2.5)
    d.arcTo(QRectF(cx - 5.5, cy - 8, 11, 11), 180, -180)
    d.cubicTo(cx + 5.5, cy + 0.5, cx + 2.5, cy + 3.5, cx, cy + 7)
    p.setPen(Qt.NoPen)
    p.setBrush(col(color))
    p.drawPath(d)
    rect(p, cx - 2, cy - 4.5, 4, 4, 2, "bg")


def V(s):
    return ("text", s)


def STARS(n):
    return ("stars", n)


def PLACE(s):
    return ("place", s)


def FILE(name, details):
    return ("file", name, details)


def COVER(seed, details):
    return ("cover", seed, details)


TRASH = ("trash",)


def sprob(song, words, rows=(), artist="Lumen Drift", file="", seed=11, kind="Changed", mark="radio", now=(),
          also=(), head=None, comps=None, latest=(), title=None, sub=None, note=None, glyph="computer"):
    """A sync problem: its grid row (the song, `words`, the pills of the computers involved) and its
    panel: a row per distinct value, (value, the computers that chose it[, a line under it]); `now`,
    the rows checked as it opens (what every computer holds now); `also`, the song's other problems;
    `latest`, the computers latest first, for the rows' order; `title`, `sub`, the panel's top where
    it isn't a song's; `note`, a line above Apply."""
    rows = [r if len(r) > 2 else (r[0], r[1], None) for r in rows]
    if comps is None:
        comps = tuple(c for c in COMPS if any(c in r[1] for r in rows))
    return dict(song=song, artist=artist, words=words, rows=rows, file=file, seed=seed, kind=kind, mark=mark,
                now=set(now), also=tuple(also), head=head or words, comps=comps, latest=tuple(latest),
                title=title, sub=sub, note=note, glyph=glyph)


def sgrid_lines(P, w):
    """A grid row's words, wrapped, and where its pills go: beside the title (0), beside the words'
    last line (1) or on a line of their own (2), one line (-1) when it all fits; the row's height."""
    inner = w - 28
    title_w = tw(P["song"], 13, 600) + (tw(" · " + P["artist"], 12.5) if P["artist"] else 0)
    if title_w + (tw(": " + P["words"], 12.5) if P["words"] else 0) + 16 + pills_w(P["comps"]) <= inner:
        return [], -1, 40
    words = wrap(P["words"], 12.5, inner)
    pw_ = pills_w(P["comps"])
    at = 0 if title_w + 12 + pw_ <= inner else 1 if tw(words[-1], 12.5) + 12 + pw_ <= inner else 2
    return words, at, 8 + 20 + 19 * len(words) + (24 if at == 2 else 0) + 8


def sync_grid(p, x, y, w, rows, sel, more=0):
    """Needs attention's grid of sync problems, one a row: the song, then the problem in words, the
    pills of the computers involved at the row's right; `sel` highlighted; then "…and `more` more".
    Returns its height."""
    gh = 6 + sum(sgrid_lines(P, w)[2] for P in rows) + (26 if more else 0) + 6
    rect(p, x, y, w, gh, 12, "surface", "border")
    ry = y + 6
    for i, P in enumerate(rows):
        words, at, rh = sgrid_lines(P, w)
        if P is sel:
            rect(p, x + 5, ry + 1, w - 10, rh - 2, 8, "sel", "accent")
        elif i and rows[i - 1] is not sel:
            line(p, x + 12, ry - 0.5, x + w - 12, ry - 0.5, "border")
        if at == -1:
            tx = x + 14 + text(p, x + 14, ry + 10, P["song"], 13, "text", 600, h=20)
            if P["artist"]:
                tx += text(p, tx, ry + 10, " · " + P["artist"], 12.5, "muted", h=20)
            if P["words"]:
                text(p, tx, ry + 10, ": " + P["words"], 12.5, "#c9cdd8", h=20)
            pills(p, x + w - 14, ry + 10, P["comps"])
        else:
            tx = x + 14 + text(p, x + 14, ry + 8, P["song"], 13, "text", 600, h=20)
            if P["artist"]:
                text(p, tx, ry + 8, " · " + P["artist"], 12.5, "muted", h=20)
            for j, ln in enumerate(words):
                text(p, x + 14, ry + 28 + 19 * j, ln, 12.5, "#c9cdd8", h=19, w=w - 28)
            py = ry + 8 if at == 0 else ry + 28 + 19 * (len(words) - 1) if at == 1 else ry + 28 + 19 * len(words) + 2
            pills(p, x + w - 14, py, P["comps"])
        ry += rh
    if more:
        text(p, x + 14, ry, f"…and {more:,} more", 12.5, "accentHi", 600, h=24)
    return gh


def sync_chips(p, x, y, w, n, others=(("Names", 3), ("Albums", 3))):
    """Needs attention's chips, each its word and its count (R2.8), All the others' sum; Sync's `n`
    chosen, with its ▾ (its menu: All and each kind). On one line, as attention_filters's. Returns
    where the grid starts and the Sync chip's place."""
    chips = [("All", n + sum(k for _, k in others))] + list(others)
    cx = x
    for nm, k in chips:
        cx += chip(p, cx, y, chip_label(nm, k), "muted", "surface", 28, border="border", size=12, weight=500) + 8
    lab = chip_label("Sync", n)
    cw = tw(lab, 12, 600) + 38
    rect(p, cx, y, cw, 28, 14, "accentSoft")
    text(p, cx + 10, y, lab, 12, "text", 600, h=28)
    icon(p, "chev_down", cx + cw - 15, y + 14, 11, "accentHi", 1.9)
    return y + 38, (cx, cw)


def first_w(v):
    k = v[0]
    return (tw(v[1], 13, 600) if k == "text" else 5 * 13.5 if k == "stars" else tw(v[1], 12.5) if k == "place"
            else tw(v[1], 12.5, 600) if k == "file" else 48 + tw(v[2], 11.5) if k == "cover"
            else 18 + tw("Moved to trash", 12.5))


def prow(r, w):
    """A panel row's lines under its value and whether its pills go beside the value's first line;
    its height."""
    v, comps, sub = r
    subs = wrap(sub, 11.5, w - 64) if sub else []
    side = 54 + first_w(v) + 12 + pills_w(comps) + 10 <= w
    n = 1 + (v[0] in ("file", "cover")) + len(subs) + (0 if side or not comps else 1)
    return subs, side, 14 + 20 * n


def spanel_h(P, w):
    iw = w - 36
    rows = sum(prow(r, iw)[2] + 6 for r in P["rows"])
    heads = len(wrap(P["head"], 13.5, iw - 24, 700))
    notes = len(wrap(P["note"], 12, iw)) * 18 + 6 if P["note"] else 0
    return 16 + 66 + 10 + 32 + 20 * (heads - 1) + rows + (26 if P["also"] else 0) + notes + 10 + 32 + 16


def svalue(p, x, y, v):
    """A value drawn as what it is (stars, a folder link, a file with ▶, the trash glyph), its first
    line's box at (x, y, ..., 20)."""
    k = v[0]
    if k == "text":
        text(p, x, y, v[1], 13, "text", 600, h=20)
    elif k == "stars":
        stars(p, x, y + 10, v[1])
    elif k == "place":
        fw = text(p, x, y, v[1], 12.5, "accentHi", h=20)
        line(p, x, y + 17.5, x + fw, y + 17.5, col("accentHi", 0.45), 1)
    elif k == "file":
        text(p, x, y, v[1], 12.5, "text", 600, h=20)
        icon(p, "play", x + 6, y + 30, 11, "accent")
        text(p, x + 16, y + 20, v[2], 11.5, "muted", h=20)
    elif k == "trash":
        icon(p, "trash", x + 7, y + 10, 14, "muted")
        text(p, x + 20, y, "Moved to trash", 12.5, "text", h=20)
    elif k == "cover":   # a cover as its thumbnail, its size beside it
        art(p, x, y, 38, v[1], 5)
        text(p, x + 48, y + 9, v[2], 11.5, "muted", h=20)


def row_order(P, screen):
    """The panel's rows in the owner's order: the pinned row (this computer's own choice) first, then
    the rows held now, then the rest, the latest change first."""
    here = {i for i, r in enumerate(P["rows"]) if screen in r[1]}

    def rank(i):
        late = [P["latest"].index(c) for c in P["rows"][i][1] if c in P["latest"]]
        return (0 if i in here else 1 if i in P["now"] else 2, min(late) if late else len(COMPS), i)
    return sorted(range(len(P["rows"])), key=rank), here


def sync_panel(p, x, y, w, P, screen, h=None):
    """The selected problem's panel: the song at the top, the problem, a row per distinct value (its
    mark, checked where it is what every computer holds now; the pin on `screen`'s own choice, beside
    its own pill; the value; the pills of the computers that chose it), the song's other problems as
    "Also:" links, Apply, dimmed while nothing is chosen. Docked at full height `h`, else a card."""
    ph = h or spanel_h(P, w)
    if h:
        rect(p, x, y, w, ph, 0, "side")
        line(p, x + 0.5, y, x + 0.5, y + ph, "border")
    else:
        rect(p, x, y, w, ph, 12, "side", "borderStrong")
    ix, iw = x + 18, w - 36
    yy = y + 16
    if P["seed"] is not None:
        art(p, ix, yy, 52, P["seed"], 7)
    else:
        rect(p, ix, yy, 52, 52, 7, "raised", "borderStrong")
        icon(p, P["glyph"], ix + 26, yy + 26, 22, "muted")
    text(p, ix + 64, yy, P["title"] or P["song"], 15, "text", 700, h=22, w=iw - 64)
    text(p, ix + 64, yy + 22, P["sub"] or P["artist"], 12, "muted", h=18, w=iw - 64)
    text(p, ix + 64, yy + 40, P["file"], 11.5, "faint", h=16, w=iw - 64, mono=P["title"] is None)
    yy += 66
    line(p, ix, yy + 0.5, ix + iw, yy + 0.5, "border")
    yy += 10
    icon(p, "attention", ix + 8, yy + 11, 14, "warn", 1.8)
    heads = wrap(P["head"], 13.5, iw - 24, 700)
    for j, ln in enumerate(heads):
        text(p, ix + 24, yy + 20 * j, ln, 13.5, "text", 700, h=22, w=iw - 24)
    yy += 32 + 20 * (len(heads) - 1)
    order, here = row_order(P, screen)
    for i in order:
        r = P["rows"][i]
        subs, side, rh = prow(r, iw)
        v, comps, _ = r
        on = i in P["now"]
        rect(p, ix, yy, iw, rh, 9, "accentSoft" if on else "surface", "accent" if on else "border")
        (checkbox if P["mark"] == "check" else radio)(p, ix + 12, yy + 9, on)
        if i in here:
            here_pin(p, ix + 41, yy + 17)
        svalue(p, ix + 54, yy + 7, v)
        ly = yy + 7 + 20 * (1 + (v[0] in ("file", "cover")))
        for s_ in subs:
            text(p, ix + 54, ly, s_, 11.5, "faint", h=20, w=iw - 64)
            ly += 20
        if comps:
            pills(p, ix + iw - 10, yy + 7 if side else ly, comps)
        yy += rh + 6
    if P["also"]:
        ax = ix + text(p, ix, yy, "Also: ", 12, "faint", h=22)
        for j, a in enumerate(P["also"]):
            if j:
                ax += text(p, ax, yy, "  ·  ", 12, "faint", h=22)
            fw = text(p, ax, yy, a, 12, "accentHi", h=22, w=ix + iw - ax)
            line(p, ax, yy + 18, ax + fw, yy + 18, col("accentHi", 0.45), 1)
            ax += fw
        yy += 26
    if P["note"]:
        for ln in wrap(P["note"], 12, iw):
            text(p, ix, yy, ln, 12, "muted", h=18, w=iw)
            yy += 18
        yy += 6
    by = y + ph - 16 - 32 if h else yy + 10
    bw = tw("Apply", 12.5, 600) + 32
    if not P["now"]:
        p.setOpacity(0.4)
    button(p, ix + iw - bw, by, "Apply", "primary", h=32, w=bw, size=12.5)
    p.setOpacity(1)
    return ph


def sync_window(p, rows, sel, screen, n, more=0, sync="look"):
    """Needs attention with Sync chosen in the app's window, `sel`'s panel docked at its right.
    Returns the grid's left, width and foot, and the Sync chip's place."""
    x1 = W - SYNC_PW
    window(p)
    sidebar(p, "Needs attention", attention=f"{n + 6:,}", sync=sync)
    header(p, "Needs attention", None, x1=x1, toggles=False, sort=None, search="Search", search_w=32)
    x0 = SIDE_W + 28
    gw = x1 - x0 - 28
    gy, at = sync_chips(p, x0, 72, gw, n)
    gh = sync_grid(p, x0, gy, gw, rows, sel, more)
    py = 52
    sync_panel(p, x1, py, SYNC_PW, sel, screen, h=H - BAR_H - py)
    window_buttons(p)
    nowbar(p)
    return x0, gw, gy + gh, at


def inset_panel(p, x, y, label, P, screen, k=0.72):
    """Beside the window's own, smaller: `P`'s panel had its row been the one selected."""
    text(p, x + 2, y, label, 10.5, "faint", 700, h=18)
    ph = spanel_h(P, SYNC_PW)
    zoomed(p, x, y + 22, (0, 0, SYNC_PW, ph), lambda q: sync_panel(q, 0, 0, SYNC_PW, P, screen), k)


L40_FILES = sprob("Glass Harbor", "Two files for one song",
                  [(FILE("01 Glass Harbor (Laptop).flac", "5:09 · FLAC · 30.1 MB · download"), ("Laptop",)),
                   (FILE("01 Glass Harbor.flac", "5:11 · FLAC · 32.6 MB · CD rip"), ("Desktop",))],
                  file="01 Glass Harbor.flac", seed=211, kind="Files", mark="check", now=(0, 1))
L40_YEAR = sprob("Neap Tide", "Year changed on 3 computers",
                 [(V("2022"), ("Laptop",)), (V("2021"), ("Desktop",)), (V("2020"), ("Media-PC",))],
                 file="02 Neap Tide.flac", seed=131, now=(1,), latest=("Desktop", "Media-PC", "Laptop"),
                 also=("Genre changed on two computers",))
L40_ROWS = [
    sprob("Small Hours", "Year changed on two computers", [(V("2019"), ("Desktop",)), (V("2018"), ("Laptop",))],
          now=(0,)),
    L40_FILES,
    sprob("Tidewater", "Moved on two computers", [(PLACE("Lumen Drift/Glass Harbor (2019)/"), ("Laptop",)),
                                                  (PLACE("Lumen Drift/Glass Harbor/"), ("Desktop",))],
          kind="Moved", now=(1,)),
    sprob("Undertow", "Moved to trash on Desktop, edited on Laptop",
          [(TRASH, ("Desktop",)), (STARS(4), ("Laptop",), "Rating changed")], kind="Trash", now=(1,)),
    sprob("Signal Fires", "Missing on Desktop", comps=("Desktop",), kind="Missing"),
    sprob("Laptop removed 1,204 songs", None, artist=None, comps=("Laptop",), kind="Removed"),
    sprob("Neap Tide", "Genre changed on two computers", [(V("Ambient"), ("Laptop",)), (V("Electronic"), ("Desktop",))],
          now=(1,)),
    L40_YEAR,
]
SYNC_KINDS = {"Changed": "Changed", "Files": "Two files", "Moved": "Moved", "Trash": "Trashed and edited",
              "Missing": "Missing", "Removed": "Removed", "Differs": "Differs", "Apply": "Couldn't apply",
              "Names": "Can't be named"}   # the Sync chip's menu


def sync_section_head(p, x0, y, n):
    """Sync's section under All (R2.8, R20.23): its heading, "Sync · 8", over the grid's rows."""
    icon(p, "sync", x0 + 10, y + 16, 15, "accentHi", 1.8)
    tx = x0 + 28 + text(p, x0 + 28, y + 3, "Sync", 14, "text", 700, h=28) + 10
    text(p, tx, y + 3, f"· {n:,}", 12.5, "muted", h=28)
    return 36


L40_ALL_W, L40_ALL_H = 700, 372   # the inset's page: All chosen, scrolled to its end


def l40_all(p):
    """Needs attention with All chosen, scrolled to its end (#176's Dec 11 decisions): the library's
    last heading, then the Sync section, in the chips' order: "Sync · 8" over the grid's first 3
    rows, then "…and 5 more", as a heading's songs show."""
    rect(p, 0, 0, L40_ALL_W, L40_ALL_H, 0, "bg")
    w = L40_ALL_W - 36
    counts = {"All": 14, "Names": 3, "Albums": 3, "Sync": len(L40_ROWS), "Suggestions": 31, "Ignored": 4}
    y0 = attention_filters(p, 14, 12, w, counts, "All", "427 songs", chips=("All", "Names", "Albums", "Sync"))
    p.save()
    p.setClipRect(QRectF(0, y0 - 4, L40_ALL_W, L40_ALL_H - y0 + 4), Qt.IntersectClip)
    y = y0 - 18   # scrolled: the heading before it out of view above

    year = ("warn", "Album's songs differ in year", [("Glass Harbor", True), (" · 1 album", False)],
            ("genre", "globe", "ear_off"),
            [("Small Hours", "Lumen Drift", ([("2018", True)],), "values", False)], "…and 8 more")
    y += attention_group(p, 14, y, w, 0, year, {}, {}) + 10
    y += sync_section_head(p, 14, y, len(L40_ROWS))
    sync_grid(p, 14, y, w, L40_ROWS[:3], None, len(L40_ROWS) - 3)
    p.restore()
    view = L40_ALL_H - y0
    th = view * view / (view * 3.2)   # the page's whole list, about three views long, scrolled to its end
    rect(p, L40_ALL_W - 14, L40_ALL_H - th - 2, 4, th, 2, col("text", 0.3))


def l40_narrowed(p):
    """The chips' line with Sync chosen in a library of 1,214 sync rows, narrowed by the search box
    (R2.8, R20.23): at its right end how many rows are left of all, "24 of 1,214"."""
    rect(p, 0, 0, L40_ALL_W, 52, 0, "bg")
    counts = {"All": 1220, "Names": 3, "Albums": 3, "Sync": 1214, "Suggestions": 31, "Ignored": 4}
    attention_filters(p, 14, 12, L40_ALL_W - 36, counts, "Sync", "24 of 1,214",
                      chips=("All", "Names", "Albums", "Sync"))


def l40_attention_sync(p):
    """Needs attention with Sync chosen (R2.8, R20.23) on Laptop, as #176 decided: the chips with
    their counts, the Sync chip's menu open (All and each kind, with counts); the grid, one problem a
    row in words, the pills of the computers involved at its right; Neap Tide's year selected, its
    panel docked at the right: Laptop lost, so the pin (Laptop's own 2022) and the check (Desktop's
    2021, held now) are on different rows, pinned first, then held now, then the rest; "Also:" its
    genre. Below, smaller, the panel had Two files for one song been selected, and beside it All
    chosen instead, scrolled to its end: the library's last heading, then the Sync section."""
    x0, gw, gy, (cx, cw) = sync_window(p, L40_ROWS, L40_YEAR, "Laptop", len(L40_ROWS))
    inset_panel(p, x0, gy + 14, "HAD TWO FILES BEEN SELECTED, ITS PANEL", L40_FILES, "Laptop")
    ax = x0 + SYNC_PW * 0.72 + 20
    k = (x0 + gw - ax) / L40_ALL_W
    text(p, ax + 2, gy + 14, "UNDER ALL, AFTER THE LIBRARY'S HEADINGS", 10.5, "faint", 700, h=18)
    zoomed(p, ax, gy + 36, (0, 0, L40_ALL_W, L40_ALL_H), l40_all, k)
    ny = gy + 36 + L40_ALL_H * k + 6
    text(p, ax + 2, ny, "SYNC CHOSEN, 1,214 ROWS, \"TIDE\" IN THE SEARCH BOX", 10.5, "faint", 700, h=18)
    zoomed(p, ax, ny + 18, (0, 0, L40_ALL_W, 52), l40_narrowed, k)
    kinds = {}
    for P in L40_ROWS:
        kinds[P["kind"]] = kinds.get(P["kind"], 0) + 1
    items = [("All", {"check": True, "num": str(len(L40_ROWS))})] + [
        (SYNC_KINDS[k], {"num": str(n)}) for k, n in kinds.items()]
    menu(p, cx, 104, 220, items, hover="Two files")
    pointer(p, cx + 150, 104 + 8 + 2 * 30 + 18)


L41_PAIR = sprob("Desktop and Laptop differ", None,
                 [(V("Desktop's"), ("Desktop",), "For every song still listed"),
                  (V("Laptop's"), ("Laptop",), "For every song still listed")],
                 artist="214 songs", seed=None, kind="Differs", head="Desktop and Laptop differ",
                 title="Desktop and Laptop", sub="The first pairing", file="214 songs differ",
                 note="Either settles the 214 songs still listed, every field that differs.")
DIFF = "differs between Desktop and Laptop"
L41_TITLE = sprob("Neap Tide", "Title " + DIFF, [(V("Neap tide"), ("Laptop",)), (V("Neap Tide"), ("Desktop",))],
                  file="02 Neap Tide.flac", seed=131, kind="Differs", also=("Album artist", "Place"))
L41_ROWS = [
    L41_PAIR,
    L41_TITLE,
    sprob("Neap Tide", "Album artist " + DIFF, [(V("Various Artists"), ("Laptop",)), (V("Lumen Drift"), ("Desktop",))],
          kind="Differs"),
    sprob("Neap Tide", "Place " + DIFF, [(PLACE("Lumen Drift/Tide Tables (2022)/"), ("Laptop",)),
                                         (PLACE("Lumen Drift/Tide Tables/"), ("Desktop",))], kind="Differs"),
    sprob("Moonpull", "Cover " + DIFF, comps=("Desktop", "Laptop"), kind="Differs"),
    sprob("Low Orbit", "Rating " + DIFF, artist="Kestrel Union", comps=("Desktop", "Laptop"), kind="Differs"),
    sprob("Signal Fires", "Year " + DIFF, comps=("Desktop", "Laptop"), kind="Differs"),
]
L41_N = 252   # the pairing's row and a row per song and field: 251 for the 214 songs


def l41_attention_differs(p):
    """The first pairing's songs that differ (R20.22), #176's C6 Option C, on Laptop: Sync chosen, the
    pairing's row first, "Desktop and Laptop differ · 214 songs", then a row per song and field; the
    pairing's row selected, its panel: Desktop's and Laptop's, each for every song still listed, the
    pin on Laptop's, nothing checked, Apply dimmed until one is chosen, how many songs it settles.
    Below, smaller, one song and field's panel. The card's green line: the songs that agree still
    arriving."""
    x0, gw, gy, _ = sync_window(p, L41_ROWS, L41_PAIR, "Laptop", L41_N, more=L41_N - len(L41_ROWS),
                                sync=("receiving", 0.62))
    inset_panel(p, x0, gy + 14, "HAD NEAP TIDE'S TITLE BEEN SELECTED, ITS PANEL", L41_TITLE, "Laptop")


# ------------------------------------------------------------------ Change history's sync rows (R4.9, R20.13, R20.16)
HISTORY_W = 380   # the dock's width at the window's 1280 (Main.qml: 30 %, 320 to 380)
# Desktop's history: a received batch, a scan's finds, a choice with no files, its own save, one undone
HISTORY_ROWS = (
    ("day", "Today"),
    ("entry", "From Laptop: tags of 12 songs, 3 songs added", "10:42 AM · Laptop · 15 files", "check", False),
    ("file", "01 Glass Harbor.flac", "Year, Genre · Lumen Drift/Glass Harbor"),
    ("file", "07 Lanternlight.flac", "Added · Orbital Fern/Spore Theory"),
    ("more", "13 more files"),
    ("entry", "Found on Desktop: 3 songs added", "10:05 AM · Desktop · 3 files", "check", False),
    ("file", "01 Kindling.flac", "Added · Saffron Avenue/Paper Moons"),
    ("more", "2 more files"),
    ("entry", "Kept 2018 for Year of Small Hours", "9:58 AM · Desktop · 0 files", "check", False),
    ("entry", "Edited tags", "9:30 AM · Desktop · 2 files", "check", False),
    ("day", "Yesterday"),
    ("entry", "From Media-PC: ratings of 4 songs", "Undone · 6:12 PM · Media-PC · 4 files", "check", True),
)


def history_entry_h(title, w):
    return 56 if tw(title, 14, 600) <= w else 76


def history_panel(p, rows=HISTORY_ROWS, question=None, press=None):
    """⋮ › Change history (R4.9) docked on the right, as ChangeHistoryPanel.qml draws it: its heading
    and count, the entries newest first under a heading per day, each with what it was, its time,
    computer and files, and Undo; under it the files it touched, each with its own Undo, and "N more
    files". A title too long for one line takes two, the entry taller. `question`, R4.9.1's box at the
    top in amber: (title, detail, lines, buttons). Returns where each entry's Undo is, by title."""
    xr = W - HISTORY_W
    rect(p, xr, 0, HISTORY_W, H - BAR_H, 0, "side")
    line(p, xr + 0.5, 0, xr + 0.5, H - BAR_H, "border")
    n = sum(1 for r in rows if r[0] == "entry")
    text(p, xr + 16, 44, f"Change history · {n} saves", 15, "text", 700, h=28, w=HISTORY_W - 80)
    icon(p, "close", xr + HISTORY_W - 32, 58, 14, "muted")
    y = 86
    if question:
        qt, qd, ql, qb = question
        qx, qw = xr + 16, HISTORY_W - 32
        qh = 14 + para_h(qw - 50, qt, 13.5, 600) + 6 + para_h(qw - 28, qd, 12) + 8 + 34 * len(ql) + 50
        rect(p, qx, y, qw, qh, 12, "warnSoft", col("warn", 0.4))
        icon(p, "attention", qx + 20, y + 23, 15, "warn", 1.7)
        yy = y + 12 + para(p, qx + 38, y + 12, qw - 50, qt, 13.5, "text", 600) + 6
        yy += para(p, qx + 14, yy, qw - 28, qd, 12, "#c9cdd8") + 8
        for f, lost in ql:
            text(p, qx + 14, yy, f, 12.5, "text", w=qw - 28, h=18)
            text(p, qx + 14, yy + 16, lost, 11.5, "muted", w=qw - 28, h=16)
            yy += 34
        bx = qx + qw - 14
        for lab, kind in reversed(qb):
            bw = tw(lab, 12.5, 600) + 30
            bx -= bw
            button(p, bx, yy + 6, lab, kind, h=32, w=bw, size=12.5)
            bx -= 8
        y += qh + 12
    x, w = xr + 12, HISTORY_W - 24
    at = {}
    for r in rows:
        if y > H - BAR_H - 30:
            break
        kind = r[0]
        if kind == "day":
            text(p, x + 12, y + 12, r[1].upper(), 11, "faint", 700, h=18)
            y += 38
        elif kind == "entry":
            _, title, sub, ic, undone = r
            uw = tw("Undo", 12.5, 600) + 44
            tw_ = w - 38 - uw - 18
            eh = history_entry_h(title, tw_)
            p.save()
            if undone:
                p.setOpacity(0.6)
            rect(p, x, y + 4, w, eh - 6, 10, "surface")
            icon(p, "undo" if ic == "undo" else "check", x + 20, y + 4 + (eh - 6) / 2, 16,
                 "accent" if ic == "undo" else "ok")
            ty = y + 11
            for ln in (wrap(title, 14, tw_, 600) if eh > 56 else [title]):
                text(p, x + 38, ty, ln, 14, "text", 600, h=20, w=tw_)
                ty += 20
            text(p, x + 38, ty, sub, 12, "muted", h=18, w=tw_)
            if not undone:
                button(p, x + w - uw - 9, y + 4 + (eh - 6) / 2 - 15, "Undo", "ghost", "undo", h=30, w=uw, size=12.5)
                at[title] = (x + w - uw / 2 - 9, y + 4 + (eh - 6) / 2)
            p.restore()
            y += eh
        elif kind == "file":
            icon(p, "file", x + 26 + 15, y + 20, 14, "faint")
            text(p, x + 56, y + 4, r[1], 13, "#c9cdd8", h=18, w=w - 100)
            text(p, x + 56, y + 22, r[2], 11, "faint", h=16, w=w - 100)
            icon(p, "undo", x + w - 20, y + 21, 15, "muted")
            y += 42
        else:
            text(p, x + 56, y, r[1], 12, "accentHi", 600, h=30)
            y += 30
    return at


def history_window(p):
    """Albums on Desktop with Change history docked at the right, the window's buttons above it."""
    window(p)
    sidebar(p, "Albums", fold=True, sync="synced")
    xr = W - HISTORY_W
    header(p, "Albums", "128 albums", x1=xr, toggles=False, sort=None, search="Search", search_w=32)
    x0, y0 = SIDE_W + 28, 76
    cols, card, _h, across, down = grid(xr - SIDE_W, "small")
    for i, (artist, album, year, genre, seed, n) in enumerate(ALBUMS[:cols * 3]):
        r, c = divmod(i, cols)
        x, yy = x0 + c * across, y0 + 8 + r * down
        if yy > H - BAR_H - 40:
            break
        art(p, x, yy, card, seed)
        text(p, x, yy + card + 8, album, 13.5, "text", 600, w=card)
        text(p, x, yy + card + 28, f"{artist} · {year}", 12, "muted", w=card)
    nowbar(p)


def x11_change_history(p):
    """⋮ › Change history on Desktop (R4.9, R20.13, R20.16, R20.23): a batch received from Laptop,
    "From Laptop: tags of 12 songs, 3 songs added", its line naming Laptop, its first files and "13
    more files"; a scan's finds, "Found on Desktop: 3 songs added"; a choice made in Sync's listings
    that wrote no file, "Kept 2018 for Year of Small Hours", 0 files, undoable all the same; this
    computer's own save; yesterday, a batch from Media-PC undone, dimmed."""
    history_window(p)
    history_panel(p)
    window_buttons(p)


def x12_undo_received_add(p):
    """Undo pressed on a received batch that added songs (R20.16): Change history's question in amber
    at its top, as R4.9.1's is: "Remove the 3 songs Laptop added?", what undoing does on every
    computer, the songs it removes, Undo and Cancel, the default."""
    history_window(p)
    at = history_panel(p, question=(
        "Remove the 3 songs Laptop added?",
        "Undoing this moves them to the trash on every computer.",
        [("07 Lanternlight.flac", "Orbital Fern/Spore Theory"), ("08 Undertow.flac", "Orbital Fern/Spore Theory"),
         ("09 Low Tide Lights.flac", "Orbital Fern/Spore Theory")],
        (("Undo", "ghost"), ("Cancel", "primary"))))
    window_buttons(p)
    ux, uy = at["From Laptop: tags of 12 songs, 3 songs added"]
    pointer(p, ux + 4, uy + 4)


# ------------------------------------------------------------------ the rest of Sync's panels (R20.21 to R20.23)
L42_PANELS = (   # each docked as L40's is, drawn here as cards, on Desktop (its pin)
    ("THE RATING, AS STARS", sprob(
        "Low Orbit", "Rating changed on two computers", [(STARS(5), ("Desktop",)), (STARS(3), ("Laptop",))],
        artist="Kestrel Union", file="05 Low Orbit.flac", seed=61, now=(1,))),
    ("AN ALBUM'S YEAR, ONE ROW", sprob(
        "Glass Harbor", "Year changed on two computers",
        [(V("2019"), ("Desktop",), "12 songs: Signal Fires, Neap Tide, Tidewater and 9 more"),
         (V("2018"), ("Laptop",), "12 songs: the same")],
        title="Glass Harbor", sub="Lumen Drift · 12 songs", file="Lumen Drift/Glass Harbor/", seed=211, now=(1,))),
    ("PLACES, AS FOLDER LINKS", sprob(
        "Tidewater", "Moved on two computers", [(PLACE("Lumen Drift/Glass Harbor (2019)/"), ("Laptop",)),
                                                (PLACE("Lumen Drift/Glass Harbor/"), ("Desktop",))],
        file="03 Tidewater.flac", seed=211, kind="Moved", now=(0,), latest=("Laptop", "Desktop"))),
    ("TRASHED, AND REPLACED ELSEWHERE", sprob(
        "Undertow", "Moved to trash on Desktop, replaced on Laptop",
        [(TRASH, ("Desktop",)), (FILE("08 Undertow.flac", "4:41 · FLAC · 28.9 MB · the new rip"), ("Laptop",))],
        file="08 Undertow.flac", seed=171, kind="Trash", now=(1,))),
    ("A COVER, AS ITS THUMBNAIL", sprob(
        "Moonpull", "Cover changed on two computers", [(COVER(91, "1200 × 1200 · JPEG"), ("Desktop",)),
                                                       (COVER(97, "600 × 600 · PNG"), ("Laptop",))],
        file="06 Moonpull.flac", seed=97, now=(1,))),
    ("A PLAYLIST CHANGED ON TWO", sprob(
        "Road Trip", "Playlist changed on two computers",
        [(V("44 songs"), ("Laptop",), "Adds Undertow and Low Tide Lights"),
         (V("42 songs"), ("Desktop",), "Moves Signal Fires first")],
        title="Road Trip", sub="Playlist", file="Playlists/Road Trip.m3u8", seed=None, glyph="playlist", now=(0,),
        latest=("Laptop", "Desktop"))),
    ("MANY DELETES, ONE ROW", sprob(
        "Laptop removed 1,204 songs", None,
        [(V("Move to trash"), (), "Here too, as on Laptop"), (V("Keep them"), (), "Sends them back to every computer")],
        title="Laptop removed 1,204 songs", sub="Waiting here", file="Signal Fires, Neap Tide and 1,202 more",
        seed=None, kind="Removed", head="Laptop removed 1,204 songs", comps=("Laptop",))),
    ("MISSING, ONE SONG", sprob(
        "Signal Fires", "Missing on Desktop",
        [(V("Move to trash on every computer"), ()), (V("Send back to Desktop"), (), "From this computer")],
        file="04 Signal Fires.flac", seed=11, kind="Missing", comps=("Desktop",))),
    ("MANY MISSING, ONE ROW", sprob(
        "Desktop is missing 1,200 songs", None,
        [(V("Move to trash on every computer"), ()), (V("Send back to Desktop"), (), "From this computer")],
        title="Desktop is missing 1,200 songs", sub="Found by one scan on Desktop",
        file="Signal Fires, Neap Tide and 1,198 more", seed=None, kind="Missing",
        head="Desktop is missing 1,200 songs", comps=("Desktop",),
        note="The panel lists the 1,200 songs above the choice; Apply settles them all, on every computer.")),
    ("COULDN'T APPLY", sprob(
        "Tide Tables", "Couldn't apply Laptop's change: the file is read-only here",
        [(V("Retry"), (), "Tried again after each scan and at each start too")],
        file="01 Tide Tables.flac", seed=131, kind="Apply", comps=("Laptop",))),
    ("CAN'T BE NAMED", sprob(
        "Signal: Fires", "Can't be named on Laptop: its name holds \u201c:\u201d",
        [(V("Rename everywhere"), (), "As \u201cSignal_ Fires.flac\u201d, on every computer")],
        file="Signal: Fires.flac", seed=11, kind="Names", comps=("Laptop",))),
    ("ONLY ON THIS COMPUTER", sprob(
        "Kindling", "Only on this computer",
        [(V("Send to every computer"), ()), (V("Move to trash"), (), "Here only")],
        artist="Saffron Avenue", file="01 Kindling.flac", seed=41, kind="Differs", comps=("Desktop",),
        note="Compared back in, this copy holds it and no other does: the others may have trashed it.")),
)


def l42_sync_panels(p):
    """The rest of Sync's panels (R20.21 to R20.23), each as it docks at the right (L40), drawn here
    as cards side by side, on Desktop: a rating as stars, the pin on Desktop's own 5; an album's year
    as one row, each value with the songs it covers; places as folder links; trashed and replaced,
    the new file with ▶; covers as thumbnails; a playlist changed on two computers, a row per list;
    many deletes as one row; one song missing, with Send back; a change that couldn't be applied,
    with Retry; a name a copy can't hold, with Rename everywhere; a song only this copy holds,
    compared back in. Nothing is checked where no computer holds a choice."""
    rect(p, 0, 0, W, H, 0, "bg")
    text(p, 24, 14, "Sync's other panels, as each docks at the right (L40), smaller, on Desktop", 15, "text", 700,
         h=24)
    cols, k, gap = 4, 0.62, 16
    cw_ = SYNC_PW * k
    x0 = (W - cols * cw_ - (cols - 1) * gap) / 2
    hs = [spanel_h(P, SYNC_PW) * k for _, P in L42_PANELS]
    y = 50
    for r in range(0, len(L42_PANELS), cols):
        row = L42_PANELS[r:r + cols]
        rh = max(hs[r:r + cols])
        for c, (label, P) in enumerate(row):
            x = x0 + c * (cw_ + gap)
            text(p, x + 2, y, label, 9.5, "faint", 700, h=16, w=cw_)
            ph = spanel_h(P, SYNC_PW)
            zoomed(p, x, y + 18, (0, 0, SYNC_PW, ph), lambda q, P_=P: sync_panel(q, 0, 0, SYNC_PW, P_, "Desktop"), k)
        y += rh + 18 + 14


SCREENS = {
    "X01-first-run": x01_first_run,
    "X02-root-unavailable": x02_root_unavailable,
    "X05-about": x05_about,
    "X06-dmg-window": x06_dmg_window,
    "X07-more-menu": x07_more_menu,
    "X08-keyboard-shortcuts": x08_keyboard_shortcuts,
    "X09-pair-request": x09_pair_request,
    "X10-first-run-pair": x10_first_run_pair,
    "X11-change-history": x11_change_history,
    "X12-undo-received-add": x12_undo_received_add,
    "L01-albums": l01_albums_select,
    "L02-album": l02_album,
    "L03-songs-bulk-edit": l03_songs_bulk,
    "L04-folders": l04_folders,
    "L05-folders-large": l05_folders_large,
    "L06-folders-cards": l06_folders_cards,
    "L07-folders-list": l07_folders_list,
    "L08-folder-songs": l08_folder_songs,
    "L09-needs-attention": l09_needs_attention,
    "L11-artist": l11_artist,
    "L17-sidebar-icons": l17_sidebar_icons,
    "L18-first-scan": l18_first_scan,
    "L19-folder-menus": l19_folder_menus,
    "L20-playing-covers": l20_playing_covers,
    "L26-songs-folder-e-songs": l26_songs_folder_e_songs,
    "L27-songs-folder-e-mixed": l27_songs_folder_e_mixed,
    "L38-folder-discs": l38_folder_discs,
    "L29-problems-copies-b": l29_problems_copies_b,
    "L30-review-copies": l30_review_copies,
    "L31-problems-group": l31_problems_group,
    "L32-review-confirm": l32_review_confirm,
    "L33-problem-marks": l33_problem_marks,
    "L34-problems-unreadable": l34_problems_unreadable,
    "L35-problems-cards": l35_problems_cards,
    "L36-attention-values": l36_attention_values,
    "L37-attention-extensions": l37_attention_extensions,
    "L39-sync-card": l39_sync_card,
    "L40-attention-sync": l40_attention_sync,
    "L41-attention-differs": l41_attention_differs,
    "L42-sync-panels": l42_sync_panels,
    "T01-infer-from-path": t01_infer,
    "T02-album-art": t02_album_art,
    "T03-organize-files": t03_organize,
    "T04-find-cover-online": t04_find_cover,
    "T05-look-up-tags": t05_look_up_tags,
    "T06-fix-encoding": t06_fix_encoding,
    "P01-playlist-drag": p01_playlist_drag,
    "G01-genres": g01_genres,
    "N01-now-playing-waveform": n01_now_waveform,
    "N02-now-playing-3d-analyzer": n02_now_3d,
    "N03-now-playing-queue": n03_now_queue,
    "N04-now-playing-lyrics": n04_now_lyrics,
    "N05-equalizer": n05_equalizer,
    "N06-equalizer-graphic": n06_equalizer_graphic,
    "N07-now-playing-not-in-library": n07_now_not_in_library,
    "N08-up-next": n08_up_next,
    "N11-now-playing-3d-analyzer-at-rest": n11_now_3d_at_rest,
    "N13-now-playing-radial-wave": n13_now_radial_wave,
    "N14-now-playing-radial-breath": n14_now_radial_breath,
    "N15-now-playing-radial-scope": n15_now_radial_scope,
    "N16-now-playing-radial-ripple": n16_now_radial_ripple,
    "N17-now-playing-radial-at-rest": n17_now_radial_at_rest,
    "N18-now-playing-cymatic": n18_now_cymatic,
    "N19-now-playing-cymatic-at-rest": n19_now_cymatic_at_rest,
    "S01-settings-tags": s01_settings,
    "S04-settings-first-start": s04_settings_first_start,
    "S05-settings-appearance": s05_settings_appearance,
    "S06-settings-sync": s06_settings_sync,
    "S07-settings-general": s07_settings_general,
    "S08-sync-refused": s08_sync_refused,
    "S09-sync-pairing": s09_sync_pairing,
    "S10-sync-pairing-ended": s10_sync_pairing_ended,
    "S11-sync-unpaired": s11_sync_unpaired,
    "S12-sync-unpair": s12_sync_unpair,
    "S13-sync-combine": s13_sync_combine,
    "M01-mini-players": m01_mini_players,
    "M02-mini-player-menu": m02_mini_player_menu,
    "M03-mini-player-states": m03_mini_player_states,
    "M04-pin-states": m04_pin_states,
    "M05-mini-player-radial": m05_mini_player_radial,
    "M06-mini-player-radial-cymatic": m06_mini_player_radial_cymatic,
}


def render(name, fn):
    img = QImage(W * SCALE, H * SCALE, QImage.Format_RGB32)
    img.fill(QColor(C["bg"]))
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.scale(SCALE, SCALE)
    fn(p)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    rgb = Image.open(io.BytesIO(bytes(buf.data()))).convert("RGB")
    # 256 colours: the design tokens exactly, so a thin line of one (the green progress line) keeps its
    # colour, and the rest of the palette chosen from the picture
    tokens = {QColor(v).getRgb()[:3] for v in [*C.values(), *CCOL.values(), "#c9cdd8", "#ffffff", "#0b0d11"]}
    if name.startswith("S05"):   # the palettes' cards: each one's gradient in eight steps
        from musikata import palettes
        for card in palettes.cards():
            tokens.update(QColor(v).getRgb()[:3] for v in card["dark"][::2])
    tokens = sorted(tokens)
    chosen = rgb.quantize(256 - len(tokens)).getpalette()[:3 * (256 - len(tokens))]
    palette = Image.new("P", (1, 1))
    palette.putpalette(chosen + [v for t in tokens for v in t])
    rgb.quantize(palette=palette, dither=Image.Dither.NONE).save(OUT / f"{name}.png", optimize=True)


def main(filters):
    QGuiApplication(sys.argv[:1])
    neon = dict(C)
    for name, fn in SCREENS.items():
        if not filters or any(f in name for f in filters):
            if name.startswith(EMBER):
                wear("ember")
            render(name, fn)
            C.update(neon)
            print(name)


if __name__ == "__main__":
    main(sys.argv[1:])
