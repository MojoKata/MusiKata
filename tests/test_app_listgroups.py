"""A list's rows in groups under headings held at its top as it scrolls (src/musikata/listgroups.py;
R11.4.3, R2.6.3): the queue's groups (#161), an album's discs (#166), and where a group's heading is
held, with rows of one height or each of its own (Folders' List: a folder's row two rows tall).

Why: a heading held a few pixels off, or over the wrong group, is only noticed by scrolling; and a
disc heading that counts a song with no disc number as a disc of its own, or says "of 1" over two
discs, misleads about the album."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from musikata import listgroups

# ---------- the queue's sticky headings (#161, plain functions) ----------

ROW, HEAD = 48, 28  # UpNext.qml's: a row, and the heading over a group's first row
SECTIONS = ["Played"] * 3 + ["Now playing"] + ["Next"] * 4
# laid out: rows 0-2 Played (0-76 with its heading, 76-124, 124-172), row 3 Now playing
# (172-248, its heading 172-200), rows 4-7 Next (248-324, its heading 248-276, then 324, 372, 420)


def pinned(view_top, tops=None):
    """The heading pinned with the list scrolled to `view_top`: the row there and how far into
    it the view's top is, as UpNext.qml reads them from its rows."""
    tops = tops or [0, 76, 124, 172, 248, 324, 372, 420, 468]
    row = max(i for i, t in enumerate(tops[:-1]) if t <= view_top) if view_top >= 0 else -1
    into = view_top - tops[row] if row >= 0 else 0
    return listgroups.pinned_heading(listgroups.spans(SECTIONS), row, into, ROW, HEAD)


def test_a_queues_groups_are_its_runs_of_rows_under_one_heading():
    assert listgroups.spans(SECTIONS) == [(0, 3, "Played"), (3, 4, "Now playing"),
                                          (4, 8, "Next")]  # fmt: skip
    assert listgroups.spans(["Now playing", "Next", "Played", "Played"]) == [
        (0, 1, "Now playing"), (1, 2, "Next"), (2, 4, "Played"),
    ]  # fmt: skip
    assert listgroups.spans([]) == []


def test_a_heading_stays_in_view_within_the_room_its_group_takes():
    """#161: a heading leaves its place over its group's first row only to stay in view, and
    never the space its group takes: its bottom edge is between the top of the group's first
    row and the top of its last. None while it is in its own place, or wholly out of view."""
    assert pinned(0) is None  # every heading in its place
    assert pinned(20) == ("Played", 0)  # its first row going: held at the top
    assert pinned(50) == ("Played", 0)
    assert pinned(96) == ("Played", 0)  # its last row's top meets its bottom edge
    assert pinned(110) == ("Played", -14)  # then they go together
    assert pinned(124) is None  # gone with its last row
    assert pinned(180) is None  # Now playing, one row: straight along, in its own place
    assert pinned(300) == ("Next", 0)  # Next held as its rows go by
    assert pinned(392) == ("Next", 0)
    assert pinned(400) == ("Next", -8)
    assert pinned(-6) is None  # pulled past the top
    assert listgroups.pinned_heading([], 0, 0, ROW, HEAD) is None
    assert listgroups.pinned_heading(listgroups.spans(SECTIONS), 99, 0, ROW, HEAD) is None


def test_rows_under_no_heading_are_in_no_group():
    """#166: Folders' List's folders come before its songs, under no heading."""
    assert listgroups.spans(["", "", "Disc 1 of 2", "Disc 1 of 2", "Disc 2 of 2"]) == [
        (2, 4, "Disc 1 of 2"), (4, 5, "Disc 2 of 2"),
    ]  # fmt: skip
    assert listgroups.spans(["", ""]) == []
    assert listgroups.spans(["A", "", "A"]) == [(0, 1, "A"), (2, 3, "A")]  # two runs, two groups


# ---------- rows each of its own height (#166, Folders' List) ----------

FOLDER, SONG = 66, 38  # FoldersView.qml's: a folder's row, a song's
DISCS = ["", ""] + ["Disc 1 of 2"] * 3 + ["Disc 2 of 2"] * 2
HEIGHTS = [FOLDER, FOLDER] + [SONG] * 5
# laid out: folders 0-66, 66-132; Disc 1 132-198 (its heading 132-160), 198-236, 236-274;
# Disc 2 274-340 (its heading 274-302), 340-378


def held(view_top, sections, heights, head=HEAD):
    """The heading held with the list scrolled to `view_top`, the rows of `heights` each."""
    tops, y = [], 0.0
    firsts = listgroups.firsts(sections)
    for first, h in zip(firsts, heights, strict=True):
        tops.append(y)
        y += h + (head if first else 0)
    row = max((i for i, t in enumerate(tops) if t <= view_top), default=-1)
    into = view_top - tops[row] if row >= 0 else 0
    return listgroups.pinned_heading(listgroups.spans(sections), row, into, heights, head)


def test_a_heading_is_held_by_its_own_rows_heights_after_taller_ones():
    """#166: the folders' rows above are two rows tall; the disc's heading is held as the queue's
    is, by the heights of the rows it is over."""
    assert held(0, DISCS, HEIGHTS) is None  # the folders: under no heading
    assert held(100, DISCS, HEIGHTS) is None
    assert held(132, DISCS, HEIGHTS) is None  # Disc 1 in its place
    assert held(150, DISCS, HEIGHTS) == ("Disc 1 of 2", 0)  # its first row going
    assert held(208, DISCS, HEIGHTS) == ("Disc 1 of 2", 0)  # its last row's top at its foot
    assert held(220, DISCS, HEIGHTS) == ("Disc 1 of 2", -12)  # then they go together
    assert held(236, DISCS, HEIGHTS) is None  # gone with its last row
    assert held(300, DISCS, HEIGHTS) == ("Disc 2 of 2", 0)
    assert held(320, DISCS, HEIGHTS) == ("Disc 2 of 2", -8)


def test_one_height_for_every_row_is_each_rows_own():
    for view_top in range(-10, 480, 3):
        heights = [ROW] * len(SECTIONS)
        assert (
            held(view_top, SECTIONS, heights)
            == held(view_top, SECTIONS, [ROW] * 8)
            == pinned(view_top)
        )


@settings(derandomize=True, max_examples=50, deadline=None)
@given(
    rows=st.lists(
        st.tuples(st.sampled_from(["", "A", "B", "C"]), st.integers(10, 80)),
        min_size=1,
        max_size=12,
    ),
    view_top=st.integers(-30, 900),
    head=st.integers(10, 40),
)
def test_a_held_heading_is_where_its_groups_room_puts_it(rows, view_top, head):
    """#166, as a property: whatever the rows' heights and groups, the heading held is the one of
    the group whose row is at the view's top, its bottom edge at the view's top plus its height,
    kept between the top of the group's first row and the top of its last; and none while that
    is its own place, or it is wholly out of view."""
    sections, heights = [s for s, _ in rows], [h for _, h in rows]
    firsts = listgroups.firsts(sections)
    tops, y = [], 0.0
    for first, h in zip(firsts, heights, strict=True):
        tops.append(y)
        y += h + (head if first else 0)
    got = held(view_top, sections, heights, head)
    row = max((i for i, t in enumerate(tops) if t <= view_top), default=-1)
    if row < 0 or view_top >= y or not sections[row]:
        assert got is None
        return
    start = next(g for g in listgroups.spans(sections) if g[0] <= row < g[1])
    first_top, last = tops[start[0]], start[1] - 1
    last_body = tops[last] + (head if last == start[0] else 0)
    bottom = min(max(view_top + head, first_top + head), last_body)
    top = bottom - head - view_top
    if top <= first_top - view_top or top <= -head:
        assert got is None
    else:
        assert got == (sections[row], pytest.approx(top))


# ---------- an album's discs (#166, R2.6.3) ----------


def test_each_discs_songs_are_under_disc_n_of_the_disc_total():
    assert listgroups.disc_sections([(1, 2), (1, 2), (2, 2)]) == [
        "Disc 1 of 2", "Disc 1 of 2", "Disc 2 of 2",
    ]  # fmt: skip
    # no Disc total tag: the highest disc number
    assert listgroups.disc_sections([(1, None), (3, None)]) == ["Disc 1 of 3", "Disc 3 of 3"]
    # a Disc total past the discs listed (a search, or discs missing): the tag's
    assert listgroups.disc_sections([(1, 4), (2, 4)]) == ["Disc 1 of 4", "Disc 2 of 4"]
    # a Disc total less than a disc's number: never "Disc 3 of 2"
    assert listgroups.disc_sections([(1, 2), (3, 2)]) == ["Disc 1 of 3", "Disc 3 of 3"]


def test_a_song_with_no_disc_number_is_on_disc_1():
    assert listgroups.disc_sections([(None, None), (2, None)]) == ["Disc 1 of 2", "Disc 2 of 2"]
    assert listgroups.disc_sections([(0, None), (1, None)]) == ["", ""]  # one disc: none


def test_songs_on_one_disc_have_no_headings():
    assert listgroups.disc_sections([(1, 1), (1, 1)]) == ["", ""]
    assert listgroups.disc_sections([(2, 2), (2, 2)]) == ["", ""]  # disc 2 alone (a search)
    assert listgroups.disc_sections([(None, 2), (None, None)]) == ["", ""]
    assert listgroups.disc_sections([]) == []


def test_a_rows_first_is_the_first_under_its_heading():
    assert listgroups.firsts(["", "A", "A", "B", "", "B"]) == [
        False, True, False, True, False, True,
    ]  # fmt: skip
    assert listgroups.firsts([]) == []
