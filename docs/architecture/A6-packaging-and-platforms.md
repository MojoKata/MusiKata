# A6. Packaging and platforms

A6.1. **One Python, one Qt, three platforms.** `packaging/versions.env` pins the Python (a
python-build-standalone build, by version and SHA-256 per platform), PySide6, Mutagen, NumPy, the
platform modules of A4.5, PyAV (A4.1), `truststore`, PyNaCl with `cffi` and `pycparser` (A8.3),
Chromaprint's `fpcalc` per platform (A7), and every build tool. Each pin moves only to a release at
least 14 days old, as in AppKata, and only by a commit there.

A6.2. **PySide6 Essentials and Addons.** Qt Multimedia, whose `QAudioSink` and `QMediaDevices`
playback uses (A4), is in `PySide6-Addons`, which also carries large modules MusiKata doesn't use
(WebEngine, 3D, Charts, Graphs, Bluetooth and more). The builds install both, then remove the
modules not on an allow list in `packaging/qt-modules.txt` before packing, the way AppKata trims its
AppImage. A test starts the packed app and plays a file, so a module removed by mistake fails the
build. Qt Multimedia's FFmpeg plugin, which only `QMediaPlayer` needs, is left out: PyAV carries the
FFmpeg that decodes (A4.1).

A6.3. **Linux: AppImage.** Built on Ubuntu 22.04 for its glibc, as AppKata's is, with the same
appimagetool and runtime pins. It carries Python, Qt, PyAV and its FFmpeg libraries, and the xcb
libraries Qt needs; from the system it takes only what every desktop of R1.1 has (glibc, OpenGL,
X11's and XCB's client libraries, xkbcommon, PulseAudio or PipeWire's Pulse server, D-Bus, GLib,
fonts). It installs itself into the app menu on first
start, with a `.desktop` file whose MIME types list the file kinds of R1.7 (so MusiKata is offered
in "Open with" and never set as the default), and, when asked (R1.9), updates itself from the
project's releases.

A6.4. **Windows: Inno Setup,** per user by default, built under Wine in a container as AppKata's
is, with PyInstaller freezing the app. It registers the file kinds of R1.7 for "Open with" only.

A6.5. **macOS: two app bundles, each in a `.dmg`** (R1.4), one for Apple silicon (arm64) and one for
Intel (x86_64), not one universal bundle: NumPy, PyAV and others publish a separate wheel per chip,
which a universal bundle would have to merge. Both are built with PyInstaller on an Apple silicon
macOS runner, the Intel one with the x86_64 Python and wheels under Rosetta, since GitHub's Intel
runners are going away. The window uses the system's title-bar buttons over a full-size content view
(R6.4), and the bundle declares the document kinds of R1.7 with the `Alternate` handler rank, so
macOS offers MusiKata without making it the default.

A6.5.1. **Signing.** The bundles are ad-hoc signed (`codesign --sign -`), which Apple silicon
requires of all code and which costs nothing; Gatekeeper still asks the user to allow the first
start (**Open Anyway**). The release steps keep a place for a Developer ID: once there is one, the
same bundles are signed with it, notarized and stapled, and MusiKata's cask moves from its own tap
to Homebrew's.

A6.5.2. **Homebrew.** MusiKata's own tap (`MojoKata/homebrew-musikata`) has one cask, `musikata`,
naming both `.dmg`s with their SHA-256 and choosing by the Mac's chip. Its text is in this
repository, `packaging/homebrew/musikata.rb`, and a release writes it into the tap with the
release's version and SHA-256s (`build-and-release.md`), so the tap's never drifts from it. Homebrew
quarantines what it downloads, so while the builds aren't notarized macOS blocks the first start:
the cask's caveats say how to allow it, with the `xattr -dr com.apple.quarantine` command for the
user to run on the installed app, or **Open Anyway**, and the cask never clears the flag itself.

A6.5.3. **The `.dmg`'s window** (R1.4.1). Each `.dmg` opens to a window of its own, 600 × 450 points
with its title bar, asking for no toolbar, sidebar, path or status bar: `MusiKata.app` and the link
to Applications at 128 points, on a background picture drawn at 1× and 2×; `Fix Mac won't open.txt`
and the license files of A6.6 along the bottom; the mounted disk with MusiKata's icon
(`docs/mockups`, `X06-dmg-window`, which draws through `scripts/dmg_window.py`). Finder keeps a
window's bounds with its title bar in them (30 points on the owner's Mac), so the bounds `dmgbuild`
writes are 600 × 450, and the picture is drawn that high so it reaches the foot under any title bar.
Finder shows its path bar and status bar (56 points together) when the user's own View settings have
them, whatever the `.dmg` asks, so the rows sit high enough that every icon and its name fits above
them too: the main icons' centres 96 points under the title bar, the bottom row's 226, its names,
drawn about 10 points under the icons, ending 34 points above the bars. Finder draws the names black
over a background picture, even in Dark mode, so the picture is one grey, `#777c85`, on which black
reaches 5.0:1 and white 4.2:1, with no title line, bands, rule or gradient. On it are only the arrow
between the main icons and "Drag" above it, in `#0b314c`: the hue and saturation of the Applications
folder's blue as Finder draws it (`#89c5ee`), darkened to 3.2:1 on the grey, which WCAG asks of
large bold text and of graphics. An empty `.metadata_never_index` at the image's top keeps Spotlight
from indexing the disk: its `mds` held it on a Mac, and Finder wouldn't eject it after its window
was closed. `dmgbuild` (pinned in `versions.env`) writes the layout into Finder's `.DS_Store`, the
background and the disk's icon directly, without driving Finder by AppleScript as `create-dmg` does,
which is unreliable on CI's Macs without a screen. `scripts/dmg_window.py` holds the layout and
draws the pictures with Qt, offscreen, in the build's own Python, as `scripts/app_icon.py` draws the
app's icon, so nothing generated is kept in the repository. Finder shows every icon of a window at
one size, so the bottom row's icons are their own: a small page at the foot of a clear square, the
help file's with a bold red "!", set with AppKit as Finder's Get Info sets one (the file's resource
fork and its custom-icon flag) before `dmgbuild` copies the files onto the image. The help file's
words are `packaging/macos/fix-mac-wont-open.txt`, saying why macOS blocks the first start and how
to allow it, with the same `xattr` command as the cask's caveats (A6.5.2), which a test holds
together.

A6.6. **Licenses.** Each build carries `LICENSE.txt` and `THIRD-PARTY-NOTICES.txt`: the licenses of
Python, Qt and PySide6 (LGPL-3.0), PyAV (BSD) and its FFmpeg (LGPL-3.0-or-later, as PyAV's wheels
build it, with x264 and x265 under the GPL-2.0-or-later), Mutagen (GPL-2.0-or-later),
NumPy (BSD), Chromaprint's `fpcalc` (LGPL-2.1), `truststore` (MIT), PyNaCl (Apache-2.0) with the
libsodium built into it (ISC), `cffi` (MIT-0), `pycparser` (BSD-3-Clause) and the platform modules,
generated by a script from the installed packages so it can't fall behind.

A6.7. **The demo library.** Tests, the tour and the screenshots never use real music. A script
generates a demo library: short tones and noise encoded to each kind of R2.2 with FFmpeg, tagged
with the made-up artists and albums of the mockups, some of them deliberately wrong (missing
years, lower-case artists, odd genres, missing covers) so Needs attention and R3 have work to
show.
