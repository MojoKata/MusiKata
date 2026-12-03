#!/usr/bin/env python3
"""The macOS .dmg's window (R1.4.1, A6.5.3): what Finder shows when the .dmg is opened. MusiKata's
icon, an arrow with "Drag" above it and Applications at 128 points; under them, "Fix Mac won't
open.txt" and the license files in a row along the bottom, each with an icon of its own; all on a
background picture of one grey that Finder's names, black over a picture even in Dark mode, read
on; the mounted disk with MusiKata's icon, never indexed by Spotlight, whose hold on it kept a
closed window's disk from ejecting.

    scripts/dmg_window.py art DIR                     the background, 1x and 2x, and the icons
    scripts/dmg_window.py stage APP LICENSES ART DIR  what the .dmg holds, the files' icons set
    scripts/dmg_window.py dmg STAGE ART ICNS OUT      the .dmg, with dmgbuild
    scripts/dmg_window.py check MOUNT                 a mounted .dmg's files, layout and icons

scripts/build-macos.sh runs the first three with the build's Python on the Mac (`art` before Qt is
trimmed, since it draws with Qt offscreen); scripts/test-macos.sh runs `check`. dmgbuild writes the
window's layout (Finder's .DS_Store), the background and the disk's icon itself, without driving
Finder, so it works on CI's Macs without a screen. Finder shows every icon of a window at one size,
so the bottom row's icons are their 128-point squares with a small page at the foot of each and
the rest left clear: they look small, as the design has them. docs/mockups/src/render.py draws
X06-dmg-window through this file, so the mockup shows what is built.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
HELP_SOURCE = os.path.join(ROOT, "packaging", "macos", "fix-mac-wont-open.txt")

# what the .dmg holds, by the name it shows
APP = "MusiKata.app"
HELP = "Fix Mac won't open.txt"
LICENSES = ("LICENSE.txt", "THIRD-PARTY-NOTICES.txt")
APPLICATIONS = "Applications"
VOLUME = "MusiKata"

# the window, in points: its bounds as Finder keeps them (dmgbuild's window_rect, .DS_Store's
# WindowBounds), which take in the title bar, 30 points on the owner's Mac; and what shows under it.
# The background is drawn at the bounds' full height, so it reaches the window's foot whatever the
# title bar takes.
WINDOW = (600, 450)
TITLE_BAR = 30
CONTENT = (WINDOW[0], WINDOW[1] - TITLE_BAR)
# Finder's path bar and status bar, 28 points each with their rules: Finder shows them at the
# window's foot when the user's own View settings have them, whatever the .dmg asks, so every item
# and its name fits above them too
BARS = 56
ICON, TEXT = 128, 12  # the icons' size and their names' text size
TOP, ROW = 96, 226  # the main icons' centre line, and the bottom row's
# where Finder puts each icon's centre; the bottom row in order, the help file first
PLACES = {
    APP: (160, TOP),
    APPLICATIONS: (440, TOP),
    HELP: (150, ROW),
    LICENSES[0]: (300, ROW),
    LICENSES[1]: (450, ROW),
}
PAGE = 0.4  # a bottom-row page's height, as a part of its icon's square
ARROW = (244, 356)  # from x, to its tip, on the main icons' centre line
# the word above the arrow: its text size, and its line's foot, clear of the arrow's head
WORD, WORD_SIZE, WORD_GAP = "Drag", 20, 16
# Finder's names under the icons, as the owner's Mac draws them: NAME_GAP below the icon's square,
# in lines NAME_LINE high; a name wider than its icon (at about 0.6 of TEXT a letter) wraps onto a
# second line. The names show their extensions when the user's Finder settings have them.
NAME_GAP, NAME_LINE = 10, 15
# the one grey behind everything: Finder's black names read on it at 5.0:1, white ones at 4.2:1
GREY = "#777c85"
# the Applications folder's blue as Finder drew it on the owner's Mac (its icon's most common
# colour), and the word and the arrow in it: its hue and saturation, darkened to 3.2:1 on GREY
FOLDER_BLUE = "#89c5ee"
BLUE = "#0b314c"
# the help file's red
ALARM = "#e5383b"
FONTS = ["Helvetica Neue", "Noto Sans"]  # the Mac's, then the tests' and the mockups'
# the "has a custom icon" flag of a file's or folder's Finder info (its 16 bits at byte 8)
CUSTOM_ICON = 0x0400
# what TextEdit reads a file's text as: UTF-8, so the › and ’ show as written
TEXT_ENCODING = "UTF-8;134217984"
# an empty file at the disk's top that keeps Spotlight from indexing it: on the owner's Mac its mds
# held the disk, so it wouldn't eject once its window was closed
NEVER_INDEX = ".metadata_never_index"


# --- the layout
# ---------------------------------------------------------------------------------


def name_lines(name: str) -> int:
    """How many lines Finder takes for the name of the item `name`, its extension shown: two when
    it is wider than its icon."""
    return 1 if len(name) * TEXT * 0.6 <= ICON else 2


def name_foot(name: str) -> float:
    """How far down the window, under its title bar, the name of the item `name` ends."""
    return PLACES[name][1] + ICON / 2 + NAME_GAP + name_lines(name) * NAME_LINE


def word_box() -> tuple[float, float, float, float]:
    """Where WORD goes, as (left, top, right, bottom): over the arrow's length, its line's foot
    WORD_GAP above the arrow, its line half again as high as its text."""
    start, tip = ARROW
    foot = TOP - WORD_GAP
    return (start, foot - WORD_SIZE * 1.5, tip, foot)


# --- the pictures
# ---------------------------------------------------------------------------------


def paint(p) -> None:
    """The background, WINDOW points wide and high, onto the QPainter `p`: GREY, with the arrow
    between the main icons and WORD above it, in BLUE. Finder draws the icons and their names over
    it."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPen, QPolygonF

    w, h = WINDOW
    p.fillRect(QRectF(0, 0, w, h), QColor(GREY))
    blue = QColor(BLUE)
    start, tip = ARROW
    pen = QPen(blue, 5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(start, TOP), QPointF(tip - 14, TOP))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(blue)
    p.drawPolygon(
        QPolygonF([QPointF(tip, TOP), QPointF(tip - 22, TOP - 14), QPointF(tip - 22, TOP + 14)])
    )
    font = QFont()
    font.setFamilies(FONTS)
    font.setPixelSize(WORD_SIZE)
    font.setWeight(QFont.Weight.Bold)
    p.setFont(font)
    p.setPen(blue)
    left, top, right, bottom = word_box()
    p.drawText(QRectF(left, top, right - left, bottom - top), Qt.AlignmentFlag.AlignCenter, WORD)


def paint_page(p, x: float, y: float, size: float, alarm: bool) -> None:
    """A bottom-row file's icon in the square (x, y, size): a text page PAGE of its height at the
    square's foot, the rest clear. The help file's (`alarm`) has a bold red "!" in place of the
    lines of text."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainterPath, QPen

    h = size * PAGE
    w, fold = h * 0.78, h * 0.28
    left, top = x + (size - w) / 2, y + size - h
    page = QPainterPath()
    page.moveTo(left, top)
    page.lineTo(left + w - fold, top)
    page.lineTo(left + w, top + fold)
    page.lineTo(left + w, top + h)
    page.lineTo(left, top + h)
    page.closeSubpath()
    p.setRenderHint(p.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#c9cdd8"), max(1.0, h / 42)))
    p.setBrush(QColor("#f4f5f8"))
    p.drawPath(page)
    if alarm:
        cx = left + w / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ALARM))
        p.drawRoundedRect(
            QRectF(cx - h * 0.08, top + h * 0.3, h * 0.16, h * 0.42), h * 0.06, h * 0.06
        )
        p.drawEllipse(QRectF(cx - h * 0.09, top + h * 0.77, h * 0.18, h * 0.18))
        return
    p.setPen(QPen(QColor("#b8bdc9"), max(1.0, h / 35)))
    for i in range(5):
        at = top + h * (0.4 + i * 0.11)
        p.drawLine(QPointF(left + w * 0.15, at), QPointF(left + w * 0.82, at))


def _png(width: int, height: int, scale: int, draw: Callable) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage, QPainter

    image = QImage(width * scale, height * scale, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    # 72 dots an inch at 1x and 144 at 2x, so the pair makes one Retina picture (tiffutil)
    image.setDotsPerMeterX(round(72 * scale / 0.0254))
    image.setDotsPerMeterY(round(72 * scale / 0.0254))
    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.scale(scale, scale)
    draw(p)
    p.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data.data())


def background(scale: int) -> bytes:
    """The background picture at `scale` (1, or 2 for Retina), as a PNG."""
    return _png(*WINDOW, scale, paint)


def page_icon(size: int, alarm: bool) -> bytes:
    """A bottom-row file's icon, `size` pixels square, as a PNG."""
    return _png(size, size, 1, lambda p: paint_page(p, 0, 0, size, alarm))


def art(out: str) -> list[str]:
    """Writes into `out` the background at 1x and 2x (background.png and background@2x.png, which
    dmgbuild makes one Retina .tiff of) and the bottom row's icons (help.icns, page.icns)."""
    import app_icon

    os.makedirs(out, exist_ok=True)
    made = {
        "background.png": background(1),
        "background@2x.png": background(2),
        "help.icns": app_icon.icns({t: page_icon(s, True) for t, s in app_icon.ICNS_TYPES}),
        "page.icns": app_icon.icns({t: page_icon(s, False) for t, s in app_icon.ICNS_TYPES}),
    }
    for name, data in made.items():
        with open(os.path.join(out, name), "wb") as f:
            f.write(data)
    return sorted(made)


# --- what the .dmg holds, and its window
# ---------------------------------------------------------------------------------


def icon_of(name: str) -> str:
    """The icon file of `art` a bottom-row file takes."""
    return "help.icns" if name == HELP else "page.icns"


def stage(
    app: str,
    licenses: str,
    art_dir: str,
    out: str,
    copy_app: Callable[[str, str], None],
    set_icon: Callable[[str, str], None],
    set_attr: Callable[[str, str, str], None],
) -> None:
    """Puts into `out` what the .dmg holds: the app (copied by `copy_app`, which keeps its
    signature), the help file from packaging/macos, the license files from `licenses` and the empty
    NEVER_INDEX; then gives each text file its icon from `art_dir` (`set_icon`), and the help file
    the text encoding TextEdit reads it in (`set_attr`)."""
    os.makedirs(out, exist_ok=True)
    copy_app(app, os.path.join(out, APP))
    open(os.path.join(out, NEVER_INDEX), "wb").close()
    shutil.copyfile(HELP_SOURCE, os.path.join(out, HELP))
    for name in LICENSES:
        shutil.copyfile(os.path.join(licenses, name), os.path.join(out, name))
    set_attr(os.path.join(out, HELP), "com.apple.TextEncoding", TEXT_ENCODING)
    for name in (HELP, *LICENSES):
        set_icon(os.path.join(out, name), os.path.join(art_dir, icon_of(name)))


def settings(staged: str, art_dir: str, volume_icon: str) -> dict:
    """dmgbuild's settings for the .dmg of the folder `staged` (made by `stage`): its files, the
    link to Applications, the disk's icon, the background, and the window, WINDOW with its title
    bar, asking for no toolbar, sidebar, path or status bar (Finder still shows the last two when
    the user's own settings have them, and the layout leaves them BARS), its icons where PLACES
    puts them."""
    return {
        "format": "UDZO",
        "filesystem": "HFS+",
        "files": [os.path.join(staged, name) for name in (APP, HELP, *LICENSES, NEVER_INDEX)],
        "symlinks": {APPLICATIONS: "/Applications"},
        "icon": volume_icon,
        "background": os.path.join(art_dir, "background.png"),
        "window_rect": ((200, 200), WINDOW),
        "default_view": "icon-view",
        "show_status_bar": False,
        "show_tab_view": False,
        "show_toolbar": False,
        "show_pathbar": False,
        "show_sidebar": False,
        "show_icon_preview": False,
        "arrange_by": None,
        "label_pos": "bottom",
        "icon_size": ICON,
        "text_size": TEXT,
        "icon_locations": dict(PLACES),
    }


# --- checking a built .dmg
# ---------------------------------------------------------------------------------


def finder_flags(hexdump: str) -> int:
    """The Finder flags of a Finder info `xattr -px` printed (32 bytes in hex, in lines); 0 when
    there is none."""
    data = bytes.fromhex("".join(hexdump.split()))
    return struct.unpack_from(">H", data, 8)[0] if len(data) >= 10 else 0


def problems(
    mount: str,
    flags: Callable[[str], int],
    fork: Callable[[str], int],
    store: Callable[[str], dict],
) -> list[str]:
    """What is wrong with the .dmg mounted at `mount`, each said as it would be seen. `flags` gives
    a path's Finder flags, `fork` the size of its resource fork (where its custom icon is), and
    `store` a .DS_Store's records as {(name, code): value}."""
    found = []

    def at(name: str) -> str:
        return os.path.join(mount, name)

    if not os.path.isdir(at(APP)):
        found.append(f"no {APP}")
    if not os.path.islink(at(APPLICATIONS)) or os.readlink(at(APPLICATIONS)) != "/Applications":
        found.append("no Applications link to /Applications")
    for name in (HELP, *LICENSES):
        if not os.path.isfile(at(name)):
            found.append(f"no {name}")
        elif not (flags(at(name)) & CUSTOM_ICON and fork(at(name)) > 0):
            found.append(
                f"{name} has no icon of its own (no custom-icon flag, or no resource fork)"
            )
    if os.path.isfile(at(HELP)):
        with open(at(HELP), encoding="utf-8") as f, open(HELP_SOURCE, encoding="utf-8") as g:
            if f.read() != g.read():
                found.append(f"{HELP} isn't packaging/macos/fix-mac-wont-open.txt")
    if not (os.path.isfile(at(".VolumeIcon.icns")) and flags(mount) & CUSTOM_ICON):
        found.append("the disk has no icon of its own (.VolumeIcon.icns and its flag)")
    if not os.path.isfile(at(NEVER_INDEX)):
        found.append(f"no {NEVER_INDEX}: Spotlight would index the disk, and can hold it")
    if not any(n.startswith(".background.") for n in os.listdir(mount)):
        found.append("no background picture (.background.*)")
    if not os.path.isfile(at(".DS_Store")):
        found.append("no .DS_Store: Finder would show its own window, with no layout")
        return found
    records = store(at(".DS_Store"))
    for name, place in PLACES.items():
        if tuple(records.get((name, "Iloc"), ())) != place:
            found.append(f"{name} is at {records.get((name, 'Iloc'))}, not {place}")
    icvp = records.get((".", "icvp")) or {}
    if icvp.get("backgroundType") != 2 or icvp.get("iconSize") != ICON:
        found.append(f"the icon view isn't the background picture at {ICON} points: {icvp}")
    bwsp = records.get((".", "bwsp")) or {}
    bars = [
        k for k in ("ShowToolbar", "ShowSidebar", "ShowStatusBar", "ShowPathbar") if bwsp.get(k)
    ]
    if bars or f"{{{WINDOW[0]}, {WINDOW[1]}}}" not in bwsp.get("WindowBounds", ""):
        found.append(
            f"the window isn't {WINDOW[0]} x {WINDOW[1]} (title bar in) with nothing but icons: "
            f"{bwsp}"
        )
    return found


# --- the Mac's side: run by build-macos.sh and test-macos.sh, never in tier 1
# ---------------------------------------------------------------------------------


def _ditto(src: str, dst: str) -> None:  # pragma: no cover - macOS only, run by build-macos.sh
    subprocess.run(["ditto", src, dst], check=True)


def _set_attr(path: str, name: str, value: str) -> None:  # pragma: no cover - macOS only
    subprocess.run(["xattr", "-w", name, value, path], check=True)


def _set_icon(path: str, icns: str) -> None:  # pragma: no cover - macOS only
    """Gives the file at `path` the icon `icns`, as Finder's Get Info does: in its resource fork,
    with the custom-icon flag set (AppKit, through PyObjC, which the build installs)."""
    from AppKit import NSImage, NSWorkspace

    image = NSImage.alloc().initWithContentsOfFile_(icns)
    if image is None:
        raise SystemExit(f"dmg_window.py: AppKit can't read {icns}")
    if not NSWorkspace.sharedWorkspace().setIcon_forFile_options_(image, path, 0):
        raise SystemExit(f"dmg_window.py: AppKit didn't give {path} its icon")


def _flags(path: str) -> int:  # pragma: no cover - macOS only, run by test-macos.sh
    r = subprocess.run(
        ["xattr", "-px", "com.apple.FinderInfo", path], capture_output=True, text=True
    )
    return finder_flags(r.stdout) if r.returncode == 0 else 0


def _fork(path: str) -> int:  # pragma: no cover - macOS only
    try:
        return os.stat(os.path.join(path, "..namedfork", "rsrc")).st_size
    except OSError:
        return 0


def _store(path: str) -> dict:  # pragma: no cover - macOS only
    from ds_store import DSStore

    with DSStore.open(path, "r") as d:
        return {(e.filename, e.code.decode("latin-1")): e.value for e in d}


def _dmg(out: str, options: dict) -> None:  # pragma: no cover - macOS only
    import dmgbuild

    dmgbuild.build_dmg(out, VOLUME, settings=options)


def main(argv: list[str]) -> int:
    kind, args = (argv[0], argv[1:]) if argv else ("", [])
    if kind == "art" and len(args) == 1:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QGuiApplication

        _app = QGuiApplication.instance() or QGuiApplication(["dmg_window"])
        print(f"dmg_window.py: {', '.join(art(args[0]))}")
        return 0
    if kind == "stage" and len(args) == 4:  # pragma: no cover - macOS only
        stage(*args, copy_app=_ditto, set_icon=_set_icon, set_attr=_set_attr)
        return 0
    if kind == "dmg" and len(args) == 4:  # pragma: no cover - macOS only
        _dmg(args[3], settings(*args[:3]))
        return 0
    if kind == "check" and len(args) == 1:  # pragma: no cover - macOS only
        found = problems(args[0], _flags, _fork, _store)
        for what in found:
            print(f"dmg_window.py: the .dmg's window: {what}", file=sys.stderr)
        return 1 if found else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
