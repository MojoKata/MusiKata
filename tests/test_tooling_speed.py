"""Speed tests run alone (tests/conftest.py's speed_split, scripts/tier1-pytest.sh;
docs/process/testing.md, "Speed tests run alone"): a test that asserts how long its work takes is
marked `speed`, left out of the parallel run and run after it, one test at a time.

Why: beside three busy workers an analyzer's frame took 8.31 ms of CPU against its 8, on CI's
runner; its limit is about its own work, which a run of its own measures."""

import os
import shutil
import subprocess

import conftest
import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "scripts", "tier1-pytest.sh")


class Item:
    def __init__(self, name, speed=False):
        self.name, self.speed = name, speed

    def get_closest_marker(self, name):
        return object() if name == "speed" and self.speed else None


def test_apart_leaves_the_speed_tests_out_only_keeps_them_and_otherwise_all_run():
    items = [Item("a"), Item("frame", speed=True), Item("b")]
    kept, left = conftest.speed_split(items, "apart")
    assert [i.name for i in kept] == ["a", "b"] and [i.name for i in left] == ["frame"]
    kept, left = conftest.speed_split(items, "only")
    assert [i.name for i in kept] == ["frame"] and [i.name for i in left] == ["a", "b"]
    for mode in ("", "nonsense"):
        assert conftest.speed_split(items, mode) == (items, [])


# python as tier1-pytest.sh calls it: each call's MUSIKATA_SPEED and args, and its exit code from
# EXIT_<mode>
PYTHON = """#!/bin/sh
echo "$MUSIKATA_SPEED $*"
eval "exit \\${EXIT_$MUSIKATA_SPEED:-0}"
"""


@pytest.mark.skipif(shutil.which("sh") is None, reason="no sh (Windows)")
@pytest.mark.parametrize(
    ("apart", "only", "code"),
    [("0", "0", 0), ("0", "5", 0), ("1", "0", 1), ("0", "1", 1), ("2", "1", 2)],
)
def test_tier1_runs_the_rest_in_parallel_then_the_speed_tests_alone(tmp_path, apart, only, code):
    python = tmp_path / "python"
    python.write_text(PYTHON)
    python.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("MUSIKATA_COVERAGE", "MUSIKATA_SPEED")}
    env.update(MUSIKATA_WORKERS="4", EXIT_apart=apart, EXIT_only=only)
    run = subprocess.run(["sh", SCRIPT, str(python), "-k", "frame"], env=env, capture_output=True,
                         text=True, timeout=60)  # fmt: skip
    assert run.returncode == code, run.stderr
    parallel, alone = run.stdout.splitlines()
    assert parallel.startswith("apart -m pytest ") and "-n 4 --dist worksteal" in parallel
    assert alone.startswith("only -m pytest ") and " -n 0 " in alone
    assert parallel.endswith("tests/ -k frame") and alone.endswith("tests/ -k frame")
    env["MUSIKATA_COVERAGE"] = "1"
    measured = subprocess.run(["sh", SCRIPT, str(python)], env=env, capture_output=True, text=True,
                              timeout=60).stdout.splitlines()  # fmt: skip
    assert all(" -m coverage run -m pytest " in f" {line} " for line in measured)
