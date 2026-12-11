# Building and releasing

How the three builds are made, what they are made from, and the steps of a release. The why of
each build is in [A6](../architecture/A6-packaging-and-platforms.md).

## Pinned inputs

Everything a build takes from outside is pinned in `packaging/versions.env`: the Python (a
python-build-standalone build, by version and SHA-256 per platform), PySide6 (Essentials and Addons,
one version), Mutagen, NumPy, PyAV, the platform modules of A4.5, `truststore`, PyNaCl with `cffi`
and `pycparser` (A8.3), Chromaprint's `fpcalc` (by version and SHA-256 per platform), pytest and its
dependencies, ruff, mypy, coverage.py, mutmut, Hypothesis and jsonschema ([`coding.md`](coding.md)),
PyInstaller and its dependencies, `dmgbuild` and its dependencies, appimagetool and its runtime, and
each container image by digest (the Ubuntu images, the Wine image PyInstaller runs in, Inno Setup's,
and the Debian one that compiles the `icuuc.dll` stand-in Qt needs under Wine).

- A pin moves only to a release at least 14 days old (the cooldown), so a bad release has time to
  be found and pulled before MusiKata ships it.
- `scripts/pins-newest.py` shows each pin's age and the newest release it may move to, and fails a
  pin younger than 14 days unless the owner allowed it ([`ci.md`](ci.md), "Pins").
- A pin moves only by a commit to `versions.env`, and a test fails on any input named by a tag or
  branch that can move.
- Qt 6.12 is an LTS release and the last for Windows 10 (R1.1); moving past it is a decision, not an
  update.

## The builds

| Platform | Script | Made where | Result |
|---|---|---|---|
| Linux | `scripts/build-appimage.sh` | Ubuntu 22.04 container | `MusiKata-<version>-x86_64.AppImage` |
| Windows | `scripts/build-windows.sh` | Wine in a container (PyInstaller, Inno Setup) | `MusiKata-<version>-setup.exe` |
| macOS, Apple silicon | `scripts/build-macos.sh arm64` | an Apple silicon macOS runner (PyInstaller) | `MusiKata-<version>-arm64.dmg` |
| macOS, Intel | `scripts/build-macos.sh x86_64` | the same runner, under Rosetta (A6.5) | `MusiKata-<version>-x86_64.dmg` |

Each build trims Qt to `packaging/qt-modules.txt` (`scripts/qt_trim.py`, A6.2), adds `LICENSE.txt`
and `THIRD-PARTY-NOTICES.txt` made from the packages it installed (`scripts/third_party_notices.py`,
A6.6), registers the file kinds of R1.7 for "Open with" only, and is started once by its test
script, which makes a demo file and runs `musikata --play FILE`: MusiKata's window over a root
holding the file, the root scanned, and the file played to its end, then it quits, 0 when all went
well; `musikata --fingerprint` on a generated tone, which runs the fpcalc the build carries beside
its packages (A7.3) and fails when it can't be found or run; and `musikata --keys-check`, which
makes a sync key, signs and checks with it, reads its certificate back and loads both into TLS, and
makes an mDNS responder on loopback, and fails when the PyNaCl, cffi, OpenSSL or python-zeroconf
the build carries can't, or python-zeroconf isn't the pure Python every build installs (A8.3,
A8.4). Each writes `build/release/`
with a `.sha256` beside the build; CI's jobs `appimage`, `windows`, `macos-arm64` and `macos-x86_64`
build, start and keep each, and `ci` needs them. A pull request skips `macos-x86_64`: under Rosetta
it takes 6 to 7 minutes, which alone would break the run's time budget (ci.md, "Time budget"), so
the Intel `.dmg` is built on each push to master (and so in the `dev` builds) and on each tag. A
native Intel runner (`macos-15-intel`) built it in under 3 minutes in a trial on Dec 10 2026, but
another run waited 16 minutes and failed to get one, and GitHub is retiring them, so it isn't used.
A `dev-<PR>` draft (a pull request's builds) has no Intel `.dmg`.

Each `.dmg` opens to its own window (R1.4.1, A6.5.3), 600 × 450 with its title bar: `MusiKata.app`,
an arrow with "Drag" above it and the link to Applications on a background picture of one grey, with
`Fix Mac won't open.txt` and the license files along the bottom, each with an icon of its own, all
in view with or without Finder's path and status bars, and the mounted disk with MusiKata's.
`scripts/dmg_window.py` draws the pictures with Qt offscreen in the build's Python, before Qt is
trimmed (`art`), stages the files and gives the text files their icons with AppKit (`stage`), and
has `dmgbuild` make the image (`dmg`), with three tries as `hdiutil` had, each failure's words
shown. `scripts/test-macos.sh` mounts the `.dmg` and runs `dmg_window.py check`, which fails naming
each thing missing or wrong: the app, the Applications link, the three text files and the help
file's words, each text file's custom-icon flag and resource fork, the disk's icon and its flag,
`.metadata_never_index`, the background, and the layout in `.DS_Store` (each icon's place, the icon
size, the background, the window's bounds, no toolbar or sidebar). Then it mounts the `.dmg` again
where Finder sees it, has Finder open its window and close it (`osascript`), and ejects it with
`diskutil`, failing with the process that held it when the eject is refused; when Finder can't open
a window (no one logged in at the Mac's screen), it says so and checks the plain eject. How the
window looks is tier 3's, on a real Mac, against `X06-dmg-window`, which
`docs/mockups/src/render.py` draws through `dmg_window.py`.

| Build | Started by | Where, and on what sound device |
|---|---|---|
| AppImage | `scripts/test-appimage.sh` | an Ubuntu 24.04 container with only what A6.3 takes from the system, on X11 (Xvfb), into PulseAudio's null sink |
| Windows | `scripts/test-windows.sh` | Wine in its container: Setup run silently, the file kinds checked in the registry; Qt finds no sound device under Wine, so `--play` decodes the file to its end instead and ends with 3 |
| macOS | `scripts/test-macos.sh arm64`, `x86_64` | the runner that built it (`macos-15`, Apple silicon; the Intel one under Rosetta), out of the mounted `.dmg`, on the runner's own sound device |

Built by hand, each in its containers (Docker) or on a Mac:

```sh
scripts/build-appimage.sh && scripts/test-appimage.sh
scripts/build-windows.sh && scripts/test-windows.sh
scripts/build-macos.sh arm64 && scripts/test-macos.sh arm64      # on a Mac; x86_64 under Rosetta
```

## Signing

- **Linux**: the AppImage is signed with MusiKata's release key (OpenPGP), whose fingerprint is
  published in the README; a `.sha256` beside it. The AppImage carries the key's public half
  (`packaging/musikata-release-key.asc`, beside its packages, once the key is made), and Update
  checks a new AppImage's signature against it with the system's `gpgv` before it replaces itself
  (R1.9); a build without the key, or a system without gpgv, installs nothing and says why.
- **Windows**: Authenticode, once a certificate is in hand; until then the README says so and
  points to the `.sha256`, which is all Update checks the new installer by (R1.9), as it checks
  the `.dmg`s.
- **macOS**: ad-hoc signatures (A6.5.1), which PyInstaller gives the bundle as it builds it, with a
  `.sha256` beside each `.dmg`; users allow the first start once with **Open Anyway**, or with
  the command in the `.dmg`'s `Fix Mac won't open.txt` (R1.4.1). A step for a
  Developer ID joins the release's signing once there is one; with it, the bundles are signed,
  notarized by Apple and stapled.

Signing keys never enter the repository or CI's logs; the signing step runs only for an approved
`v*` tag, in the `release` environment, whose approval is the owner's. The release key, and the
copy of its signing subkey that CI holds, are made and kept as [`genesis.md`](genesis.md), 7, says.

CI signs in two jobs of `.github/workflows/ci.yml`, which run only for a `v*` tag:

- **`sign`**, once `ci` and `version` have passed, in the `release` environment, so it waits for
  the owner's approval (`publish.sh release` gives it). `scripts/sign-appimage.sh` takes the
  AppImage the `appimage` job built, refuses one that doesn't match its `.sha256`, imports the
  environment's two secrets (`MUSIKATA_SIGNING_KEY`, the subkey alone, and
  `MUSIKATA_SIGNING_PASSPHRASE`) into a throwaway `GNUPGHOME`, signs (`--detach-sign --armor`),
  and checks the signature with `gpgv` against `packaging/musikata-release-key.asc`, as Update
  will (R1.9); only then does it keep `MusiKata-<version>-x86_64.AppImage.asc`, the `signature`
  artifact. Neither secret is printed or put on a command line. Until the owner has made the key
  (genesis.md, 7), the file isn't there, and the job fails saying so; nothing else in CI needs it.
- **`release`**, after `sign`, one of the two jobs that may write to the repository
  (`contents: write`; the other is `dev`, below):
  `scripts/release-draft.sh` checks that it holds exactly the nine files `publish.sh verify`
  checks, each build against its `.sha256`, and makes the tag's draft release with them and the
  notes of `docs/releases/<version>.md`. It refuses when the tag has a release already
  ([`release.md`](release.md), 8).

Tier 1 runs both scripts with keys made in the test (`tests/test_scripts_sign_appimage.py`,
`tests/test_scripts_release_draft.py`); what only a real tag shows (the approval, the secrets, the
draft on GitHub) is checked by `publish.sh release` and `verify` at each release.

## Dev builds

Master's latest builds are under the repository's Releases as one draft pre-release named `dev`,
replaced on every merge: CI's `dev` job, the other job that may write to the repository
(`contents: write`), runs on each push to `master` once `ci` has passed. `scripts/release-dev.sh`
checks that it holds exactly the four builds and their `.sha256`s, each build against its own,
deletes the `dev` draft the last merge made, and makes it again at the pushed commit, titled
`Dev build <commit> (unsigned)`, with notes on starting each build. It refuses, changing nothing,
when a release named `dev` has been published by hand. The builds of older merges are their CI
runs' Artifacts, which GitHub keeps 90 days.

- **Unsigned:** the AppImage has no `.asc`, and signing stays the release's; each build has its
  `.sha256` beside it. The AppImage is started with `chmod +x`, the installer through SmartScreen's
  **More info** › **Run anyway**, and each `.dmg` by **Open Anyway** on its first start.
- **Never published:** a draft makes no tag and only people with write access see it. It isn't a
  release: `publish.sh` and `release-draft.sh` go by `v<version>`, and the update check (R1.9)
  reads only the latest published release, which is never a draft or a pre-release.

Tier 1 runs the script against a stand-in for `gh` (`tests/test_scripts_release_dev.py`).

## Releasing

A release is walked out by [`release.md`](release.md): the release pull request the agent prepares
([`release-agent.md`](release-agent.md)), then `scripts/publish.sh release` (the tag, CI's builds,
the approved signing and the draft), the field test in each environment, `publish.sh publish`, and
`publish.sh cask` for the Homebrew tap (A6.5.2), which writes the tap's cask from
`packaging/homebrew/musikata.rb` at the release.
