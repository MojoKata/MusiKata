#!/bin/sh
# test-changed.sh: the tests of what a branch changed, in parallel, while working
# (docs/process/development.md, "While working").
#
#   scripts/test-changed.sh                  the test files of what changed since master
#                                            (scripts/changed_tests.py), committed or not
#   scripts/test-changed.sh FILE... [ARGS]   those test files instead
#   scripts/test-changed.sh -k EXPR [ARGS]   the tests whose names match, in every file
#
# Other args go to pytest (-m "not slow", -x, --lf). The tests run in MUSIKATA_WORKERS processes
# (pytest-xdist): `auto`, the default, one and a half per core (tests/conftest.py); a number; 0 in
# pytest's own; the speed tests among them alone after the rest. MUSIKATA_BASE names the branch the
# change is from (master). The tools come from .venv, or the environment MUSIKATA_VENV names, and
# the tests' temporary folders are in memory, as check.sh's.
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
cd "$HERE"
case "${1-}" in -h|--help) sed -n '2,/^set -eu/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 0 ;; esac

VENV=${MUSIKATA_VENV:-$HERE/.venv}
[ -x "$VENV/bin/python" ] || { echo "test-changed.sh: no $VENV: see docs/process/development.md" >&2; exit 2; }
PY=$VENV/bin/python

# a test file or -k among the args chooses the tests; otherwise, what changed does
chosen=
for a in "$@"; do
    case $a in -k|-k*|tests/*|*/tests/*) chosen=1 ;; esac
done
if [ -z "$chosen" ]; then
    files=$("$PY" scripts/changed_tests.py --base "${MUSIKATA_BASE:-master}")
    [ -n "$files" ] || { echo "test-changed.sh: nothing changed since ${MUSIKATA_BASE:-master} that a test covers" >&2; exit 0; }
    echo "test-changed.sh: $(printf '%s\n' "$files" | wc -l) test files" >&2
    # shellcheck disable=SC2086 # a test file a word: their names have no spaces
    set -- $files "$@"
fi
if [ -z "${TMPDIR:-}" ] && [ -d /dev/shm ] && [ -w /dev/shm ]; then export TMPDIR=/dev/shm; fi
# in parallel, then the speed tests among them alone (docs/process/testing.md, "Speed tests run
# alone"); a run that chose no test of one kind (5) passes when the other ran
parallel=0
MUSIKATA_SPEED=apart "$PY" -m pytest -q -p no:cacheprovider -n "${MUSIKATA_WORKERS:-auto}" \
    --dist worksteal -o tmp_path_retention_count=1 "$@" || parallel=$?
alone=0
MUSIKATA_SPEED=only "$PY" -m pytest -q -p no:cacheprovider -n 0 -o tmp_path_retention_count=1 "$@" ||
    alone=$?
if [ "$parallel" = 5 ] && [ "$alone" = 5 ]; then exit 5; fi
[ "$parallel" = 0 ] || [ "$parallel" = 5 ] || exit "$parallel"
[ "$alone" = 5 ] && exit 0
exit "$alone"
