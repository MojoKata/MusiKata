"""The macOS .dmg's window (scripts/dmg_window.py; R1.4.1, A6.5.3): its layout, the pictures drawn
for it, what the .dmg holds, dmgbuild's settings, the check test-macos.sh runs on a built one, and
the help file's command against the Homebrew cask's.

Why: the window is built and seen only on a Mac, where CI's macOS jobs build and check it and
tier 3 looks at it. What can go wrong without a Mac (an icon or its name placed off the window,
under the title bar's share of it or under Finder's path and status bars, or over another, a grey
the names can't be read on, an arrow and "Drag" that don't stand out from it, anything more drawn
on the grey, the help file's command drifting from the cask's, a page icon that fills its square
and looks as large as the app's, the check passing a .dmg with no icons or one Spotlight indexes)
is shown here, in milliseconds."""

import os
import re
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import dmg_window as d  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n"


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _image(data):
    from PySide6.QtGui import QImage

    image = QImage()
    assert image.loadFromData(data, "PNG")
    return image


# --- the layout


def test_the_windows_bounds_are_600_by_450_with_the_title_bar_in():
    """Finder's WindowBounds take in the title bar, 30 points on the owner's Mac: the window shows
    420 points under it, and 364 when Finder's path and status bars are on."""
    assert d.WINDOW == (600, 450) and d.TITLE_BAR >= 28
    assert (d.WINDOW[0], d.WINDOW[1] - d.TITLE_BAR) == d.CONTENT
    assert d.BARS == 56


def test_every_icon_and_its_name_fit_above_finders_bars_with_room_and_none_overlaps_another():
    """Finder shows its path and status bars when the user's own View settings have them, whatever
    the .dmg asks: on the owner's Mac they cut off the bottom row's names of a1991e6's window."""
    w, h = d.CONTENT
    half = d.ICON / 2
    for name, (x, y) in d.PLACES.items():
        assert half <= x <= w - half and half <= y, name
        # the name ends clear of the bars, even under a title bar 8 points taller
        assert d.name_foot(name) + 8 + 8 <= h - d.BARS, name
    spots = list(d.PLACES.values())
    for i, (x1, y1) in enumerate(spots):
        for x2, y2 in spots[i + 1 :]:
            assert abs(x1 - x2) >= d.ICON or abs(y1 - y2) >= d.ICON


def test_the_app_and_applications_share_a_line_with_the_arrow_between_them_and_drag_above_it():
    (ax, ay), (bx, by) = d.PLACES[d.APP], d.PLACES[d.APPLICATIONS]
    assert ay == by == d.TOP and ax < bx
    start, tip = d.ARROW
    assert ax + d.ICON / 2 < start < tip < bx - d.ICON / 2
    # Drag over the arrow's length, its line in the window and clear of the arrow's head
    left, top, right, bottom = d.word_box()
    assert (left, right) == (start, tip) and d.WORD == "Drag"
    assert 0 <= top < bottom <= d.TOP - 14


def test_the_bottom_row_is_the_help_file_then_the_licenses_below_the_main_icons():
    row = [n for n, (_, y) in sorted(d.PLACES.items(), key=lambda kv: kv[1][0]) if y == d.ROW]
    assert row == [d.HELP, *d.LICENSES]
    assert d.HELP == "Fix Mac won't open.txt"
    # the main row's names end above what shows of a bottom-row icon, its page at the foot of its
    # square
    for name in (d.APP, d.APPLICATIONS):
        assert d.name_foot(name) < d.ROW + d.ICON / 2 - d.ICON * d.PAGE


def test_a_name_wider_than_its_icon_takes_two_lines_and_ends_below_them(monkeypatch):
    """The names are counted with their extensions, which Finder shows when the user's settings
    have it (the owner's Mac shows MusiKata.app), and start NAME_GAP under the icon's square."""
    assert d.name_lines(d.APP) == d.name_lines(d.APPLICATIONS) == 1
    assert d.name_lines("THIRD-PARTY-NOTICES.txt") == 2
    assert d.name_foot(d.APP) == d.TOP + d.ICON / 2 + d.NAME_GAP + d.NAME_LINE
    assert d.name_foot(d.LICENSES[1]) == d.ROW + d.ICON / 2 + d.NAME_GAP + 2 * d.NAME_LINE
    monkeypatch.setattr(d, "ICON", 64)  # "Applications" now wraps
    assert d.name_lines(d.APPLICATIONS) == 2


def _luminance(colour):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _rgb(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _rgb(colour):
    return tuple(int(colour[i : i + 2], 16) for i in (1, 3, 5))


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_black_names_read_on_the_grey_and_white_ones_would_too():
    """Finder draws the names black over a background picture, even in Dark mode, where they were
    unreadable on the dark background; on the grey black reaches 4.5:1 (WCAG's for text) and white,
    should Finder use it, 3:1."""
    assert d.GREY == "#777c85"
    assert _contrast(d.GREY, "#000000") >= 4.5
    assert _contrast(d.GREY, "#ffffff") >= 3.0
    assert round(_contrast(d.GREY, "#000000"), 1) == 5.0
    assert round(_contrast(d.GREY, "#ffffff"), 1) == 4.2


def test_drag_and_the_arrow_are_the_applications_folders_blue_darkened_to_3_to_1_on_the_grey():
    """The accent purple was 1.5:1 on the grey. The word and the arrow take the folder's hue and
    saturation, darker, and reach 3:1 (WCAG's for large bold text and for graphics)."""
    import colorsys

    def hls(colour):
        return colorsys.rgb_to_hls(*(c / 255 for c in _rgb(colour)))

    (hue, light, sat), (folder_hue, folder_light, folder_sat) = hls(d.BLUE), hls(d.FOLDER_BLUE)
    assert abs(hue - folder_hue) * 360 < 1 and abs(sat - folder_sat) < 0.02
    assert light < folder_light
    assert _contrast(d.BLUE, d.GREY) >= 3.0
    assert round(_contrast(d.BLUE, d.GREY), 2) == 3.21


# --- the pictures


def _pixels(image):
    """The image's pixels as a (height, width) array of 0xRRGGBB."""
    import numpy as np
    from PySide6.QtGui import QImage

    rgb = image.convertToFormat(QImage.Format.Format_RGB32)
    data = np.frombuffer(bytes(rgb.constBits()), dtype=np.uint32)
    return data.reshape(rgb.height(), -1)[:, : rgb.width()] & 0xFFFFFF


@pytest.mark.parametrize("scale", [1, 2])
def test_the_background_is_one_grey_with_only_drag_and_the_arrow_on_it(qapp, scale):
    """No title line, bands, rule, gradient or glow: every pixel is the grey, the blue, or a mix of
    the two where the word's and the arrow's edges are smoothed, and nothing but the grey is
    drawn outside the word and the arrow."""
    import numpy as np

    data = d.background(scale)
    assert data.startswith(PNG)
    image = _image(data)
    # the bounds' full height, so it reaches the foot under any title bar
    assert (image.width(), image.height()) == (d.WINDOW[0] * scale, d.WINDOW[1] * scale)
    pixels = _pixels(image)
    grey, blue = (np.array(_rgb(c), float) for c in (d.GREY, d.BLUE))
    colours = np.unique(pixels)
    px = np.stack([(colours >> 16) & 255, (colours >> 8) & 255, colours & 255], axis=1)
    along = np.clip((px - grey) @ (blue - grey) / ((blue - grey) @ (blue - grey)), 0, 1)
    assert np.abs(px - (grey + along[:, None] * (blue - grey))).max() <= 2
    # what isn't the grey, in points: on the arrow, or in Drag's box above it
    y, x = (np.argwhere(pixels != int(d.GREY[1:], 16)) / scale).T
    start, tip = d.ARROW
    left, top, right, _ = d.word_box()
    on_arrow = (start - 3 <= x) & (x <= tip + 1) & (abs(y - d.TOP) <= 15)
    in_word = (left <= x) & (x <= right) & (top <= y) & (y < d.TOP - 14)
    assert len(x) and (on_arrow | in_word).all()
    # the arrow's line in the blue itself, and the word: many pixels of it above the arrow
    mid = (start + tip - 14) / 2
    assert image.pixelColor(int(mid * scale), d.TOP * scale).name() == d.BLUE
    solid = pixels == int(d.BLUE[1:], 16)
    assert solid[: int((d.TOP - 14) * scale)].sum() > 20 * scale * scale
    for name, (x, _) in d.PLACES.items():  # under each name, the grey
        under = d.name_foot(name) - d.NAME_LINE / 2
        assert image.pixelColor(int(x * scale), int(under * scale)).name() == d.GREY, name
    corner = image.pixelColor(2, image.height() - 2)
    assert corner.alpha() == 255 and corner.name() == d.GREY
    # 72 dots an inch at 1x, 144 at 2x: tiffutil pairs them into one Retina picture
    assert round(image.dotsPerMeterX() * 0.0254) == 72 * scale


def _opaque_rows(image):
    return [
        y
        for y in range(image.height())
        if any(image.pixelColor(x, y).alpha() for x in range(image.width()))
    ]


@pytest.mark.parametrize("alarm", [True, False])
def test_a_bottom_row_icon_is_a_small_page_at_the_foot_of_a_clear_square(alarm):
    image = _image(d.page_icon(128, alarm))
    assert (image.width(), image.height()) == (128, 128)
    rows = _opaque_rows(image)
    assert rows[0] >= 128 * (1 - d.PAGE) - 1 and rows[-1] == 127
    reds = [
        (x, y)
        for y in rows
        for x in range(128)
        if image.pixelColor(x, y).name() == d.ALARM and image.pixelColor(x, y).alpha() == 255
    ]
    assert bool(reds) == alarm  # the help file's bold red "!", and none on the licenses'


def test_art_writes_both_backgrounds_and_both_icons(tmp_path, qapp):
    assert d.art(str(tmp_path)) == ["background.png", "background@2x.png", "help.icns", "page.icns"]
    assert (tmp_path / "background@2x.png").read_bytes().startswith(PNG)
    for icns in ("help.icns", "page.icns"):
        data = (tmp_path / icns).read_bytes()
        assert data[:4] == b"icns" and b"ic07" in data and b"ic10" in data
    assert d.icon_of(d.HELP) == "help.icns" and d.icon_of(d.LICENSES[1]) == "page.icns"


def test_the_command_line_draws_the_art_and_says_how_when_asked_wrongly(tmp_path, capsys, qapp):
    assert d.main(["art", str(tmp_path / "art")]) == 0
    assert (tmp_path / "art" / "background.png").exists()
    assert d.main(["paint"]) == 2
    assert "dmg_window.py art DIR" in capsys.readouterr().err


# --- what the .dmg holds, and dmgbuild's settings


def _stage(tmp_path):
    app = tmp_path / "dist" / "MusiKata.app"
    (app / "Contents").mkdir(parents=True)
    licenses = tmp_path / "licenses"
    licenses.mkdir()
    for name in d.LICENSES:
        (licenses / name).write_text(name)
    calls = []
    out = tmp_path / "dmg"
    d.stage(
        str(app),
        str(licenses),
        "/art",
        str(out),
        copy_app=lambda src, dst: (calls.append(("copy", src, dst)), os.makedirs(dst)),
        set_icon=lambda path, icns: calls.append(("icon", os.path.basename(path), icns)),
        set_attr=lambda path, name, value: calls.append(
            ("attr", os.path.basename(path), name, value)
        ),
    )
    return out, calls


def test_staging_copies_the_app_the_help_file_and_the_licenses_each_text_file_with_its_icon(
    tmp_path,
):
    out, calls = _stage(tmp_path)
    assert sorted(os.listdir(out)) == sorted([d.APP, d.HELP, *d.LICENSES, d.NEVER_INDEX])
    # Spotlight leaves the disk alone, so nothing of its holds the disk once the window is closed
    assert d.NEVER_INDEX == ".metadata_never_index" and (out / d.NEVER_INDEX).read_bytes() == b""
    assert calls[0] == ("copy", str(tmp_path / "dist" / "MusiKata.app"), str(out / d.APP))
    assert (out / d.HELP).read_text(encoding="utf-8") == _read(
        "packaging/macos/fix-mac-wont-open.txt"
    )
    assert (out / d.LICENSES[0]).read_text() == d.LICENSES[0]
    assert [c for c in calls if c[0] == "icon"] == [
        ("icon", d.HELP, "/art/help.icns"),
        ("icon", d.LICENSES[0], "/art/page.icns"),
        ("icon", d.LICENSES[1], "/art/page.icns"),
    ]
    # TextEdit reads the help file as UTF-8, so its › and ’ show as written
    assert ("attr", d.HELP, "com.apple.TextEncoding", "UTF-8;134217984") in calls


def test_dmgbuilds_settings_give_the_window_its_layout_background_and_the_disks_icon():
    s = d.settings("/stage", "/art", "/w/musikata.icns")
    assert s["files"] == [f"/stage/{n}" for n in (d.APP, d.HELP, *d.LICENSES, d.NEVER_INDEX)]
    assert s["symlinks"] == {"Applications": "/Applications"}
    assert s["icon"] == "/w/musikata.icns"
    assert s["background"] == "/art/background.png"  # dmgbuild finds background@2x.png beside it
    assert s["window_rect"][1] == d.WINDOW == (600, 450) and s["default_view"] == "icon-view"
    assert not any(
        s[k] for k in ("show_status_bar", "show_toolbar", "show_pathbar", "show_sidebar")
    )
    assert s["icon_size"] == 128 and s["arrange_by"] is None
    assert s["icon_locations"] == d.PLACES
    assert (s["format"], s["filesystem"]) == ("UDZO", "HFS+")


# --- the check of a built .dmg


def test_finder_flags_are_read_from_xattrs_hex_dump():
    dump = "00 00 00 00 00 00 00 00 04 00 00 00 00 00 00 00\n" + "00 " * 16
    assert d.finder_flags(dump) == d.CUSTOM_ICON
    assert d.finder_flags("") == 0


def _mounted(tmp_path):
    out, _ = _stage(tmp_path)
    (out / "Applications").symlink_to("/Applications")
    (out / ".VolumeIcon.icns").write_bytes(b"icns")
    (out / ".background.tiff").write_bytes(b"MM")
    (out / ".DS_Store").write_bytes(b"\0")
    store = {(n, "Iloc"): p for n, p in d.PLACES.items()}
    store[(".", "icvp")] = {"backgroundType": 2, "iconSize": 128.0}
    store[(".", "bwsp")] = {"ShowToolbar": False, "WindowBounds": "{{200, 200}, {600, 450}}"}
    return out, store


def test_a_dmg_as_built_has_no_problems(tmp_path):
    out, store = _mounted(tmp_path)
    assert d.problems(str(out), lambda p: d.CUSTOM_ICON, lambda p: 100, lambda p: store) == []


def test_the_check_names_each_thing_missing_or_wrong(tmp_path):
    out, store = _mounted(tmp_path)
    (out / d.LICENSES[1]).unlink()
    (out / ".background.tiff").unlink()
    (out / d.NEVER_INDEX).unlink()
    (out / "Applications").unlink()
    (out / d.HELP).write_text("old words")
    store[(d.HELP, "Iloc")] = (10, 10)
    store[(".", "bwsp")]["ShowToolbar"] = True
    no_icon = str(out / d.LICENSES[0])
    found = d.problems(
        str(out),
        lambda p: 0 if p in (str(out), no_icon) else d.CUSTOM_ICON,
        lambda p: 100,
        lambda p: store,
    )
    assert found == [
        "no Applications link to /Applications",
        "LICENSE.txt has no icon of its own (no custom-icon flag, or no resource fork)",
        "no THIRD-PARTY-NOTICES.txt",
        "Fix Mac won't open.txt isn't packaging/macos/fix-mac-wont-open.txt",
        "the disk has no icon of its own (.VolumeIcon.icns and its flag)",
        "no .metadata_never_index: Spotlight would index the disk, and can hold it",
        "no background picture (.background.*)",
        "Fix Mac won't open.txt is at (10, 10), not (150, 226)",
        "the window isn't 600 x 450 (title bar in) with nothing but icons: "
        "{'ShowToolbar': True, 'WindowBounds': '{{200, 200}, {600, 450}}'}",
    ]


def test_the_check_finds_an_icon_without_its_resource_fork_and_a_dmg_without_a_layout(tmp_path):
    out, store = _mounted(tmp_path)
    (out / ".DS_Store").unlink()
    found = d.problems(str(out), lambda p: d.CUSTOM_ICON, lambda p: 0, lambda p: store)
    assert found[-1] == "no .DS_Store: Finder would show its own window, with no layout"
    assert sum("has no icon of its own" in f for f in found) == 3
    out, store = _mounted(tmp_path / "again")
    del store[(".", "icvp")]
    found = d.problems(str(out), lambda p: d.CUSTOM_ICON, lambda p: 100, lambda p: store)
    assert found == ["the icon view isn't the background picture at 128 points: {}"]


# --- the help file, and the cask's note


def _caveats():
    cask = _read("packaging/homebrew/musikata.rb")
    m = re.search(r"^  caveats <<~EOS\n(.*?)^  EOS\n", cask, re.M | re.S)
    assert m, cask
    return m.group(1)


def test_the_help_file_gives_the_casks_command_for_the_app_in_applications():
    """The .dmg's help file and the cask's caveats (A6.5.2) say the same: one xattr command, for
    the app where each puts it, and the same way through System Settings."""
    help_text = _read("packaging/macos/fix-mac-wont-open.txt")
    commands = re.findall(r"^\s*(xattr .*)$", help_text, re.M)
    cask = re.findall(r"^\s*(xattr .*)$", _caveats(), re.M)
    assert len(commands) == len(cask) == 1
    assert commands[0] == "xattr -dr com.apple.quarantine /Applications/MusiKata.app"
    assert cask[0].replace('"#{appdir}/MusiKata.app"', "/Applications/MusiKata.app") == commands[0]
    way = "System Settings › Privacy & Security › Open Anyway"
    assert way in help_text and way in _caveats()
    assert "notarized by Apple" in help_text and "notarized by Apple" in _caveats()


def test_the_help_file_is_short_plain_text_starting_with_its_name():
    help_text = _read("packaging/macos/fix-mac-wont-open.txt")
    assert help_text.splitlines()[0] == d.HELP.removesuffix(".txt")
    assert help_text.endswith("\n") and "\r" not in help_text and "\t" not in help_text
    assert max(len(line) for line in help_text.splitlines()) <= 80
