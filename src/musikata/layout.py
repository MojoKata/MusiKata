"""What a screen draws wrongly (A1.6, R18.3): each visible text checked against the card, chip or
panel it sits in, against what clips it, and against the texts beside it. The tour runs it on every
screen it saves, at 100 % and at 150 % text, and tests run it on views given long values.

A text's box is the nearest filled Rectangle it is drawn in, or the background of the nearest
control that has one, else the window. A text is wrong when it:

- runs past its box: a clipping ancestor between a text and its box hides what it clips, and that
  part isn't judged; one above the box doesn't, so a card scrolled out of view is still judged
  against its own text;
- is cut off: part of it is hidden by something that clips it (its card, a cell, itself) other
  than a list or a scrolled area (a Flickable), whose rows are meant to scroll out of sight, or a
  table's columns that scroll across (an item that says `scrollsAcross`, Across.qml), which hide
  what is scrolled out of view at their left and right; a text that doesn't fit is elided, never
  cut;
- overlaps another text in the same box: two labels drawn over each other, as a layout too narrow
  for its words puts them. The same text at the same place twice (a list's row made again before
  the old one goes) draws the same pixels, and isn't an overlap.

An open popup (a menu, a tooltip, a dialog as a Popup) is drawn in the window's QQuickOverlay, a
child of its content item, and is judged as the rest is: the tour runs this on screens with their
menus open (N09, G01). A popup with a window of its own (the mini player's menu, M02) is judged as
that window.

From AppKata's, where it caught texts running out of their chips and dialogs that no test looked
at."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, TypeGuard

from PySide6.QtCore import QRectF
from PySide6.QtQuick import QQuickItem, QQuickWindow

SLACK = 2.0  # px: antialiasing and fonts' line heights
TEXTS = ("QQuickText", "QQuickTextEdit", "QQuickTextInput")


def _filled(item: Any) -> TypeGuard[QQuickItem]:
    if not isinstance(item, QQuickItem) or not item.isVisible():
        return False
    if item.width() <= 0 or item.height() <= 0 or not item.inherits("QQuickRectangle"):
        return False
    color = item.property("color")
    return color is not None and color.alpha() > 0


def _box(item: QQuickItem) -> tuple[QRectF | None, QQuickItem | None, QQuickItem | None]:
    """The scene rect of what `item` is drawn in, what that is, and the ancestor it belongs to."""
    p = item.parentItem()
    while p is not None:
        if _filled(p):
            return p.mapRectToScene(p.boundingRect()), p, p
        bg = p.property("background") if p.inherits("QQuickControl") else None
        if _filled(bg):
            return bg.mapRectToScene(bg.boundingRect()), bg, p
        p = p.parentItem()
    return None, None, None


def _drawn(item: QQuickItem) -> QRectF:
    """The scene rect an item paints: for a Text its laid-out text (QQuickText::boundingRect),
    wherever its alignment and padding put it; fields and editors draw inside themselves."""
    if item.inherits("QQuickText"):
        return item.mapRectToScene(item.boundingRect())
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def _clip_rect(item: QQuickItem) -> QRectF:
    """The scene rect `item` clips what it draws to: its own, whatever its content's extent."""
    return item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))


def _shown(item: QQuickItem, rect: QRectF, owner: QQuickItem | None) -> QRectF:
    """`rect` less what the clipping ancestors up to `owner` (the box's, itself included) hide."""
    p = item.parentItem()
    while p is not None and not rect.isEmpty():
        if p.clip():
            rect = rect.intersected(_clip_rect(p))
        if p is owner:
            break
        p = p.parentItem()
    return rect


def _sideways(flick: QQuickItem, slack: float) -> tuple[bool, bool]:
    """Whether a Flickable scrolls across and down: its content is wider or taller than it."""
    width, height = flick.property("contentWidth"), flick.property("contentHeight")
    across = isinstance(width, (int, float)) and width > flick.width() + slack
    down = isinstance(height, (int, float)) and height > flick.height() + slack
    return across, down


def _cut(
    item: QQuickItem, rect: QRectF, slack: float
) -> tuple[QQuickItem, dict[str, float]] | None:
    """What clips `item`'s drawn `rect` short (itself, its cell, its card), and by how much each
    way; None when nothing does, or only a list or a scrolled area (a Flickable) or what is
    above one. A Flickable cuts what it hides the way it doesn't scroll: a page's button past its
    right edge, where the page only scrolls down."""
    p: QQuickItem | None = item
    while p is not None:
        if p.clip():
            box = _clip_rect(p)
            past = {
                "left": box.left() - rect.left(),
                "right": rect.right() - box.right(),
                "top": box.top() - rect.top(),
                "bottom": rect.bottom() - box.bottom(),
            }
            if p.inherits("QQuickFlickable"):
                across, down = _sideways(p, slack)
                for side in ("left", "right") if across else ():
                    past[side] = 0
                for side in ("top", "bottom") if down else ():
                    past[side] = 0
            elif p.property("scrollsAcross") is True:  # a table's columns scrolled across
                past["left"] = past["right"] = 0
                # what it hides across isn't judged by what clips above it either
                left, right = max(rect.left(), box.left()), min(rect.right(), box.right())
                if right <= left:
                    return None  # wholly scrolled out of view: hidden, as a list's rows are
                rect = QRectF(left, rect.top(), right - left, rect.height())
            if any(v > slack for v in past.values()):
                return p, past
        if p.inherits("QQuickFlickable"):
            return None
        p = p.parentItem()
    return None


def _name(item: QQuickItem | None) -> str:
    if item is None:
        return "the window"
    return item.objectName() or item.metaObject().className()


def _text_of(item: QQuickItem) -> str:
    return " ".join(str(item.property("text")).split())


def overlapping(
    rects: list[QRectF], slack: float, apart: Callable[[int, int], bool] = lambda i, j: False
) -> list[tuple[int, int]]:
    """The pairs (by index, the first before the second) of `rects` that overlap by more than
    `slack` each way, as two texts drawn over each other do, but those `apart` says don't show
    over each other (one hidden under what the other is drawn on, or one drawn twice)."""
    order = sorted(range(len(rects)), key=lambda i: rects[i].left())
    pairs = []
    for n, i in enumerate(order):
        for j in order[n + 1 :]:
            if rects[j].left() >= rects[i].right() - slack:
                break  # sorted by their left: none after it reaches this one
            both = rects[i].intersected(rects[j])
            if both.width() > slack and both.height() > slack:
                first, second = min(i, j), max(i, j)
                if not apart(first, second):
                    pairs.append((first, second))
    return sorted(pairs)


def _row_of(item: QQuickItem) -> QQuickItem | None:
    """The list's or grid's row (its delegate) `item` is drawn in, if any."""
    p: QQuickItem | None = item
    while p is not None:
        holder = p.parentItem()
        if holder is not None and holder.parentItem() is not None:
            view = holder.parentItem()
            if view.inherits("QQuickItemView") and holder is view.property("contentItem"):
                return p
        p = p.parentItem()
    return None


def _stale(x: QQuickItem, y: QQuickItem) -> bool:
    """Whether two texts are in two rows of one list at the same place: one a row let go of as the
    list was read again, not yet gone, which a list never lays out over another."""
    a, b = _row_of(x), _row_of(y)
    return (
        a is not None and b is not None and a is not b
        and a.parentItem() is b.parentItem() and (a.x(), a.y()) == (b.x(), b.y())
    )  # fmt: skip


def _opaque(item: QQuickItem | None) -> bool:
    if item is None:
        return False
    color = item.property("color")
    return color is not None and color.alpha() == 255 and item.opacity() >= 1


def _above(item: QQuickItem, other: QQuickItem) -> bool:
    """Whether `item` is one of `other`'s ancestors (or `other` itself)."""
    p: QQuickItem | None = other
    while p is not None:
        if p is item:
            return True
        p = p.parentItem()
    return False


def _is_text(item: QQuickItem) -> bool:
    if not any(item.inherits(t) for t in TEXTS) or not str(item.property("text") or "").strip():
        return False
    color = item.property("color")
    return color is None or color.alpha() > 0  # one drawn in no colour shows nothing (T01's)


def _painted(item: QQuickItem) -> Iterator[QQuickItem]:
    """The visible texts and opaque cards at or under `item`, in the order they are drawn."""
    if not item.isVisible() or item.opacity() <= 0:
        return
    if _is_text(item) or (_filled(item) and _opaque(item)):
        yield item
    for child in sorted(item.childItems(), key=lambda c: c.z()):  # as they are drawn
        yield from _painted(child)


def faults(window: QQuickWindow) -> list[dict[str, str]]:
    """Each visible text drawn wrongly: {"text": the text, "line": what is wrong}. Past its box,
    cut off, then the pairs that overlap and show: not where one is under the opaque card the
    other is drawn on (a dialog over the view, a bar over a list), as the texts are drawn in
    order."""
    screen = QRectF(0, 0, window.width(), window.height())
    root = window.contentItem()
    slack = SLACK * (root.scale() if root.scale() > 0 else 1.0)  # in the window's pixels
    out = []
    texts: list[tuple[QRectF, QQuickItem, int]] = []
    cards: list[tuple[QRectF, QQuickItem, int]] = []  # what hides what is drawn before it
    for at, t in enumerate(_painted(root)):
        if not _is_text(t):
            cards.append((_shown(t, _drawn(t), None), t, at))
            continue
        box, what, owner = _box(t)
        drawn = _shown(t, _drawn(t), owner)
        if drawn.isEmpty():
            continue
        name = _name(what)
        if box is None or what is None:
            box = screen
        texts.append((_shown(t, _drawn(t), None), t, at))  # as much as shows, all clips taken
        past = {
            "left": box.left() - drawn.left(),
            "right": drawn.right() - box.right(),
            "top": box.top() - drawn.top(),
            "bottom": drawn.bottom() - box.bottom(),
        }
        sides = [f"{n} by {v:.0f} px" for n, v in past.items() if v > slack]
        text = _text_of(t)
        if sides:
            out.append(
                {"text": text, "line": f"{text[:70]!r} runs past {name}: {', '.join(sides)}"}
            )
            continue
        cut = _cut(t, _drawn(t), slack)
        if cut is not None:
            by, hidden = cut
            sides = [f"{n} by {v:.0f} px" for n, v in hidden.items() if v > slack]
            out.append({"text": text, "line": f"{text[:70]!r} is cut off by {_name(by)}: "
                                              f"{', '.join(sides)}"})  # fmt: skip

    def covered(text: tuple[QRectF, QQuickItem, int], part: QRectF) -> bool:
        """Whether an opaque card drawn after the text, not under it, covers `part` of it."""
        _, t, at = text
        return any(
            when > at and rect.contains(part) and not _above(card, t) for rect, card, when in cards
        )

    def apart(i: int, j: int) -> bool:
        (a, x, _), (b, y, _) = texts[i], texts[j]
        if _text_of(x) == _text_of(y) and all(
            abs(p - q) <= slack
            for p, q in ((a.x(), b.x()), (a.y(), b.y()), (a.width(), b.width()),
                         (a.height(), b.height()))
        ):  # fmt: skip
            return True  # the same text drawn twice in one place shows once
        if _stale(x, y):
            return True
        both = a.intersected(b)
        return covered(texts[i], both) or covered(texts[j], both)

    for i, j in overlapping([r for r, _, _ in texts], slack, apart):
        a, b = _text_of(texts[i][1]), _text_of(texts[j][1])
        out.append({"text": a, "line": f"{a[:70]!r} overlaps {b[:70]!r}"})
    return out
