"""A pull request's test coverage impact (scripts/coverage_impact.py): the table its description
ends with, from the per-area tables two CI runs' coverage jobs printed: tier1 since it measures its
own coverage, a `coverage` job of its own in master's older runs.

Why: the coverage job's summary sits in the Actions run, where a reviewer doesn't look; the table
puts what a change did to each area's coverage in the pull request, worked out the same way each
time rather than read off logs by hand."""

import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import coverage_impact as ci  # noqa: E402

# as coverage_report.py prints it, in the coverage job's log: job, step, time, then the row
PREFIX = "coverage\tRun echo\t2026-11-26T14:47:46.0317050Z "
TIER1 = "tier1\tthe coverage\t2026-12-10T20:47:46.0317050Z "  # since tier1 measures its own
MASTER = """
| Area | Files | Lines | Lines reached | Branches | Branches reached | Floor (lines / branches) |
|---|---:|---:|---:|---:|---:|---|
| library | 6 | 97.2% | 445 of 458 | 93.2% | 110 of 118 | 0.0% / — |
| tags | 4 | 98.9% | 278 of 281 | 96.0% | 96 of 100 | — |
| playback | 3 | 98.1% | 205 of 209 | 98.2% | 55 of 56 | — |
| app | 8 | 99.1% | 768 of 775 | 92.7% | 139 of 150 | — |
| scripts | 14 | 34.8% | 921 of 2,643 | 35.7% | 333 of 932 | 15.2% / 15.4% |
| qml | 10 | not measured (coverage.py doesn't read QML) | | | | |
| **all** | 35 | 59.9% | 2,617 of 4,366 | 54.1% | 733 of 1,356 |  |
"""
BRANCH = """
| library | 12 | 99.2% | 1,525 of 1,537 | 97.0% | 446 of 460 | 0.0% / — |
| tags | 5 | 99.1% | 342 of 345 | 96.4% | 108 of 112 | — |
| playback | 3 | 98.1% | 205 of 209 | 98.2% | 55 of 56 | — |
| app | 11 | 99.5% | 2,359 of 2,372 | 96.7% | 532 of 550 | — |
| scripts | 14 | 34.9% | 923 of 2,645 | 36.4% | 340 of 934 | 15.2% / 15.4% |
| **all** | 45 | 75.3% | 5,354 of 7,108 | 70.1% | 1,481 of 2,112 |  |
"""


def log(table, prefix=PREFIX):
    return "\n".join(prefix + line for line in table.strip().splitlines())


def test_a_jobs_log_gives_each_measured_area_and_the_total_from_its_counts():
    found = ci.areas(log(MASTER))
    assert list(found) == ["library", "tags", "playback", "app", "scripts", "all"]
    assert found["scripts"] == ci.Area(921, 2643, 333, 932)
    assert found["all"].line_pct == pytest.approx(100 * 2617 / 4366)
    assert ci.areas(MASTER + MASTER.replace("445 of 458", "1 of 458"))["library"].lines == 445
    assert ci.Area(0, 0, 0, 0).line_pct is None and ci.Area(1, 2, 0, 0).branch_pct is None


def test_each_figure_after_carries_its_bands_mark():
    assert [ci.mark(p) for p in (100, 95.0, 94.99, 80.0, 79.9, 60.0, 59.9, 0)] == [
        "⭐", "⭐", "🟢", "🟢", "🟡", "🟡", "🔴", "🔴",
    ]  # fmt: skip


def test_the_table_has_the_areas_that_moved_half_a_point_and_the_total_always():
    out = ci.table(ci.areas(MASTER), ci.areas(BRANCH))
    lines = out.splitlines()
    assert lines[0] == (
        "| Area | Before (lines / branches) | After (lines / branches) | Gain (lines / branches) |"
    )
    rows = {line.split(" | ")[0].lstrip("| "): line for line in lines[2:] if line.startswith("|")}
    assert list(rows) == ["library", "app", "scripts", "**all**"]  # tags and playback moved less
    assert (
        rows["library"] == "| library | 97.2% / 93.2% | ⭐ 99.2% / ⭐ 97.0% | +2.1 / +3.7 |"
    )  # gains from the counts
    assert rows["scripts"].endswith("| 🔴 34.9% / 🔴 36.4% | +0.0 / +0.7 |")  # branches moved
    assert rows["**all**"] == "| **all** | 59.9% / 54.1% | 🟡 75.3% / 🟡 70.1% | +15.4 / +16.1 |"
    assert out.endswith("\n\n" + ci.LEGEND + "\n")


def test_each_area_the_change_touches_has_a_row_however_little_it_moved():
    """The owner's ask (Dec 11): a pull request shows each area it changes, beside any other that
    moved half a point, and the total; an area it touches that isn't measured (QML) has none."""
    out = ci.table(ci.areas(MASTER), ci.areas(BRANCH), {"tags", "qml"})
    rows = [line.split(" | ")[0].lstrip("| ") for line in out.splitlines()[2:] if line[:1] == "|"]
    assert rows == ["library", "tags", "app", "scripts", "**all**"]  # in the table's order
    assert "| tags | 98.9% / 96.0% | ⭐ 99.1% / ⭐ 96.4% | +0.2 / +0.4 |" in out


def test_the_areas_a_change_touches_are_its_code_and_its_tests():
    paths = [
        "src/musikata_core/sync/net.py",  # sync's code
        "tests/conftest.py",  # no area's: none
        "src/musikata/qml/SyncPage.qml",  # qml
        "tests/test_sync_store.py",  # sync's tests
        "tests/test_coverage_impact.py",  # scripts' tests
        "docs/process/ci.md",  # not code nor a test
    ]
    assert ci.touched(paths) == {"sync", "qml", "scripts"}


def test_an_area_new_or_gone_has_a_row_with_a_dash_for_the_side_it_isnt_on():
    before = {"tags": ci.Area(1, 2, 1, 2), "all": ci.Area(1, 2, 1, 2)}
    after = {"library": ci.Area(9, 10, 0, 0), "all": ci.Area(9, 10, 1, 2)}
    rows = ci.table(before, after).splitlines()[2:4]
    assert rows[0] == "| library | — / — | 🟢 90.0% / — | — / — |"
    assert rows[1] == "| tags | 50.0% / 50.0% | — / — | — / — |"


class Gh:
    """`gh` as the script calls it, answering from canned output."""

    def __init__(self, master_runs=None, unmeasured=(), tier1=()):
        self.calls = []
        self.master_runs = (
            [{"databaseId": 1, "headSha": "a" * 40}] if master_runs is None else (master_runs)
        )
        self.unmeasured = set(unmeasured)  # runs whose coverage job didn't pass
        self.tier1 = set(tier1)  # runs whose tier1 job measured coverage, with no coverage job

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["pr", "view"] and "files" in args:
            return json.dumps({"files": [{"path": "src/musikata_core/tags.py"}]})
        if args[:2] == ["pr", "view"]:
            return json.dumps({"headRefOid": "b" * 40})
        if args[:2] == ["run", "list"]:
            if "master" in args:
                return json.dumps(self.master_runs)
            return json.dumps([{"databaseId": 2, "headSha": "b" * 40}])
        if args[:2] == ["run", "view"] and "--json" in args:
            run = int(args[2])
            coverage = "failure" if run in self.unmeasured else "success"
            name = "tier1" if run in self.tier1 else "coverage"
            jobs = [
                {"name": "pages", "conclusion": "failure", "databaseId": 90},
                {"name": name, "conclusion": coverage, "databaseId": 100 + run},
            ]
            if name == "coverage":  # an older run: tier1 ran too, its log no table
                jobs.append({"name": "tier1", "conclusion": "success", "databaseId": 200 + run})
            return json.dumps({"jobs": jobs})
        if args[:3] == ["run", "view", "--job"]:  # the coverage job's log alone
            run = int(args[3]) - 100
            body = MASTER if run == 1 else BRANCH
            return log(body, TIER1 if run in self.tier1 else PREFIX)
        raise AssertionError(args)


def test_for_a_pr_it_compares_masters_last_green_run_with_the_pr_heads(capsys):
    fake = Gh()
    assert ci.main(["--pr", "44"], gh=fake) == 0
    out = capsys.readouterr().out
    assert out.startswith(
        "Before: master at aaaaaaaa (run 1). After: this branch at bbbbbbbb (run 2).\n\n| Area"
    )
    assert "| library | 97.2% / 93.2% |" in out
    assert "| tags | 98.9% / 96.0% |" in out  # the area its files are in, moved or not
    # each run's coverage job's own log, not the run's: a job cancelled unstarted has none
    assert ["run", "view", "--job", "101", "--repo", ci.REPO, "--log"] in fake.calls
    listed = [c for c in fake.calls if c[:2] == ["run", "list"]]
    assert listed[1][-2:] == ["--commit", "b" * 40] and "completed" in listed[0]


def test_a_run_counts_by_its_coverage_job_not_by_how_the_whole_run_ended(capsys):
    """Master's run after a merge failed at its Pages deploy, with its coverage measured: it is
    the base; a run whose coverage job didn't pass is passed over for the one before."""
    runs = [{"databaseId": 7, "headSha": "c" * 40}, {"databaseId": 1, "headSha": "a" * 40}]
    fake = Gh(master_runs=runs, unmeasured={7})
    base, _ = ci.runs_for_pr(fake, 58)
    assert base == {"id": "1", "sha": "a" * 40}
    assert ci.runs_for_pr(Gh(master_runs=runs), 58)[0]["id"] == "7"  # its pages job failed


def test_two_runs_by_id_are_compared_as_given(capsys):
    assert ci.main(["1", "2"], gh=Gh()) == 0
    assert capsys.readouterr().out.startswith(
        "Before: master at run 1. After: this branch at run 2."
    )
    assert ci.main(["--pr", "44", "1", "2"], gh=Gh()) == 0  # those runs, the PR's areas
    out = capsys.readouterr().out
    assert out.startswith("Before: master at run 1.") and "| tags | 98.9% / 96.0% |" in out


def test_no_green_run_or_no_table_stops_it_saying_why():
    with pytest.raises(SystemExit, match=r"whose coverage job \(coverage or tier1\) passed"):
        ci.main(["--pr", "44"], gh=Gh(master_runs=[]))
    with pytest.raises(SystemExit, match=r"whose coverage job \(coverage or tier1\) passed"):
        ci.main(["--pr", "44"], gh=Gh(unmeasured={1}))
    fake = Gh()
    with pytest.raises(SystemExit, match="no coverage table"):
        ci.run_areas(lambda a: fake(a) if "--json" in a else "coverage\tRun\tt none\n", "3")
    with pytest.raises(SystemExit, match=r"coverage job \(coverage or tier1\) didn't pass"):
        ci.main(["1", "2"], gh=Gh(unmeasured={2}))  # a run given by id whose job failed


def test_since_takes_the_areas_of_what_changed_from_a_ref_to_the_head_run(capsys):
    """A stacked pull request from a fork lists its predecessors' files as its own: --since names
    the predecessor, and the areas are those of the diff from it to the head run's commit."""
    asked = []

    def fake_git(args):
        asked.append(args)
        return "src/musikata_core/tags.py\ndocs/process/ci.md\n"

    def fake_gh(args):
        if args[:2] == ["run", "view"] and "headSha" in args:
            return json.dumps({"headSha": "c" * 40})
        return Gh()(args)

    assert (
        ci.main(["--pr", "44", "1", "2", "--since", "pairing-app"], gh=fake_gh, git=fake_git) == 0
    )
    out = capsys.readouterr().out
    assert asked == [["diff", "--name-only", "pairing-app..." + "c" * 40]]
    assert "| tags | 98.9% / 96.0% |" in out  # the diff's area, though it moved little


def test_changed_since_lists_the_diffs_paths():
    assert ci.changed_since(lambda a: "a.py\nb/c.py\n", "x", "y") == ["a.py", "b/c.py"]


def test_it_wants_a_pr_or_two_runs():
    for argv in ([], ["1"], ["--pr", "4", "1"]):
        with pytest.raises(SystemExit):
            ci.main(argv, gh=Gh())


def test_gh_is_run_and_its_output_returned(monkeypatch):
    seen = []

    class Done:
        stdout = "out"

    monkeypatch.setattr(ci.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or Done())
    assert ci.gh(["run", "list"]) == "out" and seen == [["gh", "run", "list"]]


def test_a_runs_coverage_job_is_its_coverage_job_when_it_has_one_else_tier1():
    """Master's runs before tier1 measured its own coverage have a `coverage` job, whose log holds
    the table (tier1's holds none); the runs since have tier1 alone. A run counts when that job
    passed."""
    old = [
        {"name": "tier1", "conclusion": "success"},
        {"name": "coverage", "conclusion": "success"},
    ]
    assert ci.measuring(old)["name"] == "coverage"
    old[1]["conclusion"] = "failure"
    assert ci.measuring(old) is None  # not tier1's instead: its log has no table
    new = [{"name": "tour", "conclusion": "failure"}, {"name": "tier1", "conclusion": "success"}]
    assert ci.measuring(new)["name"] == "tier1"
    new[1]["conclusion"] = "failure"
    assert ci.measuring(new) is None and ci.measuring([{"name": "site"}]) is None


def test_a_pr_measured_by_tier1_is_compared_with_an_older_master_run_measured_by_coverage(capsys):
    fake = Gh(tier1={2})
    assert ci.main(["--pr", "44"], gh=fake) == 0
    out = capsys.readouterr().out
    assert "| library | 97.2% / 93.2% | ⭐ 99.2% / ⭐ 97.0% |" in out  # MASTER's, then BRANCH's
    logs = [c[3] for c in fake.calls if c[:3] == ["run", "view", "--job"]]
    assert logs == ["101", "102"]  # master's coverage job, the PR's tier1


def test_only_the_coverage_jobs_own_lines_are_read():
    fake = Gh(tier1={3})
    assert ci.run_areas(fake, "3")["all"].lines == 5354  # tier1's lines
    stray = lambda a: fake(a) if "--json" in a else log(BRANCH)  # noqa: E731  (coverage's prefix)
    with pytest.raises(SystemExit, match="no coverage table in its tier1 job"):
        ci.run_areas(stray, "3")
