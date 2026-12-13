"""CI's time against its budget (docs/process/ci.md, "Time budget"): each job's wait for a runner
and its run time, and the run's wall time, from the run's start to the `ci` gate's end.

    ci_times.py RUN...        those runs of ci.yml, by id: a table each, then the trend
    ci_times.py --last N      the last N completed runs of ci.yml (--event pull_request: theirs)
    ci_times.py --gate        in the `ci` job: this run so far, into the job's summary, and a
                              warning when it is over the budget

The budget is the one ci.md's "Time budget" names, read from there, so the number lives in one
place. A run is over it when its wall time is; when the wall time less its longest wait for a runner
is within it, the runners' queue made the difference, which isn't ours to fix, and the warning says
so. Beside each run, two gauges of its runners' speed, so a slow runner can be told from a
regression: the speed phase's time, the speed tests run alone, the same work on every run, from the
log of the job that ran them (`tour`; `tier1` before Dec 12, 2026), and tier 1's own, the seconds
`scripts/gauge.py`'s fixed work took on the tier1 job's runner before its tests. GitHub is read
through `gh api` (GH_TOKEN; the workflow's `actions: read` lets a fork's pull request read its own
run's jobs and their logs); the repository is GITHUB_REPOSITORY's, or REPO."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

REPO = "MojoKata/MusiKata"
WORKFLOW = "ci.yml"
GATE = "ci"  # the job the master ruleset requires: the run's end, for the budget
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "process", "ci.md")
SECTION = "## Time budget"
# the line scripts/tier1-pytest.sh starts the speed run with, and the jobs whose log may hold it,
# the job that runs it now first
SPEED_MARK = "== the speed tests, alone"
SPEED_JOBS = ("tour", "tier1")
GAUGE_MARK = "== tier 1's gauge:"  # scripts/gauge.py's line, in the tier1 job's log
GAUGE_JOB = "tier1"


def seconds(stamp: str) -> float:
    """Epoch seconds of one of GitHub's times, "2026-12-10T15:10:54Z"."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def span(s: float | None) -> str:
    """A duration as "4m 05s", "—" when there is none."""
    if s is None:
        return "—"
    s = max(0, round(s))
    return f"{s // 60}m {s % 60:02d}s"


def budget(text: str) -> float:
    """The budget in minutes, from ci.md's text: the "under **N minutes**" of its Time budget
    section, N whole (7) or with a decimal point (6.5)."""
    part = text.partition(SECTION)[2].split("\n## ")[0]
    m = re.search(r"under \*\*(\d+(?:\.\d+)?) minutes\*\*", part)
    if not m:
        raise ValueError(f'ci.md\'s "{SECTION[3:]}" names no "under **N minutes**"')
    return float(m.group(1))


def amount(minutes: float) -> str:
    """The budget as written: "7" for a whole number of minutes, "6.5" otherwise."""
    return f"{minutes:g}"


@dataclass(frozen=True)
class Job:
    """A job's wait for a runner and its run time, in seconds (None: not that far yet)."""

    name: str
    queued: float | None
    ran: float | None
    result: str


@dataclass(frozen=True)
class Run:
    """A run of ci.yml: what it was for, its jobs, and its wall time in seconds."""

    id: int
    title: str
    jobs: list[Job]
    wall: float
    speed: float | None = None  # the speed phase's seconds, the tour runner's gauge (None: none)
    gauge: float | None = None  # gauge.py's seconds on tier1's runner (None: not found)

    @property
    def slowest(self) -> Job | None:
        timed = [j for j in self.jobs if j.ran is not None]
        return max(timed, key=lambda j: j.ran or 0) if timed else None

    @property
    def longest_queue(self) -> float:
        return max((j.queued or 0 for j in self.jobs), default=0)


def job(api: dict, now: float) -> Job | None:
    """A job of the API's list, or None for one skipped (it never asked for a runner). One still
    waiting or running counts to now. A job that never got a runner (no runner named, no step run)
    waited all its time, whatever GitHub says of its start: one cancelled after 15 minutes of
    asking for a macOS runner shows a start at once and an end, and ran nothing."""
    if api.get("conclusion") == "skipped":
        return None
    created = seconds(api["created_at"])
    done = seconds(api["completed_at"]) if api.get("completed_at") else None
    if not api.get("runner_name") or not api.get("steps"):
        result = api.get("conclusion") or api.get("status") or ""
        return Job(api["name"], (done if done is not None else now) - created, None,
                   f"{result}, no runner" if done is not None else result)  # fmt: skip
    started = seconds(api["started_at"]) if api.get("started_at") else None
    if started is not None and started < created:  # skipped jobs and the odd clock: no wait
        started = created
    queued = (started if started is not None else now) - created
    ran = None if started is None else (done if done is not None else now) - started
    return Job(api["name"], queued, ran, api.get("conclusion") or api.get("status") or "")


def end(api_jobs: list[dict], now: float) -> float:
    """The run's end: the gate's, when it finished; while it runs (the gate's own step) or
    never ran (the run cancelled), now or the last job's end."""
    gate = [
        j for j in api_jobs if j["name"] == GATE and j.get("conclusion") not in (None, "skipped")
    ]
    if gate and gate[0].get("completed_at"):
        return seconds(gate[0]["completed_at"])
    if any(j["name"] == GATE and j.get("status") == "in_progress" for j in api_jobs):
        return now
    ends = [seconds(j["completed_at"]) for j in api_jobs if j.get("completed_at")]
    return max(ends) if ends else now


def run_of(api_run: dict, api_jobs: list[dict], now: float) -> Run:
    """A Run from the API's run and its attempt's jobs, timed to `now` where they haven't ended."""
    jobs = [j for j in (job(a, now) for a in api_jobs) if j is not None]
    jobs.sort(key=lambda j: -(j.ran or 0))
    title = f"{api_run.get('event', '')} {api_run.get('head_branch', '')}".strip()
    wall = end(api_jobs, now) - seconds(api_run["run_started_at"])
    return Run(int(api_run["id"]), title, jobs, wall)


def speed_phase(log: str) -> float | None:
    """The seconds pytest says the speed run took, from a job's log: the summary line ("13 passed,
    9257 deselected, 1 warning in 59.28s") after SPEED_MARK; None when the log has no speed run, or
    it never said."""
    _, mark, after = log.partition(SPEED_MARK)
    if not mark:
        return None
    m = re.search(r"\b\d+ (?:passed|failed)\b[^\n]* in (\d+(?:\.\d+)?)s\b", after)
    return float(m.group(1)) if m else None


def gauge_line(log: str) -> float | None:
    """The seconds scripts/gauge.py's fixed work took, from the tier1 job's log: its line,
    "== tier 1's gauge: 2.41s (…)"; None when the log has none (a run from before it)."""
    m = re.search(re.escape(GAUGE_MARK) + r" (\d+(?:\.\d+)?)s\b", log)
    return float(m.group(1)) if m else None


def seconds_of(s: float | None) -> str:
    """A short time as "2.4 s", "—" when there is none."""
    return "—" if s is None else f"{s:.1f} s"


def gauges(run: Run) -> str:
    """The run's two gauges, in words."""
    return (
        f"the speed phase, the tour runner's gauge, {span(run.speed)}; "
        f"tier 1's runner's gauge, {seconds_of(run.gauge)}"
    )


def verdict(run: Run, minutes: float) -> str:
    """ "within" the budget; over it only by the runners' "queue" (the wall time less the longest
    wait is within); or "over"."""
    limit = minutes * 60
    if run.wall <= limit:
        return "within"
    return "queue" if run.wall - run.longest_queue <= limit else "over"


def _slowest(run: Run) -> str:
    slow = run.slowest
    return f"{slow.name} {span(slow.ran)}" if slow else "—"


def table(run: Run, minutes: float) -> str:
    """A run's jobs, slowest first, then its wall time against the budget, as Markdown."""
    rows = [
        f"Run {run.id} ({run.title})",
        "",
        "| Job | Queued | Ran | Result |",
        "|---|---:|---:|---|",
    ]
    rows += [f"| {j.name} | {span(j.queued)} | {span(j.ran)} | {j.result} |" for j in run.jobs]
    rows += [
        "",
        f"Wall time {span(run.wall)}, against a budget of {amount(minutes)} minutes: "
        f"{verdict(run, minutes)}. Slowest job: {_slowest(run)}; "
        f"longest wait for a runner {span(run.longest_queue)}; {gauges(run)}.",
    ]
    return "\n".join(rows) + "\n"


def trend(runs: list[Run], minutes: float) -> str:
    """A row per run: its wall time, its verdict, its slowest job and its longest wait."""
    rows = [
        "| Run | For | Wall | Budget | Slowest job | Longest wait | Speed phase | Tier 1 gauge |",
        "|---|---|---:|---|---|---:|---:|---:|",
    ]
    for r in runs:
        rows.append(
            f"| {r.id} | {r.title} | {span(r.wall)} | {verdict(r, minutes)} "
            f"| {_slowest(r)} | {span(r.longest_queue)} | {span(r.speed)} "
            f"| {seconds_of(r.gauge)} |"
        )
    return "\n".join(rows) + "\n"


def warning(run: Run, minutes: float) -> str | None:
    """The `::warning` a run over the budget gets, or None."""
    v = verdict(run, minutes)
    if v == "within":
        return None
    head = (
        f"::warning title=CI time budget::This run took {span(run.wall)}, over the budget of "
        f'{amount(minutes)} minutes (docs/process/ci.md, "Time budget")'
    )
    if v == "queue":
        return (
            f"{head}, by waiting for runners (the longest wait {span(run.longest_queue)}): "
            "not ours to fix, but raise it if it keeps happening"
        )
    slow = run.slowest
    named = f"{slow.name} ran {span(slow.ran)}" if slow else "no job ran"
    if run.speed is not None or run.gauge is not None:
        named += f"; {gauges(run)}"
    return f"{head}: a regression to raise with the owner ({named})"


Gh = Callable[[list[str]], str]


def gh(args: list[str]) -> str:
    """`gh` with `args`, its output."""
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def fetch(
    gh: Gh, repo: str, run_id: int | str, attempt: int | str | None = None
) -> tuple[dict, list[dict]]:
    """The API's run and the jobs of its attempt (the latest, unless named)."""
    api_run = json.loads(gh(["api", f"repos/{repo}/actions/runs/{run_id}"]))
    n = attempt or api_run.get("run_attempt") or 1
    jobs = json.loads(
        gh(["api", f"repos/{repo}/actions/runs/{run_id}/attempts/{n}/jobs?per_page=100"])
    )
    return api_run, jobs["jobs"]


def log_of(gh: Gh, repo: str, api_job: dict) -> str | None:
    """A finished job's log; None when it can't be read (a log is GitHub's, and may lag its job's
    end). The log keeps the colours of the tools' output, which `gh api` passes only when asked
    to; a `gh` too old to know that flag is asked without it."""
    path = f"repos/{repo}/actions/jobs/{api_job['id']}/logs"
    for args in (["api", "--allow-escape-sequences", path], ["api", path]):
        try:
            return gh(args)
        except (subprocess.CalledProcessError, OSError, ValueError):  # ValueError: not UTF-8
            continue
    return None


def _finished(api_jobs: list[dict]) -> dict[str, dict]:
    return {j["name"]: j for j in api_jobs if j.get("id") and j.get("completed_at")}


def speed_of(gh: Gh, repo: str, api_jobs: list[dict]) -> float | None:
    """The speed phase's seconds, from the log of the first finished job of SPEED_JOBS that holds
    it; None when none does or a log can't be read."""
    named = _finished(api_jobs)
    for name in SPEED_JOBS:
        if name in named and (log := log_of(gh, repo, named[name])) is not None:
            found = speed_phase(log)
            if found is not None:
                return found
    return None


def gauge_of(gh: Gh, repo: str, api_jobs: list[dict]) -> float | None:
    """Tier 1's gauge, from the finished tier1 job's log; None when it has none or can't be
    read."""
    job = _finished(api_jobs).get(GAUGE_JOB)
    log = log_of(gh, repo, job) if job is not None else None
    return gauge_line(log) if log is not None else None


def timed(gh: Gh, repo: str, api_run: dict, api_jobs: list[dict], now: float) -> Run:
    """A Run with its gauges read from its jobs' logs."""
    run = run_of(api_run, api_jobs, now)
    return replace(run, speed=speed_of(gh, repo, api_jobs), gauge=gauge_of(gh, repo, api_jobs))


def last(gh: Gh, repo: str, n: int, event: str | None) -> list[int]:
    """The ids of the last n completed runs of ci.yml, newest first."""
    query = f"status=completed&per_page={n}" + (f"&event={event}" if event else "")
    found = json.loads(gh(["api", f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?{query}"]))
    return [int(r["id"]) for r in found["workflow_runs"]][:n]


def main(
    argv: list[str] | None = None,
    gh: Gh = gh,
    now: Callable[[], float] = time.time,
    env: dict[str, str] | None = None,
) -> int:
    env = dict(os.environ) if env is None else env
    p = argparse.ArgumentParser(prog="ci_times.py", description=__doc__.split("\n\n")[0])
    p.add_argument("runs", nargs="*", type=int, metavar="RUN", help="runs of ci.yml, by id")
    p.add_argument("--last", type=int, metavar="N", help="the last N completed runs of ci.yml")
    p.add_argument("--event", help="with --last: only runs of this event (pull_request, push)")
    p.add_argument("--gate", action="store_true", help="this run (GITHUB_RUN_ID), in the ci job")
    p.add_argument("--doc", default=DOC, help="where the budget is read (docs/process/ci.md)")
    a = p.parse_args(argv)
    if sum(map(bool, (a.runs, a.last is not None, a.gate))) != 1:
        p.error("give run ids, --last N or --gate")
    with open(a.doc, encoding="utf-8") as f:
        minutes = budget(f.read())
    repo = env.get("GITHUB_REPOSITORY") or REPO
    if a.gate:
        api_run, api_jobs = fetch(gh, repo, env["GITHUB_RUN_ID"], env.get("GITHUB_RUN_ATTEMPT"))
        run = timed(gh, repo, api_run, api_jobs, now())
        out = table(run, minutes)
        sys.stdout.write(out)
        if env.get("GITHUB_STEP_SUMMARY"):
            with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write("### Time\n\n" + out)
        line = warning(run, minutes)
        if line:
            print(line)
        return 0
    ids = a.runs or last(gh, repo, a.last, a.event)
    runs = []
    for i in ids:
        api_run, api_jobs = fetch(gh, repo, i)
        runs.append(timed(gh, repo, api_run, api_jobs, now()))
    for run in runs:
        sys.stdout.write(table(run, minutes) + "\n")
    sys.stdout.write(trend(runs, minutes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
