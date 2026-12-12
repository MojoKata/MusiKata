#!/usr/bin/env python3
"""The license files every build carries (A6.6): MusiKata's own license as LICENSE.txt, and
THIRD-PARTY-NOTICES.txt, every part the build carries that others made, with its version, its
license, the license's text and where its source is.

    scripts/third_party_notices.py write OUT [--frozen] [--extra TITLE=FILE ...]

Run with the Python the build carries, after it installed what it carries: the notices are made
from that Python's own LICENSE.txt and from the packages installed beside it (their metadata,
their license files and the libraries their wheels bundle), so they can't fall behind a pin. The
packages are the ones packaging/versions.env pins for running MusiKata (PYSIDE's three, RUNTIME, and
the platform's media controls, MEDIA_WINDOWS or MEDIA_MACOS, A4.5), and with --frozen PyInstaller,
whose bootloader starts the Windows and macOS builds; each must be
installed at its pinned version, or nothing is written. --extra adds a part the build copies from
elsewhere (the AppImage's xcb-util libraries), with its license text from FILE. Chromaprint's
fpcalc, which every build carries (A7.3), is named at the version its pins in versions.env give
(FPCALC_<PLATFORM>_URL), with Chromaprint's own license (packaging/licenses/Chromaprint.txt) and the
LGPL-2.1 of the FFmpeg built into it. EFF's short word list #1, which pairing shows its words from
(A8.8), is named with its license, CC BY 3.0 US.

A package whose wheel doesn't carry its license's text (PySide6 and shiboken6, whose wheels carry
only a note for Qt's commercial licensees, and most of PyObjC's) gets it from packaging/licenses/,
as does FFmpeg, which PyAV's wheels carry built.
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import os
import platform
import re
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
LICENSES = os.path.join(ROOT, "packaging", "licenses")
RULE = "=" * 78
LICENSE_FILE = re.compile(r"(?i)^(licen[cs]e|copying|notice|authors)[^/]*$")

# the PyObjC packages of MEDIA_MACOS whose wheels carry no license file
PYOBJC_WITHOUT_LICENSE = (
    "pyobjc-core",
    "pyobjc-framework-avfoundation",
    "pyobjc-framework-coreaudio",
    "pyobjc-framework-coremedia",
    "pyobjc-framework-mediaplayer",
)
# the platform's media controls (A4.5), by sys.platform
MEDIA = {"win32": "MEDIA_WINDOWS", "darwin": "MEDIA_MACOS"}

# what packaging/licenses/ adds to a package, and why: the license MusiKata takes it under, and
# the texts of that license
QT_SOURCE = "https://code.qt.io/cgit/ (each module's repository at the tag v{version})"
ADDED = {
    "pyside6-essentials": (
        "Qt {version} and its Python binding, the open-source edition: MusiKata takes them under "
        "the GNU Lesser General Public License, version 3 (LGPL-3.0-only; its text below, with "
        "the GNU GPL version 3 it builds on in LICENSE.txt). Source: " + QT_SOURCE + " and "
        "https://code.qt.io/cgit/pyside/pyside-setup.git/ (v{version}).",
        ["LGPL-3.txt"],
    ),
    "pyside6-addons": (
        "Qt {version}'s add-on modules (Qt Multimedia among them) and their Python binding, the "
        "open-source edition, under the LGPL-3.0-only, as PySide6-Essentials above.",
        [],
    ),
    "shiboken6": (
        "The runtime of PySide6's bindings, under the LGPL-3.0-only, as PySide6-Essentials above.",
        [],
    ),
    **{
        name: (
            "PyObjC's wheels carry its license's text in some of them only: it is under the MIT "
            "license (its text below, as pyobjc-framework-Cocoa's wheel has it). Source: "
            "https://github.com/ronaldoussoren/pyobjc (v{version}).",
            ["PyObjC.txt"],
        )
        for name in PYOBJC_WITHOUT_LICENSE
    },
    "pynacl": (
        "PyNaCl's wheel carries libsodium built into it (nacl/_sodium), under the ISC license "
        "(its text below, licenses/LICENSE.libsodium.txt, as the wheel carries it). Source: "
        "https://github.com/pyca/pynacl (v{version}), libsodium's in its src/libsodium.",
        [],
    ),
    "zeroconf": (
        "python-zeroconf is carried as pure Python, built from its source without its optional "
        "compiled modules (SKIP_CYTHON=1), under the GNU LGPL version 2.1 or later (its text "
        "below, as its wheel carries it). Source: "
        "https://github.com/python-zeroconf/python-zeroconf (v{version}).",
        [],
    ),
    "av": (
        "PyAV's wheel carries FFmpeg's libraries, built by PyAV ({ffmpeg}), with the codec "
        "libraries listed above; FFmpeg's source and its build: "
        "https://github.com/PyAV-Org/pyav-ffmpeg. The x264 and x265 libraries are under the GNU "
        "GPL version 2 or later, and FFmpeg's under the GNU LGPL version 3 or later (both texts "
        "below).",
        ["LGPL-3.txt", "GPL-2.txt"],
    ),
}


def read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def assigned(text: str, var: str) -> str:
    """The value versions.env gives `var` (VAR=... or : "${VAR:=...}"); "" when none."""
    m = re.search(rf'^\s*: "\${{{var}:=([^}}"\n]*)}}"', text, re.M) or re.search(
        rf'^\s*{var}="?([^"\n]*)', text, re.M
    )
    return m.group(1).split(" #")[0].strip() if m else ""


def carried(env: str, frozen: bool = False, on: str = sys.platform) -> dict[str, str]:
    """The packages a build carries, by name (lower case, `-` for `_`), each with its pinned
    version: PySide6's three at PYSIDE, the RUNTIME specs and ZEROCONF's, the media controls of the
    platform `on` (a sys.platform), and PyInstaller for a frozen build."""
    pyside = assigned(env, "PYSIDE")
    out = {n: pyside for n in ("pyside6-essentials", "pyside6-addons", "shiboken6")}
    specs = assigned(env, "RUNTIME").split() + assigned(env, "ZEROCONF").split()
    if on in MEDIA:
        specs += assigned(env, MEDIA[on]).split()
    if frozen:  # PyInstaller's own line, not the dependencies it builds with
        specs += [s for s in assigned(env, "PYINSTALLER").split() if s.startswith("pyinstaller==")]
    for spec in specs:
        name, _, version = spec.partition("==")
        out[name.lower().replace("_", "-")] = version
    return out


def license_of(meta: md.PackageMetadata) -> str:
    return meta.get("License-Expression") or meta.get("License") or "see its license below"


def bundled(files: list[str]) -> list[str]:
    """The libraries a wheel bundles (auditwheel's <name>.libs/, delocate's .dylibs/,
    delvewheel's <name>.libs/), by name."""
    return sorted(
        f.rsplit("/", 1)[-1] for f in files if f.split("/")[0].endswith(".libs") or "/.dylibs/" in f
    )


def license_texts(dist: md.Distribution) -> list[tuple[str, str]]:
    """(name, text) of each license file a package's .dist-info holds, but the note for Qt's
    commercial licensees."""
    out = []
    for f in sorted(dist.files or [], key=str):
        rel = str(f).replace("\\", "/")
        parts = rel.split("/")
        if not parts[0].endswith(".dist-info") or "__pycache__" in parts:
            continue
        if "licenses" in parts[1:-1] or (len(parts) == 2 and LICENSE_FILE.match(parts[1])):
            if parts[-1] == "LicenseRef-Qt-Commercial.txt" or parts[-1].endswith(".py"):
                continue
            out.append(("/".join(parts[1:]), read(str(dist.locate_file(f)))))
    return out


FPCALC = (
    "Chromaprint's command-line tool, fpcalc, as Chromaprint's own release builds it, which "
    "Identify by sound runs to fingerprint a file. Chromaprint's own code is under the MIT "
    "license, and the FFmpeg it is built with (FFmpeg 8.0's audio decoders, "
    "https://github.com/acoustid/ffmpeg-build) under the GNU LGPL version 2.1 or later, so fpcalc "
    "as a whole is under the LGPL-2.1 (both texts below). Source: "
    "https://github.com/acoustid/chromaprint (v{version}) and https://ffmpeg.org/releases/."
)


# EFF's short word list #1, which pairing's three words come from (A8.8), carried unchanged beside
# the sync's code
WORD_LIST = "eff_short_wordlist_1.txt"
WORDS = (
    "EFF's short word list #1, by the Electronic Frontier Foundation (https://www.eff.org/dice), "
    "from which pairing's three words are taken, carried unchanged as "
    f"musikata_core/sync/{WORD_LIST}. It is under the Creative Commons Attribution "
    "3.0 United States license (CC BY 3.0 US): "
    "https://creativecommons.org/licenses/by/3.0/us/legalcode. Source: "
    f"https://www.eff.org/files/2016/09/08/{WORD_LIST}."
)


def words() -> str:
    """The word list's part of the notices (A8.8, A6.6)."""
    return section("EFF's short word list #1", fill(WORDS))


def fpcalc_version(env: str) -> str:
    """The version of fpcalc the builds carry, from its pins' URLs (the same for every platform,
    or "" when they differ or there are none)."""
    found = set(re.findall(r"^FPCALC_\w+_URL=\S*/chromaprint-fpcalc-([\d.]+)-", env, re.M))
    return found.pop() if len(found) == 1 else ""


def fpcalc(version: str) -> str:
    """fpcalc's part of the notices (A7.3, A6.6)."""
    body = fill(FPCALC.format(version=version))
    for name in ("Chromaprint.txt", "LGPL-2.1.txt"):
        body += f"\n\n--- {name} ---\n\n{read(os.path.join(LICENSES, name)).strip()}"
    return section(f"Chromaprint fpcalc {version}", body)


def ffmpeg() -> str:
    """FFmpeg's version and license, as the PyAV installed says."""
    try:
        import av
        from av import _core
    except ImportError:
        return "FFmpeg"
    lic = _core.library_meta["libavcodec"]["license"]
    return f"FFmpeg {av.ffmpeg_version_info}, {lic}"


def fill(text: str) -> str:
    return textwrap.fill(text, 98, break_long_words=False, break_on_hyphens=False)


def section(title: str, body: str) -> str:
    return f"{RULE}\n{title}\n{RULE}\n\n{body.strip()}\n\n"


def package(name: str, dist: md.Distribution) -> str:
    """A package's part of the notices."""
    meta = dist.metadata
    lines = [f"License: {license_of(meta)}"]
    urls = {
        label.strip().lower(): url.strip()
        for label, _, url in (u.partition(",") for u in meta.get_all("Project-URL") or [])
    }
    home = meta.get("Home-page") or next(
        (urls[k] for k in ("homepage", "home", "source", "repository", "source code") if k in urls),
        next(iter(urls.values()), ""),
    )
    if home:
        lines.append(f"Home: {home}")
    libs = bundled([str(f).replace("\\", "/") for f in dist.files or []])
    if libs:
        lines.append("Libraries its wheel bundles: " + ", ".join(libs))
    body = "\n".join(lines)
    note, extra = ADDED.get(name, ("", []))
    if note:
        body += "\n\n" + fill(note.format(version=dist.version, ffmpeg=ffmpeg()))
    for path, text in license_texts(dist):
        body += f"\n\n--- {path} ---\n\n{text.strip()}"
    for name_ in extra:
        body += f"\n\n--- {name_} ---\n\n{read(os.path.join(LICENSES, name_)).strip()}"
    return section(f"{meta['Name']} {dist.version}", body)


def python_license() -> str:
    """The text of the running Python's LICENSE.txt, wherever its build put it."""
    for where in (os.path.dirname(os.__file__), sys.prefix):
        path = os.path.join(where, "LICENSE.txt")
        if os.path.exists(path):
            return read(path)
    raise FileNotFoundError(f"no LICENSE.txt in {os.path.dirname(os.__file__)} or {sys.prefix}")


def notices(packages: dict[str, str], extras: list[tuple[str, str]], fpcalc_at: str = "") -> str:
    """THIRD-PARTY-NOTICES.txt's text, with fpcalc's part at `fpcalc_at` when given. Raises
    LookupError when a package isn't installed at its pinned version."""
    out = [
        fill(
            "MusiKata is free software under the GNU General Public License, version 3 or later "
            "(LICENSE.txt). It carries these parts that others made, each under its own license, "
            "given here with its text."
        )
        + "\n\n",
        section(f"Python {platform.python_version()}", python_license()),
    ]
    for name, pinned in packages.items():
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            raise LookupError(f"{name} isn't installed") from None
        if dist.version != pinned:
            raise LookupError(f"{name} is {dist.version}, packaging/versions.env pins {pinned}")
        out.append(package(name, dist))
    if fpcalc_at:
        out.append(fpcalc(fpcalc_at))
    out.append(words())
    for title, path in extras:
        out.append(section(title, read(path)))
    return "".join(out)


def write(out: str, frozen: bool, extras: list[tuple[str, str]]) -> int:
    env = read(os.path.join(ROOT, "packaging", "versions.env"))
    try:
        at = fpcalc_version(env)
        if not at:
            raise LookupError("versions.env pins no one version of fpcalc")
        text = notices(carried(env, frozen), extras, at)
    except LookupError as e:
        print(f"third_party_notices: {e}", file=sys.stderr)
        return 1
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "LICENSE.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(read(os.path.join(ROOT, "LICENSE")))
    with open(os.path.join(out, "THIRD-PARTY-NOTICES.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    print(f"third_party_notices: LICENSE.txt and THIRD-PARTY-NOTICES.txt in {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("action", choices=["write"])
    ap.add_argument("out", help="the folder the two files go into")
    ap.add_argument("--frozen", action="store_true", help="a PyInstaller build: PyInstaller too")
    ap.add_argument("--extra", action="append", default=[], metavar="TITLE=FILE")
    a = ap.parse_args(argv)
    extras = [tuple(e.split("=", 1)) for e in a.extra]
    if any(len(e) != 2 for e in extras):
        ap.error("--extra takes TITLE=FILE")
    return write(a.out, a.frozen, extras)  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(main())
