#!/usr/bin/env python3
"""The macOS .dmg's window (R1.4.1, A6.5.3): what Finder shows when the .dmg is opened. MusiKata's
icon, an arrow and Applications at 128 points, on a background picture in MusiKata's colours that
says what to do; under them, "Fix Mac won't open.txt" and the license files in a row along the
bottom, each with an icon of its own; the mounted disk with MusiKata's icon.

    scripts/dmg_window.py art DIR                     the background, 1x and 2x, and the icons
    scripts/dmg_window.py stage APP LICENSES ART DIR  what the .dmg holds, the files' icons set
    scripts/dmg_window.py dmg STAGE ART ICNS OUT      the .dmg, with dmgbuild
    scripts/dmg_window.py check MOUNT                 a mounted .dmg's files, layout and icons

scripts/build-macos.sh runs the first three with the build's Python on the Mac (`art` before Qt is
trimmed, since it draws with Qt offscreen); scripts/test-macos.sh runs `check`. dmgbuild writes the
window's layout (Finder's .DS_Store), the background and the disk's icon itself, without driving
Finder, so it works on CI's Macs without a screen. Finder shows every icon of a window at one size,
so the bottom row's icons are their 128-point squares with a small page at the foot of each and
the rest left clear: they look small, as the design has them (docs/mockups, X06-dmg-window).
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

# the window, in points: its size, the icons' size and their names' text size
WINDOW = (600, 400)
ICON, TEXT = 128, 12
TOP, ROW = 140, 296  # the main icons' centre line, and the bottom row's
# where Finder puts each icon's centre; the bottom row in order, the help file first
PLACES = {
    APP: (160, TOP),
    APPLICATIONS: (440, TOP),
    HELP: (150, ROW),
    LICENSES[0]: (300, ROW),
    LICENSES[1]: (450, ROW),
}
PAGE = 0.4  # a bottom-row page's height, as a part of its icon's square
TITLE = "Drag MusiKata to Applications to install"
HINT = "Won't open the first time? See “Fix Mac won't open”"
ARROW = (244, 356)  # from x, to its tip, on the main icons' centre line
SEPARATOR = 278  # the line above the bottom row
# the design tokens of R6.2, dark (src/musikata/qml/Theme.qml), and the help file's red
TOKENS = {
    "bg": "#0e1014",
    "surface": "#171a21",
    "border": "#232731",
    "text": "#eceef4",
    "accent": "#a78bfa",
    "warn": "#fbbf24",
}
ALARM = "#e5383b"
FONTS = ["Helvetica Neue", "Noto Sans"]  # the Mac's, then the tests' and the mockups'
# the "has a custom icon" flag of a file's or folder's Finder info (its 16 bits at byte 8)
CUSTOM_ICON = 0x0400
# what TextEdit reads a file's text as: UTF-8, so the › and ’ show as written
TEXT_ENCODING = "UTF-8;134217984"


# --- the pictures
# ---------------------------------------------------------------------------------


def paint(p) -> None:
    """The background, WINDOW points wide and high, onto the QPainter `p`: MusiKata's colours, a
    soft glow behind each main icon, the line saying what to do, the arrow between the icons, the
    line pointing at the help file, and a rule above the bottom row. Finder draws the icons and
    their names over it."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPen, QPolygonF, QRadialGradient

    w, h = WINDOW
    fill = QLinearGradient(0, 0, 0, h)
    fill.setColorAt(0, QColor(TOKENS["surface"]))
    fill.setColorAt(1, QColor(TOKENS["bg"]))
    p.fillRect(QRectF(0, 0, w, h), fill)
    for name in (APP, APPLICATIONS):
        x, y = PLACES[name]
        glow = QRadialGradient(x, y, 110)
        accent = QColor(TOKENS["accent"])
        accent.setAlphaF(0.16)
        glow.setColorAt(0, accent)
        accent.setAlphaF(0.0)
        glow.setColorAt(1, accent)
        p.fillRect(QRectF(x - 110, y - 110, 220, 220), glow)

    def line(words: str, y: float, size: int, colour: str) -> None:
        font = QFont()
        font.setFamilies(FONTS)
        font.setPixelSize(size)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(colour))
        p.drawText(QRectF(0, y, w, size * 1.5), Qt.AlignmentFlag.AlignCenter, words)

    line(TITLE, 28, 16, TOKENS["text"])
    line(HINT, 236, 13, TOKENS["warn"])
    p.setPen(QPen(QColor(TOKENS["border"]), 1))
    p.drawLine(QPointF(40, SEPARATOR), QPointF(w - 40, SEPARATOR))
    start, tip = ARROW
    accent = QColor(TOKENS["accent"])
    pen = QPen(accent, 5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(start, TOP), QPointF(tip - 14, TOP))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(accent)
    p.drawPolygon(
        QPolygonF([QPointF(tip, TOP), QPointF(tip - 22, TOP - 14), QPointF(tip - 22, TOP + 14)])
    )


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
    signature), the help file from packaging/macos and the license files from `licenses`; then
    gives each text file its icon from `art_dir` (`set_icon`), and the help file the text encoding
    TextEdit reads it in (`set_attr`)."""
    os.makedirs(out, exist_ok=True)
    copy_app(app, os.path.join(out, APP))
    shutil.copyfile(HELP_SOURCE, os.path.join(out, HELP))
    for name in LICENSES:
        shutil.copyfile(os.path.join(licenses, name), os.path.join(out, name))
    set_attr(os.path.join(out, HELP), "com.apple.TextEncoding", TEXT_ENCODING)
    for name in (HELP, *LICENSES):
        set_icon(os.path.join(out, name), os.path.join(art_dir, icon_of(name)))


def settings(staged: str, art_dir: str, volume_icon: str) -> dict:
    """dmgbuild's settings for the .dmg of the folder `staged` (made by `stage`): its files, the
    link to Applications, the disk's icon, the background, and the window, with no toolbar, sidebar,
    path or status bar, its icons where PLACES puts them."""
    return {
        "format": "UDZO",
        "filesystem": "HFS+",
        "files": [os.path.join(staged, name) for name in (APP, HELP, *LICENSES)],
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
    shown = [
        k for k in ("ShowToolbar", "ShowSidebar", "ShowStatusBar", "ShowPathbar") if bwsp.get(k)
    ]
    if shown or f"{{{WINDOW[0]}, {WINDOW[1]}}}" not in bwsp.get("WindowBounds", ""):
        found.append(f"the window isn't {WINDOW[0]} x {WINDOW[1]} with nothing but icons: {bwsp}")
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
