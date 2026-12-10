"""The cover's colour (src/musikata/tints.py; R6.2.2): the dominant colour of a cover's thumbnail,
the tint a view draws from it, dark enough for every text over it, picked off the GUI thread and
kept beside the thumbnail in the cover cache, which the cache's trim takes with it.

Why: an album's page, Now Playing and Folders' Cards take their colour from it; a tint picked from
the wrong pixels shows another album's mood, one too light makes the text over it unreadable
(R18.4), and one picked on the GUI thread, or every time it is shown, makes scrolling stutter."""

import os
import threading

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PySide6.QtGui import QColor, QImage
from waits import WAIT

from musikata import covers, tints

MUTED = (0x99 / 255, 0xA0 / 255, 0xB2 / 255)  # Theme.muted, the faintest text over a tint


def image(*bands):
    """A 64-pixel square image of horizontal bands, each (colour, rows)."""
    out = QImage(64, 64, QImage.Format.Format_RGB32)
    y = 0
    for colour, rows in bands:
        for row in range(y, y + rows):
            for x in range(64):
                out.setPixelColor(x, row, QColor(colour))
        y += rows
    return out


def contrast(a, b):
    la, lb = tints.luminance(a), tints.luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def rgb_of(text):
    return tuple(int(text[i : i + 2], 16) / 255 for i in (1, 3, 5))


def test_the_pixels_are_read_as_rows_of_red_green_and_blue_every_few_each_way():
    got = tints.pixels_of(image(("#3366cc", 32), ("#cc3311", 32)), step=4)
    assert got.shape == (256, 3) and got.dtype == np.uint8
    assert got[0].tolist() == [0x33, 0x66, 0xCC] and got[-1].tolist() == [0xCC, 0x33, 0x11]
    assert tints.pixels_of(QImage()).shape == (0, 3)


def test_the_bottom_strip_alone_is_read_for_the_shade():
    cover = image(("#ffffff", 44), ("#101010", 20))  # light above, dark along its foot
    strip = tints.pixels_of(cover, step=1, foot=tints.STRIP)
    assert strip.shape == (20 * 64, 3) and set(map(tuple, strip.tolist())) == {(16, 16, 16)}
    assert tints.pixels_of(cover, step=1, foot=0.0).shape == (64, 3)  # a row at least


@pytest.mark.parametrize(
    "colour, shade",
    [
        ("#000000", "white"),
        ("#2255cc", "white"),
        ("#757575", "white"),  # luminance 0.178: just under the split (0.179)
        ("#767676", "black"),  # 0.181: just over it
        ("#ffffff", "black"),
        ("#e8e4d0", "black"),
        ("#ffd400", "black"),  # a bright yellow: black reads on it, white wouldn't
    ],
)
def test_the_bars_are_black_over_a_light_strip_and_white_over_a_dark_one(colour, shade):
    pixels = tints.pixels_of(image((colour, 64)))
    assert tints.shade_of(pixels) == shade
    assert tints.shade_of(np.zeros((0, 3), np.uint8)) == "white"  # none: as before


@given(st.tuples(*[st.integers(0, 255)] * 3))
@settings(max_examples=50, derandomize=True)
def test_the_shade_picked_contrasts_more_with_the_strip_than_the_other(rgb):
    # R2.6.1's "readable on any cover": the shade that contrasts more, by WCAG's ratio
    shade = tints.shade_of(np.array([rgb], np.uint8))
    strip = tuple(c / 255 for c in rgb)
    black, white = contrast(strip, (0, 0, 0)), contrast(strip, (1, 1, 1))
    assert (shade == "black") == (black > white) or black == pytest.approx(white, rel=1e-3)


def test_the_dominant_colour_is_the_hue_holding_most_colour_not_most_pixels():
    blue_most = tints.pixels_of(image(("#2255cc", 40), ("#cc2222", 24)))
    assert tints.dominant(blue_most) == pytest.approx((0x22, 0x55, 0xCC), abs=1)
    # a few vivid pixels outweigh many dull ones of another hue
    vivid = tints.pixels_of(image(("#6b6f66", 48), ("#e02020", 16)))
    r, g, b = tints.dominant(vivid)
    assert r > 200 and g < 40 and b < 40


@pytest.mark.parametrize("colours", [("#808080",), ("#000000",), ("#ffffff", "#111111")])
def test_a_cover_of_greys_black_and_white_has_no_colour(colours):
    bands = [(c, 64 // len(colours)) for c in colours]
    assert tints.dominant(tints.pixels_of(image(*bands))) is None
    assert tints.dominant(np.zeros((0, 3), np.uint8)) is None
    assert tints.tint_of(None) == ""


@settings(max_examples=50, derandomize=True)
@given(st.tuples(*[st.integers(0, 255)] * 3))
def test_every_tint_keeps_the_faintest_text_readable_over_it(colour):
    """R18.4: muted text at 4.5:1 or more over any tint, whatever the cover's hue."""
    tint = tints.tint_of(colour)
    assert len(tint) == 7 and tint.startswith("#")
    assert contrast(MUTED, rgb_of(tint)) >= 4.5


def test_a_tint_keeps_its_covers_hue():
    tint = QColor(tints.tint_of((0x22, 0x55, 0xCC)))
    assert abs(tint.hsvHueF() - QColor("#2255cc").hsvHueF()) < 0.02 and tint.hsvSaturationF() > 0.5


def test_a_covers_colour_is_named_for_its_thumbnail_or_its_mosaic():
    assert tints.name_of("image://covers/" + "a" * 32) == "a" * 32
    mosaic = "image://covers/mosaic/" + "+".join(["b" * 32, "c" * 32])
    assert tints.name_of(mosaic) == covers.mosaic_name(["b" * 32, "c" * 32])
    assert tints.name_of("") is None and tints.name_of("image://covers/") is None
    assert tints.name_of("file:///x.png") is None


class Pictures:
    """Covers.image's stand-in: each name's image, counting the asks and their threads."""

    def __init__(self, images):
        self.images, self.asked, self.threads = images, [], set()

    def __call__(self, name, side):
        self.asked.append((name, side))
        self.threads.add(threading.current_thread().name)
        found = self.images.get(name)
        if isinstance(found, BaseException):
            raise found
        return found if found is not None else QImage()


BLUE, GREY, NONE, BROKEN = "a" * 32, "b" * 32, "c" * 32, "d" * 32


@pytest.fixture
def made(tmp_path, qapp):
    pictures = Pictures({
        BLUE: image(("#2255cc", 64)), GREY: image(("#777777", 64)),
        BROKEN: RuntimeError("a cover that breaks"),
    })  # fmt: skip
    made_ = []

    def make():
        t = tints.Tints(pictures, str(tmp_path / "cache"))
        made_.append(t)
        return t

    yield make, pictures, tmp_path / "cache"
    for t in made_:
        t.close()


def url(name):
    return "image://covers/" + name


def test_a_colour_is_picked_off_the_gui_thread_kept_in_the_cache_and_read_from_there(made, qtbot):
    make, pictures, cache = made
    t = make()
    assert t.of(url(BLUE)) == "" and t.property("revision") == 0  # being picked
    with qtbot.waitSignal(t.changed, timeout=WAIT):
        pass
    tint = t.of(url(BLUE))
    assert tint == tints.tint_of((0x22, 0x55, 0xCC)) and t.property("revision") == 1
    assert pictures.asked == [(BLUE, tints.SIDE)] and pictures.threads == {"tints"}
    assert (cache / (BLUE + "-colour")).read_text().strip() == tint
    assert covers.cached_name(BLUE + "-colour") == BLUE  # the cache's trim takes it with its cover
    again = make()
    again.of(url(BLUE))
    again.wait()
    qtbot.waitUntil(lambda: again.of(url(BLUE)) == tint, timeout=WAIT)
    assert pictures.asked == [(BLUE, tints.SIDE)]  # kept: not picked again
    assert not again.busy


def test_greys_are_kept_as_none_and_a_cover_not_shown_or_broken_as_nothing(made, qtbot, caplog):
    make, pictures, cache = made
    t = make()
    for name in (GREY, NONE, BROKEN):
        t.of(url(name))
    t.of("")
    t.of(url(GREY))  # asked again while it is picked: once
    t.wait()
    qtbot.waitUntil(lambda: all(url(n) in t._known for n in (GREY, NONE, BROKEN)), timeout=WAIT)
    assert [t.of(url(n)) for n in (GREY, NONE, BROKEN)] == ["", "", ""]
    assert (cache / (GREY + "-colour")).read_text().strip() == "none"
    assert not (cache / (NONE + "-colour")).exists()  # no cover yet: picked when one is found
    assert "couldn't pick the colour" in caplog.text
    assert sorted(name for name, _ in pictures.asked) == sorted([GREY, NONE, BROKEN])
    # nothing to tint; the grey's shade came, read again once, and none for no cover or a broken one
    assert t.property("revision") == 1
    assert [t.shade(url(n)) for n in (GREY, NONE, BROKEN)] == ["black", "", ""]


def test_a_covers_shade_is_picked_with_its_colour_kept_beside_it_and_shown_with_tinting_off(
    made, qtbot
):
    make, pictures, cache = made
    t = make()
    t.set_on(False)  # Tint views with the cover's colour off (R13.8): the shade still comes
    assert t.shade(url(BLUE)) == "" and t.of(url(BLUE)) == ""
    with qtbot.waitSignal(t.changed, timeout=WAIT):
        pass
    assert t.shade(url(BLUE)) == "white" and t.of(url(BLUE)) == ""
    assert (cache / (BLUE + "-shade")).read_text().strip() == "white"
    assert covers.cached_name(BLUE + "-shade") == BLUE  # the cache's trim takes it with its cover
    again = make()
    again.shade(url(BLUE))
    again.wait()
    qtbot.waitUntil(lambda: again.shade(url(BLUE)) == "white", timeout=WAIT)
    assert pictures.asked == [(BLUE, tints.SIDE)]  # kept: not picked again


def test_a_colour_kept_before_shades_were_has_its_shade_picked_and_its_colour_read(made, qtbot):
    make, pictures, cache = made
    os.makedirs(cache)
    (cache / (BLUE + "-colour")).write_text("#123456\n")  # an older MusiKata's cache
    t = make()
    t.of(url(BLUE))
    with qtbot.waitSignal(t.changed, timeout=WAIT):
        pass
    assert t.of(url(BLUE)) == "#123456" and t.shade(url(BLUE)) == "white"
    assert (cache / (BLUE + "-colour")).read_text().strip() == "#123456"  # kept as it was


def test_a_kept_shade_that_isnt_one_or_cant_be_read_is_picked_again(tmp_path, caplog):
    path = tmp_path / "x-shade"
    path.write_text("grey\n")
    assert tints._read_shade(str(path)) is None and "isn't a shade" in caplog.text
    path.write_bytes(b"\xff\xfe")
    assert tints._read_shade(str(path)) is None and "couldn't be read" in caplog.text
    path.write_text("black\n")
    assert tints._read_shade(str(path)) == "black"
    assert tints._read_shade(str(tmp_path / "none-shade")) is None


def test_a_kept_colour_that_isnt_one_is_picked_again(made, qtbot, caplog):
    make, pictures, cache = made
    os.makedirs(cache)
    (cache / (BLUE + "-colour")).write_text("blue\n")
    t = make()
    t.of(url(BLUE))
    with qtbot.waitSignal(t.changed, timeout=WAIT):
        pass
    assert t.of(url(BLUE)).startswith("#") and "isn't a colour" in caplog.text
    assert (cache / (BLUE + "-colour")).read_text().strip() == t.of(url(BLUE))


def test_a_cache_that_cant_be_written_costs_only_time(made, qtbot, caplog, tmp_path):
    make, pictures, cache = made
    cache.write_text("a file where the folder would be")
    t = make()
    t.of(url(BLUE))
    with qtbot.waitSignal(t.changed, timeout=WAIT):
        pass
    assert t.of(url(BLUE)).startswith("#") and "couldn't be kept" in caplog.text
    assert tints._read(str(cache / "x-colour")) is None  # nothing there: none kept


def test_a_kept_colour_that_cant_be_read_is_picked_again(tmp_path, caplog):
    path = tmp_path / "x-colour"
    path.write_bytes(b"\xff\xfe")
    assert tints._read(str(path)) is None and "couldn't be read" in caplog.text
    path.write_text("#12345z")
    assert tints._read(str(path)) is None


def test_once_closed_nothing_more_is_picked(made):
    make, pictures, _ = made
    t = make()
    t.close()
    assert t.of(url(BLUE)) == "" and pictures.asked == []
    t.close()  # again: nothing to stop
