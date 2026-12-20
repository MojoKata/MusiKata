# Development

## The repository's layout

```
src/musikata_core/   no GUI: the modules of A1.9 (db, scanner, tags, patterns, audio, …), schemas/ (A2.10)
src/musikata/        the app (A1.9): QML (qml/), models, bridges, the player, media controls, the tour
tests/               pytest: unit tests per core module, QML tests, the tour's layout checks
scripts/             build, test and demo scripts (shell and Python)
packaging/           versions.env, qt-modules.txt, PyInstaller's spec, the Windows installer script, license texts
docs/requirements/   what MusiKata does (R1 …)
docs/architecture/   why it is built so (A1 …)
docs/process/        how it is worked on (this folder)
docs/mockups/        the design mockups, and src/render.py that draws them
DEVELOP.md           where the build stands, and the short version of running from source
```

## Running from source

For development only; MusiKata is installed from its release (R1.4). It runs on the Python its
release carries, which a script fetches, with every package at its pin (`packaging/versions.env`;
`--no-deps`, so nothing unpinned comes with them):

```sh
"$(scripts/python-standalone.sh)" -m venv .venv
(. packaging/versions.env && .venv/bin/pip install --no-deps -e . \
    "PySide6-Essentials==$PYSIDE" "PySide6-Addons==$PYSIDE" "shiboken6==$PYSIDE" $RUNTIME \
    $PYTEST $COVERAGE $RUFF $MYPY $HYPOTHESIS $JSONSCHEMA &&
 .venv/bin/pip install --no-deps --target build/zeroconf-build $ZEROCONF_BUILD &&
 SKIP_CYTHON=1 PYTHONPATH=build/zeroconf-build .venv/bin/pip install --no-deps \
    --no-cache-dir --no-binary zeroconf --no-build-isolation $ZEROCONF)   # pure Python (A8.3)
.venv/bin/musikata                     # or: .venv/bin/python -m musikata
scripts/test-changed.sh                # the tests of what you changed ("Running the tests")
.venv/bin/ruff format && .venv/bin/ruff check && .venv/bin/mypy
```

`MUSIKATA_DATA` points the database, the caches, the shared settings and the App log (its `logs`)
at another folder, so a development copy never touches the real library's index, changes the
configured root (R2.1) or writes the real log (R14.3); `MUSIKATA_DEBUG=1` adds debug lines to the
log (R14.5).

## Running the tests

No run runs more tests than its moment needs, and none runs them one after another when they can
run side by side. Each test runs in parallel with the others, in pytest-xdist's workers, one and a
half per core: `MUSIKATA_WORKERS` sets how many (a number, `auto` for one and a half per core,
rounded, the default, or `0` for all in pytest's own process, one after another), in each of the
scripts below and in tier 1 ([`testing.md`](testing.md), "In parallel"). The rules, which agents
keep as people do (their briefs point here):

1. **While working,** run the tests of what you touched, and nothing more:

   ```sh
   scripts/test-changed.sh                       # the test files of what changed since master
   scripts/test-changed.sh tests/test_tags_read.py -x   # these files instead
   scripts/test-changed.sh -k seek               # the tests whose names match, in every file
   scripts/test-changed.sh -m "not slow"         # args go to pytest
   ```

   With no test file or `-k`, it takes what changed since the branch left master, committed or
   not (`MUSIKATA_BASE` names another branch), and runs the test files `scripts/changed_tests.py`
   gives: every test file of each area a changed file is in (`scripts/areas.py`; a QML file is in
   `app`, a document in `docs`, a shell script, workflow or packaging file in `scripts`), and every
   test file that names a changed file, by its file name or its import (`tests/fakes.py` runs the
   tests that import it). A change to what every test runs on (`tests/conftest.py`,
   `pyproject.toml`, `packaging/versions.env`) runs them all.
2. **Before each commit,** `scripts/check.sh` ("Before each commit", below), whose fast tests run in
   parallel too.
3. **The whole suite is CI's,** which is the gate: tier 1 runs on every push of a pull request.
   Run it locally (`scripts/test-tier1.sh`, under 2 minutes on 8 cores) only when a change is
   broad, touching `tests/conftest.py`, a fixture many tests share, the tooling the tests run on or
   a pinned dependency, or to reproduce a failure CI found; and never twice without a change
   between the runs. It runs the same from a worktree. A change that adds or reworks Qt tests runs it once squeezed
   (`MUSIKATA_CPUS=2 MUSIKATA_WORKERS=6`) before its pull request ([`testing.md`](testing.md),
   "In parallel").

## Before each commit

```sh
scripts/check.sh                  # under a minute; stops at the first step that fails
scripts/check.sh --install-hook   # once per clone, if you want git to run it before each commit
```

It runs what tier 1 would fail on that can be checked in seconds: `ruff format --check` and `ruff
check` (their settings are `pyproject.toml`'s), mypy on `src/`, `scripts/doccheck.py`, the
private-names check over every file git tracks or would add, and the fast tests (`pytest -m "not
slow"`), in parallel, their temporary folders in `/dev/shm`. It uses `.venv`, or the environment `MUSIKATA_VENV` names. The hook is
opt-in, per clone; `git commit --no-verify` skips it.

## The demo library

Real music is never committed, used in tests or shown in screenshots. `scripts/demo_library.py`
makes one (A6.7):

```sh
.venv/bin/python scripts/demo_library.py build build/demo      # every kind of R2.2, tagged
.venv/bin/python scripts/demo_library.py build build/big --songs 50000   # at R1.11's size
MUSIKATA_DATA=build/demo/data .venv/bin/musikata --root build/demo/Music
```

Its artists and albums are the mockups' (made up), and some of its files are wrong on purpose:
missing years, lower-case artists, "Electronica" beside "Electronic", an album without a cover,
loose files in `_Incoming`, a playlist naming a file that isn't there. Needs attention, R3 and R12
always have work to show on it. Its folders are deep enough for every kind of folder cover (R5.8):
an artist with one album, artists with two, three and five, and a `Remixes` folder of albums inside
an artist's folder, whose mosaic takes its pieces from a level further down. Its `.musikata/history`
holds a few saves made on two computers, Studio-PC and Laptop, one of them undone, each made by
MusiKata's own batch and Undo, so the Change history (R4.9) has entries to list and undo. Signal
Fires has timed lyrics beside it (`04 - Signal Fires.lrc`, R17.1), for Now Playing's Lyrics.

## The tour

```sh
MUSIKATA_DATA=build/demo/data .venv/bin/musikata --root build/demo/Music --tour build/tour
scripts/test-tour.sh       # the same in tier 1's container, as CI runs it; makes build/demo first
```

drives the real app through each screen of the mockups and saves `build/tour/<screen>.png` at the
mockups' 1280 × 800, offscreen, so it runs over SSH and in containers (A1.6). It checks every
visible text against the box it is drawn in, at that size and at the design point (R6.2.1), and
fails on text that runs past it, naming each in `build/tour/layout.txt`. Each screen is taken once
it is settled: its covers loaded, the items QML makes in the background made, and every text where
it was at the look before, so a row caught mid-layout for a frame never fails it.
`--tour-only L03-songs` takes the screens named. In the container the demo library is the home's
`Music`, so the screens show `~/Music`, as CI's and the site's do.

A run takes the screens of the state MusiKata started in (`src/musikata/tour.py`): the library, a
first start (`X01-first-run`: no `--root`, and nothing configured in an empty `MUSIKATA_DATA`) or a
root that isn't there (`X02-root-unavailable`: `--root` naming a folder gone, whose index an earlier
run made). `scripts/test-tour.sh` starts it once in each, the second with the demo library's folder
unmounted, and gathers their screens in `build/tour/`.

## Redrawing the mockups

```sh
python docs/mockups/src/render.py            # every screen
python docs/mockups/src/render.py L01 T01    # those whose names contain L01 or T01
```

It needs PySide6 and Pillow, and draws with the fonts installed (the committed ones use Noto
Sans). Look at each changed PNG before committing it.
