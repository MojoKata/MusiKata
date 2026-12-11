"""CI's time against its budget (scripts/ci_times.py; docs/process/ci.md, "Time budget"): each
job's wait and run time, the run's wall time from its start to the `ci` gate's end, and the verdict.

Why: a run's time crept from 6 to 12 minutes over a few weeks with nobody looking, since GitHub
shows each job's time but not the run's against a limit; the gate's table and warning say it on
every run, and the trend shows where it went."""

import json
import os
import re
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import ci_times as ct  # noqa: E402

T0 = "2026-12-10T15:10:54Z"


def at(s):
    """GitHub's time s seconds after T0."""
    return f"2026-12-10T15:{10 + (54 + s) // 60:02d}:{(54 + s) % 60:02d}Z"


def api_job(name, created, started=None, done=None, conclusion="success", status="completed"):
    """A job as the API lists it: one started has a runner and its steps."""
    ran = started is not None and conclusion != "skipped"
    return {
        "name": name,
        "created_at": at(created),
        "started_at": at(started) if started is not None else None,
        "completed_at": at(done) if done is not None else None,
        "conclusion": conclusion if done is not None else None,
        "status": status if done is not None else status,
        "runner_name": "GitHub Actions 1000019184" if ran else None,
        "steps": [{"name": "Set up job", "conclusion": "success"}] if ran else [],
    }


RUN = {"id": 48577004572, "event": "pull_request", "head_branch": "disc-166", "run_started_at": T0}
JOBS = [
    api_job("tier1", 1, 3, 300),
    api_job("tour", 1, 3, 200),
    api_job("version", 1, 1, 0, conclusion="skipped"),
    api_job("coverage", 300, 302, 330),
    api_job("ci", 331, 333, 336),
]


def test_a_time_of_githubs_is_read_and_a_span_written_in_minutes_and_seconds():
    assert ct.seconds(at(65)) - ct.seconds(T0) == 65
    assert ct.span(65) == "1m 05s" and ct.span(0.4) == "0m 00s" and ct.span(None) == "—"
    assert ct.span(-3) == "0m 00s"


def test_the_budget_is_read_from_its_section_of_ci_md():
    with open(ct.DOC, encoding="utf-8") as f:
        assert ct.budget(f.read()) == 6.5  # docs/process/ci.md, "Time budget": the one place
    doc = "## Coverage\n\nunder **3 minutes**\n\n## Time budget\n\nstays under **6 minutes**.\n"
    assert ct.budget(doc) == 6
    with pytest.raises(ValueError, match="names no"):
        ct.budget("## Time budget\n\nsoon\n\n## Other\n\nunder **6 minutes**\n")


def test_a_budget_is_whole_minutes_or_a_decimal_and_is_written_as_it_was():
    assert ct.budget("## Time budget\n\nunder **6.5 minutes**, from the start\n") == 6.5
    assert ct.budget("## Time budget\n\nunder **10 minutes**\n") == 10.0
    assert ct.budget("## Time budget\n\nunder **6.25 minutes**\n") == 6.25
    for half_written in ("under **6. minutes**", "under **.5 minutes**", "under **6,5 minutes**"):
        with pytest.raises(ValueError, match="names no"):
            ct.budget(f"## Time budget\n\n{half_written}\n")
    assert ct.amount(6.5) == "6.5" and ct.amount(7.0) == "7" and ct.amount(7) == "7"
    run = ct.Run(1, "", [ct.Job("tier1", 2, 500, "success")], 502)
    assert "against a budget of 6.5 minutes: over." in ct.table(run, 6.5)
    assert "against a budget of 7 minutes: over." in ct.table(run, 7.0)
    assert "over the budget of 6.5 minutes (docs/process/ci.md" in ct.warning(run, 6.5)
    assert "over the budget of 7 minutes (docs" in ct.warning(run, 7.0)


def test_at_6_5_minutes_a_run_of_390_seconds_is_within_and_a_second_more_is_over():
    def run(wall, queued=2):
        return ct.Run(1, "", [ct.Job("tier1", queued, wall - queued, "success")], wall)

    assert ct.verdict(run(389), 6.5) == "within"
    assert ct.verdict(run(390), 6.5) == "within"  # 6.5 minutes exactly: not over
    assert ct.verdict(run(390.4), 6.5) == "queue"  # its 2 s wait covers the 0.4 s over
    assert ct.verdict(run(392), 6.5) == "queue"
    assert ct.verdict(run(393), 6.5) == "over"
    assert ct.verdict(run(391, queued=0), 6.5) == "over"
    assert ct.verdict(run(420), 7) == "within" and ct.verdict(run(420), 6.5) == "over"
    assert ct.warning(run(390), 6.5) is None


def test_a_jobs_wait_and_run_time_are_its_start_less_its_creation_and_its_end_less_its_start():
    assert ct.job(api_job("tier1", 1, 3, 300), now=0) == ct.Job("tier1", 2, 297, "success")
    assert ct.job(api_job("version", 1, 1, 0, conclusion="skipped"), now=0) is None


def test_a_job_still_waiting_or_running_counts_to_now():
    now = ct.seconds(at(100))
    waiting = api_job("macos-arm64", 10, status="queued")
    assert ct.job(waiting, now) == ct.Job("macos-arm64", 90, None, "queued")
    running = api_job("ci", 10, 20, status="in_progress")
    assert ct.job(running, now) == ct.Job("ci", 10, 80, "in_progress")
    odd = api_job("x", 10, 8, 30)  # started before it was made: GitHub's clocks, no wait
    assert ct.job(odd, now).queued == 0


def test_a_job_that_never_got_a_runner_waited_all_its_time_and_ran_nothing():
    """Run 48616306692's macos-arm64: GitHub couldn't find a macOS runner, and cancelled the job
    after 15 minutes; it shows a start at once, an empty runner name, runner 0 and no steps. It is a
    wait for a runner, so the run is over the budget by the queue, not by a job of ours."""
    stuck = dict(api_job("macos-arm64", 35, 35, 936, conclusion="cancelled"))
    stuck.update(runner_name="", runner_id=0, steps=[])
    assert ct.job(stuck, now=0) == ct.Job("macos-arm64", 901, None, "cancelled, no runner")
    asking = dict(api_job("macos-arm64", 35, 35, status="queued"), runner_name=None, steps=[])
    assert ct.job(asking, now=ct.seconds(at(100))) == ct.Job("macos-arm64", 65, None, "queued")
    run = ct.run_of(
        RUN,
        [
            api_job("tour", 35, 37, 214),
            api_job("tier1", 35, 37, 448, conclusion="failure"),
            stuck,
            api_job("ci", 936, 938, 946, conclusion="failure"),
        ],
        now=0,
    )
    assert run.wall == 946 and run.longest_queue == 901 and run.slowest.name == "tier1"
    assert ct.verdict(run, 7) == "queue"
    assert "by waiting for runners (the longest wait 15m 01s)" in ct.warning(run, 7)
    assert "| macos-arm64 | 15m 01s | — | cancelled, no runner |" in ct.table(run, 7)


def test_a_runs_wall_time_runs_from_its_start_to_the_gates_end():
    run = ct.run_of(RUN, JOBS, now=0)
    assert run.wall == 336 and run.title == "pull_request disc-166"
    assert [j.name for j in run.jobs] == ["tier1", "tour", "coverage", "ci"]  # slowest first
    assert run.slowest.name == "tier1" and run.longest_queue == 2


def test_in_the_gates_own_step_the_run_ends_now():
    jobs = JOBS[:-1] + [api_job("ci", 331, 333, status="in_progress")]
    now = ct.seconds(at(340))
    assert ct.run_of(RUN, jobs, now).wall == 340


def test_a_run_whose_gate_never_ran_ends_at_its_last_jobs_end_or_now():
    jobs = JOBS[:-1] + [api_job("ci", 331, 331, 330, conclusion="skipped")]
    assert ct.end(jobs, now=0) == ct.seconds(at(330))
    assert ct.end([api_job("tier1", 1, status="queued")], now=5.0) == 5.0


def test_a_run_is_within_over_or_over_only_by_the_queue():
    def run(wall, queued):
        return ct.Run(1, "", [ct.Job("tier1", queued, wall - queued, "success")], wall)

    assert ct.verdict(run(420, 2), 7) == "within"
    assert ct.verdict(run(430, 2), 7) == "over"
    assert ct.verdict(run(421, 2), 7) == "queue"  # a 2 s wait covers the 1 s over
    assert ct.verdict(run(600, 200), 7) == "queue"  # 400 s of its own
    assert ct.warning(run(420, 2), 7) is None
    over = ct.warning(run(500, 2), 7)
    assert over.startswith("::warning title=CI time budget::This run took 8m 20s, over the budget")
    assert "regression to raise with the owner (tier1 ran 8m 18s)" in over
    queue = ct.warning(run(600, 200), 7)
    assert "by waiting for runners (the longest wait 3m 20s)" in queue
    assert "regression" not in queue
    assert ct.warning(ct.Run(1, "", [], 500), 7).endswith("(no job ran)")


def test_the_table_lists_each_job_then_the_wall_time_the_slowest_job_and_the_longest_wait():
    out = ct.table(ct.run_of(RUN, JOBS, now=0), 7)
    assert out.startswith("Run 48577004572 (pull_request disc-166)\n\n| Job | Queued | Ran |")
    assert "| tier1 | 0m 02s | 4m 57s | success |" in out
    assert "version" not in out  # skipped: it never asked for a runner
    assert out.endswith(
        "Wall time 5m 36s, against a budget of 7 minutes: within. Slowest job: tier1 4m 57s; "
        "longest wait for a runner 0m 02s.\n"
    )
    assert "Slowest job: —" in ct.table(ct.Run(1, "", [], 3), 7)


def test_the_trend_has_a_line_per_run():
    runs = [ct.run_of(RUN, JOBS, now=0), ct.Run(2, "push master", [], 500)]
    lines = ct.trend(runs, 7).splitlines()
    assert (
        lines[2]
        == "| 48577004572 | pull_request disc-166 | 5m 36s | within | tier1 4m 57s | 0m 02s |"
    )
    assert lines[3] == "| 2 | push master | 8m 20s | over | — | 0m 00s |"


class Gh:
    """`gh api` answered from RUN and JOBS, each call kept."""

    def __init__(self, jobs=JOBS):
        self.jobs, self.calls = jobs, []

    def __call__(self, args):
        self.calls.append(args)
        path = args[1]
        if path.endswith("/runs/48577004572"):
            return json.dumps(dict(RUN, run_attempt=2))
        if "/attempts/" in path:
            return json.dumps({"total_count": len(self.jobs), "jobs": self.jobs})
        if "/workflows/ci.yml/runs?" in path:
            return json.dumps({"workflow_runs": [{"id": 48577004572}, {"id": 48577004572}]})
        raise AssertionError(args)


def test_in_the_gate_it_writes_the_table_to_the_summary_and_warns_when_over(tmp_path, capsys):
    summary = tmp_path / "summary.md"
    env = {
        "GITHUB_RUN_ID": "48577004572",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_REPOSITORY": "fork/MusiKata",
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    jobs = JOBS[:-1] + [api_job("ci", 331, 333, status="in_progress")]
    fake = Gh(jobs)
    assert ct.main(["--gate"], gh=fake, now=lambda: ct.seconds(at(600)), env=env) == 0
    out = capsys.readouterr().out
    assert summary.read_text().startswith("### Time\n\nRun 48577004572")
    assert "Wall time 10m 00s" in out and out.splitlines()[-1].startswith("::warning")
    assert fake.calls[1] == [
        "api",
        "repos/fork/MusiKata/actions/runs/48577004572/attempts/1/jobs?per_page=100",
    ]
    ct.main(["--gate"], gh=Gh(jobs), now=lambda: ct.seconds(at(340)), env=env)
    assert "::warning" not in capsys.readouterr().out


def test_runs_by_id_or_the_last_n_print_a_table_each_and_the_trend(capsys):
    fake = Gh()
    assert ct.main(["48577004572"], gh=fake, env={}) == 0
    out = capsys.readouterr().out
    assert out.count("| Job |") == 1 and "| Run | For | Wall |" in out
    assert fake.calls[1][1].endswith("/attempts/2/jobs?per_page=100")  # the latest attempt
    assert fake.calls[0][1].startswith(f"repos/{ct.REPO}/")
    fake = Gh()
    ct.main(["--last", "1", "--event", "pull_request"], gh=fake, env={})
    assert fake.calls[0][1].endswith("runs?status=completed&per_page=1&event=pull_request")
    assert capsys.readouterr().out.count("| Job |") == 1


def test_it_wants_runs_last_or_gate_alone():
    for argv in ([], ["--gate", "1"], ["--last", "3", "--gate"]):
        with pytest.raises(SystemExit):
            ct.main(argv, gh=Gh(), env={})


def test_gh_is_run_and_its_output_returned(monkeypatch):
    seen = []

    class Done:
        stdout = "out"

    monkeypatch.setattr(ct.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or Done())
    assert ct.gh(["api", "x"]) == "out" and seen == [["gh", "api", "x"]]


def test_the_gate_writes_the_times_first_reading_the_runs_jobs_and_never_failing_on_them():
    """ci.yml's `ci` job: the times step before the results' check, with the token's `actions:
    read` (a fork's pull request has it), and a failure of GitHub's API never fails the gate."""
    with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
        text = f.read()
    gate = re.split(r"^  ([a-z0-9_-]+):\n", text[text.index("\njobs:\n") :], flags=re.M)
    job = dict(zip(gate[1::2], gate[2::2], strict=True))["ci"]
    assert "actions: read" in job and "contents: read" in job and "write" not in job
    times = job.index("python3 scripts/ci_times.py --gate")
    assert job.index("continue-on-error: true") < times < job.index('test "$RESULTS"')
    assert "GH_TOKEN: ${{ github.token }}" in job and "if: always()" in job
