#!/bin/sh
# In tier 1's container (scripts/test-tier1.sh): the suite in MUSIKATA_WORKERS parallel workers,
# the speed tests left out, then the speed tests alone, one at a time, in this process's place
# (docs/process/testing.md, "Speed tests run alone"); each under coverage.py when MUSIKATA_COVERAGE
# is set, their data files side by side. PYTHON [PYTEST ARGS]: the extra args go to both runs.
# MUSIKATA_SPEED=apart makes the parallel run alone, MUSIKATA_SPEED=only the speed run alone: CI
# runs the first in its tier1 job and the second in its tour job (docs/process/ci.md, "Time
# budget"). Exits with the parallel run's failure, else the speed run's; a speed run that finds no
# speed test among the tests chosen (5) passes.
py=$1
shift
run="-m pytest"
[ -z "${MUSIKATA_COVERAGE:-}" ] || run="-m coverage run -m pytest"
phase=${MUSIKATA_SPEED:-}
parallel=0
if [ "$phase" != only ]; then
    # shellcheck disable=SC2086 # run is words
    MUSIKATA_SPEED=apart "$py" $run -q -p no:cacheprovider -n "${MUSIKATA_WORKERS:-auto}" \
        --dist worksteal --durations=15 tests/ "$@"
    parallel=$?
fi
alone=0
if [ "$phase" != apart ]; then
    # the line scripts/ci_times.py finds the speed run by, for its time (the runner's gauge)
    echo "== the speed tests, alone" >&2
    # shellcheck disable=SC2086
    MUSIKATA_SPEED=only "$py" $run -q -p no:cacheprovider -n 0 tests/ "$@"
    alone=$?
    [ "$alone" != 5 ] || alone=0
fi
[ "$parallel" = 0 ] || exit "$parallel"
exit "$alone"
