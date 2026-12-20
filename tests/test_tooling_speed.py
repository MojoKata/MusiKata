"""Speed tests run alone (tests/conftest.py's speed_split, scripts/tier1-pytest.sh;
docs/process/testing.md, "Speed tests run alone"): a test that asserts how long its work takes is
marked `speed`, left out of the parallel run and run after it, one test at a time.

Why: beside three busy workers an analyzer's frame took 8.31 ms of CPU against its 8, on CI's
runner; its limit is about its own work, which a run of its own measures."""

import os
import re
import shutil
import subprocess
import sys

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


@pytest.mark.skipif(shutil.which("sh") is None, reason="no sh (Windows)")
@pytest.mark.parametrize(
    ("phase", "runs"), [("apart", ["apart"]), ("only", ["only"]), ("", ["apart", "only"])]
)
def test_ci_runs_the_parallel_part_in_tier1_and_the_speed_tests_alone_in_the_tour_job(
    tmp_path, phase, runs
):
    """CI's tier1 job runs the parallel part (MUSIKATA_SPEED=apart) and its tour job the speed
    tests alone (MUSIKATA_SPEED=only), each in a job of its own (docs/process/ci.md, "Time
    budget"); unset, as a run by hand, both, one after the other."""
    python = tmp_path / "python"
    python.write_text(PYTHON)
    python.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("MUSIKATA_COVERAGE", "MUSIKATA_SPEED")}
    env.update(MUSIKATA_WORKERS="6", MUSIKATA_SPEED=phase, EXIT_apart="1", EXIT_only="0")
    run = subprocess.run(["sh", SCRIPT, str(python)], env=env, capture_output=True, text=True,
                         timeout=60)  # fmt: skip
    assert [line.split()[0] for line in run.stdout.splitlines()] == runs
    assert run.returncode == (1 if "apart" in runs else 0)  # the parallel run's failure, if it ran
    # the speed run's line, which scripts/ci_times.py finds it by in the job's log
    assert ("== the speed tests, alone" in run.stderr) == ("only" in runs)


def test_auto_starts_one_and_a_half_workers_a_core_rounded_and_at_least_one():
    """Why: on CI's four cores, a worker each kept 2.15 cores busy on average, the rest waiting on
    Qt, child processes, PulseAudio and the disk; six workers ran the same tests 26 % faster
    (Dec 11, locally pinned to four cores), and twice that, 3 a core, still passes."""
    assert [conftest.auto_workers(n) for n in (1, 2, 3, 4, 8, 16)] == [2, 3, 5, 6, 12, 24]
    assert conftest.auto_workers(0) == 1
    assert 1 <= conftest.cores() <= (os.cpu_count() or 1)


def test_pytest_xdist_asks_conftest_how_many_workers_auto_is():
    assert conftest.pytest_xdist_auto_num_workers(None) == conftest.auto_workers(conftest.cores())


def test_a_run_without_xdist_still_starts():
    """Why: the hook naming `-n auto`'s workers is xdist's; a run with xdist left out
    (`-p no:xdist`, as a coverage run by hand once was) stopped before any test, pytest not
    knowing the hook."""
    test = (
        "tests/test_tooling_speed.py::test_auto_starts_one_and_a_half_workers_a_core_rounded_and_"
    )
    test += "at_least_one"
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:xdist", "-p", "no:cacheprovider", test],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "1 passed" in run.stdout


def jobs_of(workflow):
    """{job name: its text} of a workflow of .github/workflows."""
    with open(os.path.join(ROOT, ".github", "workflows", workflow), encoding="utf-8") as f:
        text = f.read()
    parts = re.split(r"^  ([a-z0-9_-]+):\n", text[text.index("\njobs:\n") :], flags=re.M)
    return text, dict(zip(parts[1::2], parts[2::2], strict=True))


def test_on_ci_tier1_runs_the_rest_and_the_tour_job_the_checks_and_the_speed_tests_after_its_tour():
    _, jobs = jobs_of("ci.yml")
    tier1, tour = jobs["tier1"], jobs["tour"]
    assert "MUSIKATA_SPEED=apart sh scripts/test-tier1.sh" in tier1
    assert "MUSIKATA_COVERAGE: 1" in tier1 and "-m mypy" not in tier1
    order = [tour.index(s) for s in ("scripts/test-tour.sh", "-m mypy", "MUSIKATA_SPEED=only sh")]
    assert order == sorted(order)
    assert "MUSIKATA_COVERAGE" not in tour  # outside coverage (ci.md, "Coverage")
    assert tour.count("if: ${{ !cancelled() }}") == 2  # each, whether the step before passed
    assert "path: .mypy_cache" in tour


def test_the_deep_run_is_weekly_or_by_hand_on_the_properties_under_the_deep_profile():
    text, jobs = jobs_of("deep.yml")
    on = text[text.index("\non:\n") : text.index("\npermissions:")]
    assert "schedule:" in on and "workflow_dispatch:" in on
    assert "pull_request" not in on and "push" not in on  # off the merge's path
    assert "HYPOTHESIS_PROFILE: deep" in jobs["deep"]
    assert "sh scripts/test-tier1.sh -m hypothesis" in jobs["deep"]
    assert conftest.settings.get_profile("deep").max_examples >= 1000


def test_no_property_names_its_own_count_so_the_deep_profile_reaches_every_one():
    """Eight properties named their own count of 50 examples (until Dec 12, 2026), which the deep
    run's profile couldn't widen: their count is the profile's now, and stays so."""
    tests = os.path.join(ROOT, "tests")
    pinned = []
    for name in sorted(os.listdir(tests)):
        if name.startswith("test_") and name.endswith(".py"):
            with open(os.path.join(tests, name), encoding="utf-8") as f:
                pinned += [
                    f"{name}: {line.strip()}"
                    for line in f
                    if re.search(r"max_examples\s*=\s*\d", line)
                ]
    assert pinned == []


def test_macos_runs_syncs_real_disk_tests_on_its_case_blind_disk():
    """Decision 3 of Dec 12: a folder renamed in case only is tested on a real case-blind
    filesystem, not only the model: the macos-arm64 job runs the `realdisk` tests of names, apply
    and transfer with the build's Python (scripts/test-realdisk.sh; ci.md)."""
    _, jobs = jobs_of("ci.yml")
    mac = jobs["macos-arm64"]
    assert "sh scripts/test-realdisk.sh build/macos-arm64/python/bin/python3" in mac
    assert mac.index("scripts/build-macos.sh arm64") < mac.index("scripts/test-realdisk.sh")
    with open(os.path.join(ROOT, "scripts", "test-realdisk.sh"), encoding="utf-8") as f:
        script = f.read()
    assert "-m realdisk" in script
    for name in ("names", "apply", "transfer"):
        path = f"tests/test_sync_{name}.py"
        assert path in script
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            assert "@pytest.mark.realdisk" in f.read(), path


def test_the_real_disk_run_turns_off_the_qt_and_xdist_plugins_by_their_own_names():
    """Why: the macOS build's PySide6 is trimmed and holds no QtTest, which pytest-qt imports as it
    starts; `-p no:pytestqt` named no plugin, so pytest-qt loaded and the run stopped before any
    test (#213's CI, run 49065025787). `-p no:` takes a plugin's entry-point name."""
    from importlib.metadata import entry_points

    with open(os.path.join(ROOT, "scripts", "test-realdisk.sh"), encoding="utf-8") as f:
        off = re.findall(r"-p no:([\w.-]+)", f.read())
    names = {e.name for e in entry_points(group="pytest11")}
    plugins = [p for p in off if p != "cacheprovider"]
    assert sorted(plugins) == ["pytest-qt", "xdist"] and set(plugins) <= names


def test_the_real_disk_tests_import_only_what_their_run_installs():
    """CI's macOS run has pytest, Hypothesis and the app's own packages (scripts/test-realdisk.sh):
    a module one of its files imports as it loads, or a helper of theirs does, that is none of
    these fails the whole run there, and nowhere else."""
    import ast

    held = {"pytest", "hypothesis", "musikata", "musikata_core", "PySide6", "mutagen", "numpy",
            "av", "nacl", "zeroconf", "truststore"}  # fmt: skip
    tests = os.path.join(ROOT, "tests")
    with open(os.path.join(ROOT, "scripts", "test-realdisk.sh"), encoding="utf-8") as f:
        todo = re.findall(r"tests/(test_\w+)\.py", f.read())
    assert len(todo) >= 4
    seen: set[str] = set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        with open(os.path.join(tests, f"{name}.py"), encoding="utf-8") as f:
            body = ast.parse(f.read()).body
        for node in body:
            found = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module or ""] if isinstance(node, ast.ImportFrom) else [])  # fmt: skip
            for module in (m.split(".")[0] for m in found):
                if os.path.exists(os.path.join(ROOT, "scripts", f"{module}.py")):
                    continue  # the standard library's alone (pyproject.toml)
                if os.path.exists(os.path.join(tests, f"{module}.py")):
                    todo.append(module)
                else:
                    assert module in held or module in sys.stdlib_module_names, (name, module)
