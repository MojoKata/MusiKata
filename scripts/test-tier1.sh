#!/bin/sh
# Tier 1 -- the whole local suite (tests/) -- in a container, on the Python and the PySide6 the
# release carries (packaging/versions.env, R1.2), whatever this machine has. Extra args go to
# pytest. A skip tests/skips/tier1.txt doesn't list fails the run (tests/conftest.py), and every run
# lists its slowest tests (docs/process/testing.md, "Principles").
#
# MUSIKATA_COVERAGE=1 runs the tests under coverage.py (pyproject.toml, [tool.coverage.run]), which
# writes its data to build/tier1/coverage/, for scripts/coverage_report.py (docs/process/ci.md,
# "Coverage").
#
# The tests run in parallel (pytest-xdist, docs/process/testing.md, "In parallel"): MUSIKATA_WORKERS
# processes, `auto` (the default) one and a half per core (tests/conftest.py), a number that many,
# 0 all in pytest's own process, one after another. The tests share nothing but the sound device,
# which mixes their streams, so any test may go to any worker, and a worker that runs out takes
# tests queued for a busy one (--dist worksteal): the run doesn't end on one worker's queue behind
# a long test. The speed tests are left out of it and run alone after it, one at a time
# (scripts/tier1-pytest.sh); MUSIKATA_SPEED=apart runs only the parallel part, MUSIKATA_SPEED=only
# only the speed tests, as CI's tier1 and tour jobs do. The container's /tmp, where each test's
# folder and home are, is in memory (a tmpfs): on a disk, the fsyncs of the index's and the safe
# writes' tests made most of a run's time. HYPOTHESIS_PROFILE=deep tries thousands of examples a
# property instead of tier 1's fixed 50 (tests/conftest.py; CI's weekly deep run, with
# `-m hypothesis`).
#
# MUSIKATA_CPUS=N limits the container to N cores' worth of time (docker's --cpus; unset, or 0,
# no limit, the default), so a run here can be as pressed as CI's 4-core runner, or more:
# MUSIKATA_CPUS=2 with MUSIKATA_WORKERS=6 finds the tests that wait on the wrong thing before CI
# does (docs/process/testing.md, "In parallel"). `auto` counts the machine's cores, not the limit.
#
# A run that takes over 15 minutes (a whole run takes a few) is ended with SIGABRT, sent to pytest
# and its workers alike (timeout signals its process group), on which faulthandler (pytest's)
# prints every thread's stack in each, and fails (124): a deadlock never stalls it.
# The limit is inside the container because a `timeout` around this script can't end it: the docker
# client waits for the container, whose first process ignores SIGTERM.
#
# When and where it runs (scripts/test-clock.sh): MUSIKATA_CLOCK=HH:MM (the next time it's that,
# UTC) or 'YYYY-MM-DD HH:MM' (in the future) moves every process's clock there (libfaketime, by an
# offset: the clock still runs, and the processes the tests start share it); MUSIKATA_TZ=a POSIX TZ
# ('XST-14' is UTC+14) sets the time zone, UTC otherwise.
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
"$HERE/coworker/bin/deps" register "$HERE"   # the coworker protocol (the coworker/ submodule): remembers MusiKata, mentions what the host lacks
. "$HERE/scripts/lib-tier1.sh"
tier1_setup "$HERE"
tier1_git "$HERE"   # GITDIR, so the tests that ask git are answered in a worktree too
CPY="/src${PYT#"$HERE"}"
FAKETIME=
if [ -n "${MUSIKATA_CLOCK:-}" ]; then
    now=$(date -u +%s)
    case $MUSIKATA_CLOCK in
        *-*) to=$(date -u -d "$MUSIKATA_CLOCK" +%s) ;;
        *) to=$(date -u -d "$(date -u +%F) $MUSIKATA_CLOCK" +%s) && { [ "$to" -gt "$now" ] || to=$((to + 86400)); } ;;
    esac || { echo "test-tier1.sh: MUSIKATA_CLOCK=$MUSIKATA_CLOCK isn't a time" >&2; exit 2; }
    # ahead only: libfaketime moves the monotonic clock too, which mustn't go below zero
    [ "$to" -gt "$now" ] || { echo "test-tier1.sh: MUSIKATA_CLOCK=$MUSIKATA_CLOCK is in the past" >&2; exit 2; }
    FAKETIME=+$((to - now))
    echo "== the clock at $(date -u -d "@$to" '+%Y-%m-%d %H:%M') UTC${MUSIKATA_TZ:+, TZ=$MUSIKATA_TZ}" >&2
fi
export FAKETIME MUSIKATA_TZ="${MUSIKATA_TZ:-}" MUSIKATA_COVERAGE="${MUSIKATA_COVERAGE:-}" MUSIKATA_WORKERS="${MUSIKATA_WORKERS:-auto}" \
    MUSIKATA_SPEED="${MUSIKATA_SPEED:-}" HYPOTHESIS_PROFILE="${HYPOTHESIS_PROFILE:-tier1}"
# what a measured run writes, in build/tier1/ (/out in the container)
OUT="$HERE/build/tier1"
mkdir -p "$OUT"
[ -z "$MUSIKATA_COVERAGE" ] || { rm -rf "$OUT/coverage" && mkdir "$OUT/coverage"; }
# The sound device the playback tests play into (docs/process/testing.md, "What tier 1 covers"):
# PulseAudio with a null sink and nothing else, as there is no sound card, started before the
# clock is moved and ended with the container. norewinds: without it the null sink sleeps up to two
# seconds before each new stream plays. The container's user is named first (lib-tier1.sh: dbus-daemon
# needs a name for its uid).
exec docker run --rm --cpus="${MUSIKATA_CPUS:-0}" --tmpfs /tmp:exec,mode=1777 --user "$(id -u):$(id -g)" -e HOME=/tmp/home -e QT_QPA_PLATFORM=offscreen -e PYTHONDONTWRITEBYTECODE=1 \
    -e MUSIKATA_SKIPS="${MUSIKATA_SKIPS-tier1}" -e FAKETIME -e MUSIKATA_TZ -e MUSIKATA_COVERAGE -e MUSIKATA_WORKERS \
    -e MUSIKATA_SPEED -e HYPOTHESIS_PROFILE \
    -v "$HERE:/src:ro" -v "$SITE:/site:ro" -v "$GITDIR:$GITDIR:ro" -v "$OUT:/out" "$IMG" sh -c \
    'id -un >/dev/null 2>&1 || echo "tier1:x:$(id -u):$(id -g):tier 1:$HOME:/bin/sh" >> /etc/passwd
    export XDG_RUNTIME_DIR="$(mktemp -d)" && pulseaudio --daemonize=yes -n --exit-idle-time=-1 --use-pid-file=no --log-level=error \
        --load=module-native-protocol-unix --load="module-null-sink sink_name=musikata_null norewinds=1" || exit 1
    if [ -n "$FAKETIME" ]; then export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1; else unset FAKETIME; fi
    if [ -n "$MUSIKATA_TZ" ]; then export TZ="$MUSIKATA_TZ"; fi
    if [ -n "$MUSIKATA_COVERAGE" ]; then export COVERAGE_FILE=/out/coverage/.coverage; fi
    mkdir -p "$HOME" && cd /src && echo "Python $('"$CPY"' -c "import sys; print(sys.version.split()[0])"), PySide6 $(PYTHONPATH=/site '"$CPY"' -c "import PySide6; print(PySide6.__version__)")${MUSIKATA_COVERAGE:+, measured}" && PYTHONPATH=/src/src:/site exec timeout -s ABRT -k 30 15m sh scripts/tier1-pytest.sh '"$CPY"' "$@"' sh "$@"
