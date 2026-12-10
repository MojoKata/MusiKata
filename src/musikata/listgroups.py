"""A list's rows in groups, each under a heading that stays in view as the list scrolls (R11.4.3,
R2.6.3): the queue's Played, Now playing and Coming up (#161), and an album's discs, on its page and
among a folder's songs in Folders' List (#166).

Each run of rows under one heading is a group (`spans`); a row under none ("") is in no group, as a
folder's row is in Folders' List. As the list scrolls, a group's heading stays in view within the
room its group takes (`pinned_heading`): its bottom edge is held between the top of the group's
first row and the top of its last, so it leaves its place over the first row only to stay at the
list's top, and goes with the last row. Rows may each be of their own height (Folders' List: a
folder's row two rows tall, a song's one), so the room is measured from the rows' own heights.

An album's songs, listed by disc and track, are grouped by disc (`disc_sections`): "Disc 1 of 2"
over each disc's songs when they are on more than one disc."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence


def spans(sections: Sequence[str]) -> list[tuple[int, int, str]]:
    """The groups of a list's rows: each run of rows under one heading (`sections`, a row's), as
    its first row, the row after its last, and its heading. Rows under no heading ("") are in
    none."""
    out: list[tuple[int, int, str]] = []
    for i, section in enumerate(sections):
        if out and out[-1][2] == section and out[-1][1] == i:
            out[-1] = (out[-1][0], i + 1, section)
        elif section:
            out.append((i, i + 1, section))
    return out


def _between(row: float | Sequence[float], start: int, end: int) -> float:
    """How tall the rows from `start` to the one before `end` are, without their headings."""
    if isinstance(row, int | float):
        return (end - start) * row
    return float(sum(row[start:end]))


def pinned_heading(
    groups: Sequence[tuple[int, int, str]],
    top_row: int,
    into: float,
    row: float | Sequence[float],
    head: float,
) -> tuple[str, float] | None:
    """The heading held at the list's top (#161, #166), and its top edge, in the list's view: with
    the view's top `into` the row `top_row`; `row` each row's height, one for every row or each
    row's own (its heading not counted), and a group's first row `head` higher for its heading over
    it. The heading's bottom edge is held between the top of its group's first row and the top of
    its last; None while it is in its own place over the first row, wholly out of view, or the
    view's top isn't in a group's row."""
    at = bisect_right([g[0] for g in groups], top_row) - 1
    if top_row < 0 or at < 0 or top_row >= groups[at][1]:
        return None
    start, end, section = groups[at]
    # the tops of the group's first row and of its last, in the view
    top_of_start = -into - (_between(row, start, top_row) + head if top_row > start else 0)
    last = end - 1
    top_of_last = -into + _between(row, top_row, last) + (head if top_row == start < last else 0)
    first_body = top_of_start + head
    last_body = top_of_last + (head if last == start else 0)
    bottom = min(max(head, first_body), last_body)
    top = bottom - head
    if top <= top_of_start or top <= -head:
        return None
    return section, top


def disc_sections(discs: Sequence[tuple[int | None, int | None]]) -> list[str]:
    """Each song's disc heading (R2.6.3), in the list's order, from its disc number and Disc total
    tag: "Disc 1 of 2"; "" for every song when they are all on one disc. A song with no disc number
    is on disc 1. The "of 2" is the highest Disc total tag among them, else the highest disc
    number, and never less than that number."""
    numbers = [disc or 1 for disc, _ in discs]
    if len(set(numbers)) < 2:
        return [""] * len(numbers)
    total = max(max((t or 0 for _, t in discs), default=0), max(numbers))
    return [f"Disc {n} of {total}" for n in numbers]


def firsts(sections: Sequence[str]) -> list[bool]:
    """Whether each row is the first of its group: under a heading, and not the one before it."""
    return [bool(s) and (i == 0 or sections[i - 1] != s) for i, s in enumerate(sections)]
