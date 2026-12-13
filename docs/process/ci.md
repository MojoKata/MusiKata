# CI's measures and the Pages site

What CI measures beyond passing tier 1, where it publishes it, and how a failed step says why. When
each run happens is [`testing.md`](testing.md) ("CI"); the builds and their signing,
[`build-and-release.md`](build-and-release.md).

## Coverage

Tier 1 runs its tests under coverage.py (`MUSIKATA_COVERAGE=1`, `scripts/test-tier1.sh`; the pin is
`COVERAGE` in `packaging/versions.env`, the settings `[tool.coverage.*]` in `pyproject.toml`): lines
and branches of `src/` and `scripts/`, in pytest's process and pytest-xdist's workers, which run
the tests in parallel ([`testing.md`](testing.md), "In parallel"), in the worker processes
(`concurrency = ["thread", "multiprocessing"]`, A1.3) and in every Python process the tests start
that inherits its environment (`patch = ["subprocess"]`, which is how the xdist workers are
measured too). A process started with an environment of its own isn't measured. Each process
writes its own data file. The speed tests run outside it, in the `tour` job ("Time budget"): they
reached no line or branch the rest of tier 1 doesn't (Dec 12, 2026, the coverage table the same to
the branch with them and without), as each times code other tests check.

Once the tests pass, the `tier1` job combines the data and runs `scripts/coverage_report.py report
--check` itself, from the checkout its tests ran on (two commits deep, for the changed lines), and
keeps what it reports as the `coverage` artifact, failed or not. (Older runs did this in a
`coverage` job of their own, after `tier1`; `coverage_impact.py` reads either.)

- **By area:** line and branch coverage of each area's code (`scripts/areas.py`, the same areas as
  the `area:` labels), in tier1's summary and in `summary.md`.
- **A floor per area,** in `tests/coverage-floor.json`: an area below its floor in lines or branches
  fails the job. `coverage_report.py floor` raises each floor to a run's measure less **3 lines and
  3 branches**, rounded down to a tenth of a point, so run-to-run jitter doesn't fail a small area;
  it never lowers one. A floor is lowered only by hand, with the reason in the commit.
- **The changed lines:** of the lines a pull request adds or changes in `src/` and `scripts/`, how
  many tier 1 reaches, and a notice on each of the largest stretches it doesn't, which the pull
  request shows on those lines.
- **The impact on a pull request:** CI can't write to a pull request from a fork (its token reads
  only), so its description ends with the table `scripts/coverage_impact.py --pr N` prints once
  CI is green: each area's lines and branches before (master's last green run) and after (the pull
  request's): each area the pull request changes (its code or its tests, `scripts/areas.py`),
  however little it moved, any other that moved half a point or more, and the total always, each
  figure after marked ⭐ from 95 %, 🟢 from 80 %, 🟡 from 60 % and 🔴 under it. A pull request
  stacked on another (its base can only be master, from a fork) is measured against its
  predecessor's run, with `--since` naming the predecessor's branch so its areas are its own
  change's: `coverage_impact.py --pr N PRED_RUN HEAD_RUN --since PRED_BRANCH`.
- **QML** isn't Python, and coverage.py can't read it: the `qml` area is listed with its file count
  and no figure, and has no floor. Its tests drive the QML offscreen against the real models, which
  count in `app`.

A floor is raised only from CI's measure of the change that raises it: the `coverage` artifact of
its run (`gh run download RUN -n coverage -D build/coverage-ci`, then `coverage_report.py floor
build/coverage-ci/totals.json`), committed to that change before it merges; never from a local run.
The artifact holds the HTML report (`html/index.html`), `totals.json`, `files.json` (each file's
counts) and coverage.py's own `coverage.json`.

## The Pages site

The repository's GitHub Pages site, https://mojokata.github.io/MusiKata/, is built by
`scripts/coverage_site.py` and published on each push to `master`. It has three pages:

- **Coverage** (`index.html`, the site's front page): tier1's coverage figures by area against
  their floors, each area's files linked to their line-by-line report (`report/`), and each area's
  line and branch coverage over the pushes, with the sums *App* (every area but the scripts') and
  *Overall*. Beside it are `history.json`, a point per push (its commit, pull request, totals by
  area and findings by area), and `files.json`.
- **Hardening** (`hardening.html`, `scripts/hardening.py`): each sweep of the shared `review` skill,
  a label `sweep:<name>` such as `sweep:CR1`, with its anchor issue and its steps, the anchor's
  sub-issues titled "CR1.n …", each with the pull request GitHub links as closing it; each step's
  findings, the issues below it at any depth, with their severity ("severity High", "Med" or "Low"
  in the body), area (the `area:` label, else the step's) and state (open; waiting on the owner
  while it carries `refine`, `dismiss` or `question`; fixed; closed); the coverage and findings by
  area; each area's mutation testing, from its latest record in `docs/hardening/mutation/`, marked
  "baseline, changed since" when a module has changed since that record or isn't in it; and the open
  issues labelled `gap` or `question` that aren't findings. Only an issue's number, title, labels,
  state and severity reach the page; its body text doesn't.
- **Screenshots** (`screenshots/index.html`): the Linux tour (A1.6), `master`'s under
  `screenshots/master/`, replaced by each push, and each release's under `screenshots/<version>/`,
  kept; all listed in `screenshots/index.json`. `screenshots/latest/` is a copy of the newest
  release's tour, or `master`'s while there is no release, made afresh by each build.

The `site` job builds it on every run, a pull request's included, after `tier1` and the tour: it
downloads their artifacts, brings in each published release's tour the site doesn't hold yet
(`coverage_site.py release-tours DIR`, from CI's passing run of its tag, while GitHub keeps that
artifact, 90 days), reads the issues with the job's token, runs `scripts/public_text.py check` on
the pages, and keeps the site as the `site` artifact, so a pull request's site can be downloaded and
opened (`gh run download RUN -n site`). The `pages` job runs on a push to `master` only, after `ci`
and `site`: it alone may deploy, to the `github-pages` environment, which takes deployments from
`master` alone.

A deployment replaces the whole site, so what the site keeps across pushes lives on the site itself:
each build reads `history.json` and `screenshots/index.json` (and the files it lists) back from the
published site and carries them into the new one, with this commit's point added last. A site that
answers with neither file starts afresh only while there is no site at all; any other failure to
read them, or the issues, fails the job, so a bad moment never starts the history over. A run on
`master` never cancels another that is running, so each build reads what the one before it
published.

Built by hand, it is a preview of what publishing a commit would show, from a `coverage` artifact:

```sh
gh run download RUN -n coverage -D build/coverage
python3 scripts/coverage_site.py build          # build/site/index.html
```

`MUSIKATA_SITE` reads the history from another address (a local server, say), and `MUSIKATA_REPO`
names another repository's issues.

## A tag's signing and draft

A `v*` tag runs the same jobs, then `version` (the tag is `__version__`), and once `ci` and
`version` have passed, the two jobs of the release: `sign`, in the `release` environment, which
waits for the owner's approval and signs the AppImage with the release key's subkey
(`scripts/sign-appimage.sh`), and `release`, which makes the tag's draft release with the nine
files and the record's notes (`scripts/release-draft.sh`). Neither runs on a pull request or a push
to `master`, and `ci` doesn't wait on them. Both are described in
[`build-and-release.md`](build-and-release.md), "Signing"; the owner's side, in
[`release.md`](release.md), 3.

## Master's dev builds

A push to `master`, once `ci` has passed, runs `dev`: the four builds and their `.sha256`s become
the draft pre-release `dev`, replacing the one the last merge made (`scripts/release-dev.sh`). It
and `release` are the only jobs that write to the repository. The draft is unsigned, never
published and not a release; [`build-and-release.md`](build-and-release.md), "Dev builds", says
where it is and how its builds are started.

## Time budget

A pull request's run stays under **6.5 minutes**, measured from the run's start to the `ci` gate's
end. This line is where the number lives: `scripts/ci_times.py` reads it from here. Once runs settle
around 5 minutes, it may come down to 6.

- **Measured on every run.** The `ci` job's first step (`ci_times.py --gate`) writes a table to the
  run's summary: each job's wait for a runner and its run time, slowest first, the run's wall time
  against the budget, the slowest job and the longest wait. It reads the run's jobs with the job's
  own token (`actions: read`, which a fork's pull request has too), and a failure to read them never
  fails the gate.
- **Over the budget** the step emits a warning naming the budget. A run over it is a regression to
  raise with the owner at once, with the table, unless its longest wait for a runner accounts for
  the excess (the wall time less that wait is within): the runners' queue isn't ours to fix, and the
  warning says so; a pattern of such waits is raised all the same. A job that never got a runner
  (none named, no step run) waited all its time, even one GitHub shows started and then
  cancelled: the table says "cancelled, no runner".
- **The trend:** `scripts/ci_times.py --last 10` (with `--event pull_request` for pull requests'
  runs), or run ids, prints the same table for each run and a line per run: its wall time, its
  verdict, its slowest job, its longest wait and its two gauges. It goes through `gh api`, as the
  user `gh` is signed in as.
- **The runners' gauges:** the speed phase, the speed tests run alone, does the same work on every
  run, so its time says how fast the runner was: GitHub's runners differ about twice (the same 11
  speed tests took 23.6 s on one and 46 s on another, Dec 11). `ci_times.py` reads it from the
  job's log that ran it (pytest's time after `== the speed tests, alone`; the `tour` job's, the
  `tier1` job's in older runs) and shows it beside each run, in the table, the trend and the
  warning, so a run over the budget on a slow runner can be told from a regression. Since Dec 12,
  2026 the speed tests run outside coverage, so the gauge reads lower than in older runs. Since
  they run in the `tour` job, their time gauges the tour's runner, not tier1's: tier1's test step
  first runs `scripts/gauge.py`, a few seconds of fixed work (SHA-256 over 1 MiB, 4,000 times) on
  the idle runner, and prints `== tier 1's gauge: 2.41s (…)`, which `ci_times.py` reads from that
  job's log and shows beside the speed phase as tier 1's gauge.

Tier 1's tests and the tour are the two long jobs, and the rest of tier 1 is split so they end
together:

| Job | Runs |
|---|---|
| `tier1` | the runner's gauge (`scripts/gauge.py`); tier 1's tests in parallel, but the speed tests (`MUSIKATA_SPEED=apart`), six workers on the runner's four cores ([`testing.md`](testing.md), "In parallel"), under coverage; then the coverage report ("Coverage"), from its own data rather than handed to a job after it |
| `tour` | the tour (A1.6); then the checks of `scripts/check.sh` (ruff, mypy with its cache kept between runs, the documents, the private names) and the speed tests, alone, one at a time (`MUSIKATA_SPEED=only`; [`testing.md`](testing.md), "Speed tests run alone"), each run whether the step before it passed or not |

Tier 1's container image, which the tour runs in too, is kept between runs:
`MUSIKATA_IMAGE_CACHE` names a folder `scripts/lib-tier1.sh` loads the image from, and saves it to
once built, and both jobs cache that folder under a key of the image's recipe and the pins, so a
runner loads it in seconds instead of building it with apt-get.

## Sync's disk tests on a case-blind disk

Sync's tests of names, apply and transfer on this computer's disk (marked `realdisk`: the probe, the
rename that never replaces, the music folder's edge, the waiting and offered files) run in tier 1 on
Linux, whose disk tells case apart, and again in the `macos-arm64` job, after its build, on the
runner's disk, which sets case aside (APFS) as most Macs' and Windows' do: `scripts/test-realdisk.sh`
with the build's Python, pytest and Hypothesis installed beside it from `packaging/versions.env`,
in a minute or so (the step's limit is 5). A test of what only a case-blind disk shows (a folder
spelled otherwise renamed to the library's spelling in case only, decision 3 of Dec 12; the probe
finding case set aside) runs for real there and is skipped where the tests' temporary folder tells
case apart (`syncsim.case_blind`); one of what only a disk that tells case apart shows (two
spellings, two folders) is skipped on the Mac.

## When a step fails

Each script step tees its output to `build/ci-<job>.log`, and when it fails, `scripts/ci-tail.sh`
posts its last 40 lines as one error annotation, so the reason shows on the pull request's Checks
page and through GitHub's API without opening the run's log. Steps run under `bash -eo pipefail`, so
a script's failure isn't hidden by the `tee`.

## Pins

`scripts/pins-newest.py` lists every input the builds, the tests and CI pin
(`packaging/versions.env`, the build scripts, the workflows' actions), how old each pinned release
is, and the newest release old enough to move to. It fails when a pin is younger than the 14-day
cooldown ([`build-and-release.md`](build-and-release.md), "Pinned inputs"), unless it is named with
`--allow`: an exception the owner made for a security fix that can't wait, which the commit that
pins it records. It uses the network; `GITHUB_TOKEN` raises GitHub's limit.
