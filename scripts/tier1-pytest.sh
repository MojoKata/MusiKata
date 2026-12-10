#!/bin/sh
# In tier 1's container (scripts/test-tier1.sh): the suite in MUSIKATA_WORKERS parallel workers,
# the speed tests left out, then the speed tests alone, one at a time, in this process's place
# (docs/process/testing.md, "Speed tests run alone"); each under coverage.py when MUSIKATA_COVERAGE
# is set, their data files side by side. PYTHON [PYTEST ARGS]: the extra args go to both runs.
# Exits with the parallel run's failure, else the speed run's; a speed run that finds no speed
# test among the tests chosen (5) passes.
py=$1
shift
run="-m pytest"
[ -z "${MUSIKATA_COVERAGE:-}" ] || run="-m coverage run -m pytest"
# shellcheck disable=SC2086 # run is words
MUSIKATA_SPEED=apart "$py" $run -q -p no:cacheprovider -n "${MUSIKATA_WORKERS:-auto}" --dist worksteal \
    --durations=15 tests/ "$@"
parallel=$?
echo "== the speed tests, alone" >&2
# shellcheck disable=SC2086
MUSIKATA_SPEED=only "$py" $run -q -p no:cacheprovider -n 0 tests/ "$@"
alone=$?
[ "$alone" != 5 ] || alone=0
[ "$parallel" = 0 ] || exit "$parallel"
exit "$alone"
