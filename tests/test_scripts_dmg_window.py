"""The macOS .dmg's window (scripts/dmg_window.py; R1.4.1, A6.5.3): its layout, the pictures drawn
for it, what the .dmg holds, dmgbuild's settings, the check test-macos.sh runs on a built one, and
the help file's command against the Homebrew cask's.

Why: the window is built and seen only on a Mac, where CI's macOS jobs build and check it and
tier 3 looks at it. What can go wrong without a Mac (an icon placed off the window or over another,
the help file's command drifting from the cask's, a page icon that fills its square and looks as
large as the app's, the check passing a .dmg with no icons) is shown here, in milliseconds."""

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


def test_every_icon_and_its_name_fit_in_the_window_and_none_overlaps_another():
    w, h = d.WINDOW
    half = d.ICON / 2
    for name, (x, y) in d.PLACES.items():
        assert half <= x <= w - half and half <= y, name
        assert y + half + 2.5 * d.TEXT <= h, f"{name}'s name runs past the window's foot"
    spots = list(d.PLACES.values())
    for i, (x1, y1) in enumerate(spots):
        for x2, y2 in spots[i + 1 :]:
            assert abs(x1 - x2) >= d.ICON or abs(y1 - y2) >= d.ICON


def test_the_app_and_applications_share_a_line_with_the_arrow_between_them():
    (ax, ay), (bx, by) = d.PLACES[d.APP], d.PLACES[d.APPLICATIONS]
    assert ay == by == d.TOP and ax < bx
    start, tip = d.ARROW
    assert ax + d.ICON / 2 < start < tip < bx - d.ICON / 2


def test_the_bottom_row_is_the_help_file_then_the_licenses_below_the_main_icons():
    row = [n for n, (_, y) in sorted(d.PLACES.items(), key=lambda kv: kv[1][0]) if y == d.ROW]
    assert row == [d.HELP, *d.LICENSES]
    assert d.HELP == "Fix Mac won't open.txt"
    # what shows of a bottom-row icon, its page at the foot of its square, sits under the rule
    assert d.ROW + d.ICON / 2 - d.ICON * d.PAGE > d.SEPARATOR


def test_the_colours_are_the_dark_design_tokens_of_the_theme():
    theme = _read("src/musikata/qml/Theme.qml")
    for name, colour in d.TOKENS.items():
        m = re.search(rf"property color {name}: dark \? \"(#[0-9a-f]{{6}})\"", theme)
        assert m and m.group(1) == colour, name


# --- the pictures


@pytest.mark.parametrize("scale", [1, 2])
def test_the_background_is_the_windows_size_at_each_scale_with_the_arrow_in_the_accent(qapp, scale):
    data = d.background(scale)
    assert data.startswith(PNG)
    image = _image(data)
    assert (image.width(), image.height()) == (d.WINDOW[0] * scale, d.WINDOW[1] * scale)
    mid = (d.ARROW[0] + d.ARROW[1] - 14) / 2
    assert image.pixelColor(int(mid * scale), d.TOP * scale).name() == d.TOKENS["accent"]
    corner = image.pixelColor(2, image.height() - 2)
    assert corner.alpha() == 255 and corner.name() == d.TOKENS["bg"]
    # 72 dots an inch at 1x, 144 at 2x: tiffutil pairs them into one Retina picture
    assert round(image.dotsPerMeterX() * 0.0254) == 72 * scale


def test_the_background_says_what_to_do_and_points_at_the_help_file():
    assert d.TITLE == "Drag MusiKata to Applications to install"
    assert d.HINT == "Won't open the first time? See “Fix Mac won't open”"
    assert d.HINT.endswith(f"“{d.HELP.removesuffix('.txt')}”")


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
    assert sorted(os.listdir(out)) == sorted([d.APP, d.HELP, *d.LICENSES])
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
    assert s["files"] == [f"/stage/{n}" for n in (d.APP, d.HELP, *d.LICENSES)]
    assert s["symlinks"] == {"Applications": "/Applications"}
    assert s["icon"] == "/w/musikata.icns"
    assert s["background"] == "/art/background.png"  # dmgbuild finds background@2x.png beside it
    assert s["window_rect"][1] == d.WINDOW and s["default_view"] == "icon-view"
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
    store[(".", "bwsp")] = {"ShowToolbar": False, "WindowBounds": "{{200, 200}, {600, 400}}"}
    return out, store


def test_a_dmg_as_built_has_no_problems(tmp_path):
    out, store = _mounted(tmp_path)
    assert d.problems(str(out), lambda p: d.CUSTOM_ICON, lambda p: 100, lambda p: store) == []


def test_the_check_names_each_thing_missing_or_wrong(tmp_path):
    out, store = _mounted(tmp_path)
    (out / d.LICENSES[1]).unlink()
    (out / ".background.tiff").unlink()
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
        "no background picture (.background.*)",
        "Fix Mac won't open.txt is at (10, 10), not (150, 296)",
        "the window isn't 600 x 400 with nothing but icons: "
        "{'ShowToolbar': True, 'WindowBounds': '{{200, 200}, {600, 400}}'}",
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
