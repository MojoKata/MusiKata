"""Tier 1's runner gauge (docs/process/ci.md, "Time budget"): a few seconds of fixed work, the same
on every run, timed and printed on a line `scripts/ci_times.py` reads from the tier1 job's log.
Since the speed tests moved to the tour job (#208), their time gauges the tour's runner, not
tier1's; this gauges the runner tier 1's tests ran on, before they start, the runner idle.

    gauge.py          "== tier 1's gauge: 2.41s (sha256 of 1 MiB, 4,000 times)"

The work is SHA-256 over a fixed buffer of 1 MiB, ROUNDS times, in one thread: no file, no
network, nothing that differs between runs but the runner's speed."""

from __future__ import annotations

import hashlib
import sys
import time
from collections.abc import Callable

MARK = "== tier 1's gauge:"  # the line's start, as ci_times.py finds it
ROUNDS = 4000  # about 1.7 s on an 8-core desktop of 2025, 2 to 4 s on GitHub's runners
BUFFER = bytes(range(256)) * 4096  # 1 MiB


def work(rounds: int = ROUNDS) -> str:
    """The fixed work: SHA-256 over BUFFER, `rounds` times; its digest, so it can't be skipped."""
    h = hashlib.sha256()
    for _ in range(rounds):
        h.update(BUFFER)
    return h.hexdigest()


def line(seconds: float, rounds: int = ROUNDS) -> str:
    """The line printed: MARK, the seconds the work took, and what the work was."""
    return f"{MARK} {seconds:.2f}s (sha256 of 1 MiB, {rounds:,} times)"


def main(clock: Callable[[], float] = time.perf_counter, rounds: int = ROUNDS) -> int:
    start = clock()
    work(rounds)
    print(line(clock() - start, rounds), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
