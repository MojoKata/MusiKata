#!/bin/sh
# Sync's real-disk tests (the `realdisk` marker: names, apply, transfer and the engine's folder
# edges on this computer's disk;
# docs/process/testing.md, "Environments") with the Python given, as CI's macOS runner runs them on
# its disk, which sets case aside (APFS): what only such a disk shows (a folder renamed in case
# only, the probe finding case set aside) runs for real there and is skipped on a disk that tells
# case apart, found by probing the tests' temporary folder; the skips are checked against
# tests/skips/macos.txt (MUSIKATA_SKIPS; testing.md, "What each run may skip"). pytest and
# Hypothesis, as packaging/versions.env pins them, are installed beside that Python in
# build/realdisk-site (pytest-qt's and xdist's plugins left off: these tests need neither, and the
# build's Qt is trimmed); the app's own dependencies are its own (the macOS build's Python holds
# them). A minute or so, the install most of it.
#   scripts/test-realdisk.sh PYTHON [PYTEST ARGS]
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
. "$HERE/packaging/versions.env"
PY=${1:?usage: scripts/test-realdisk.sh PYTHON [PYTEST ARGS]}
shift
SITE="$HERE/build/realdisk-site"
rm -rf "$SITE"
# shellcheck disable=SC2086 # PYTEST and HYPOTHESIS are lists of pip specs
"$PY" -m pip install -q --no-deps --disable-pip-version-check --target "$SITE" $PYTEST $HYPOTHESIS
cd "$HERE"
echo "== sync's real-disk tests, on $(uname -s) $(uname -m)" >&2
PYTHONPATH="$SITE" MUSIKATA_SKIPS="${MUSIKATA_SKIPS-macos}" "$PY" -m pytest -q -p no:cacheprovider \
    -p no:pytest-qt -p no:xdist -m realdisk -rs \
    tests/test_sync_names.py tests/test_sync_apply.py tests/test_sync_transfer.py \
    tests/test_sync_engine_folder.py "$@"
