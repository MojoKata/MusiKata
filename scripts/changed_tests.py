"""The test files a change needs (docs/process/development.md, "While working"): those of each
area it touched (scripts/areas.py), and those that name a file it touched; every test file when it
touched what every test runs on. scripts/test-changed.sh runs them.

    changed_tests.py [--base REF]     the test files for what changed since REF's merge base with
                                      HEAD (master), committed or not, a line each

A changed file counts:
  - in its area: a module or script by scripts/areas.py, a QML file in `app` (its tests drive the
    QML against the app's models), a test file in its own, a document in `docs`, a shell script, a
    workflow or a packaging file in `scripts`, a skip list in `tooling`, a recorded answer in
    `online`;
  - in every test file that names it: by its file name ("ci.md", "plays.v1.schema.json"), or a
    module by its import (`import fakes`), as a test reads it;
  - in all of them, when it is what every test runs on: EVERYTHING."""

from __future__ import annotations

import argparse
import fnmatch
import glob
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable

import areas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# what every test runs on: pytest's settings and hooks, and the pins the tests run on
EVERYTHING = ("tests/conftest.py", "pyproject.toml", "packaging/versions.env")
# files no area's code holds, by where they are: the area whose tests cover them
PLACES = (
    ("src/musikata/qml/*", "app"),
    ("tests/skips/*", "tooling"),
    ("tests/data/online/*", "online"),
    ("docs/*", "docs"),
    ("*.md", "docs"),
    ("scripts/*", "scripts"),
    (".github/*", "scripts"),
    ("packaging/*", "scripts"),
)


def areas_of(rel: str) -> set[str]:
    """The areas a changed file counts in (none, for a file only its naming tests cover)."""
    if rel.startswith("tests/test_") and areas.area_of_test(rel):
        return {areas.area_of_test(rel)}
    code = areas.area_of_code(rel)
    if code and code != "qml":
        return {code}
    for pattern, area in PLACES:  # the first place that holds it
        if fnmatch.fnmatchcase(rel, pattern):
            return {area}
    return set()


def names(rel: str, text: str) -> bool:
    """Whether a test's text names the file rel: its file name, or a module's import."""
    base = os.path.basename(rel)
    if re.search(rf"(?<![\w.-]){re.escape(base)}(?![\w-])", text):
        return True
    stem, ext = os.path.splitext(base)
    return ext == ".py" and bool(re.search(rf"^\s*(import|from) {re.escape(stem)}\b", text, re.M))


def select(changed: Iterable[str], tests: dict[str, str]) -> tuple[list[str], list[str]]:
    """The test files a change needs, of `tests` ({test file: its text}), and the changed files
    that need them all (EVERYTHING's)."""
    every = sorted(r for r in changed if r in EVERYTHING)
    if every:
        return sorted(tests), every
    out: set[str] = set()
    for rel in changed:
        for area in areas_of(rel):
            out |= {t for t in tests if areas.area_of_test(t) == area}
        out |= {t for t, text in tests.items() if t != rel and names(rel, text)}
        if rel in tests:
            out.add(rel)  # a test file, even one no area holds yet
    return sorted(out), []


Git = Callable[[list[str]], str]


def git(args: list[str]) -> str:
    """`git` with `args` in the repository, its output."""
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def changed_files(git: Git, base: str) -> list[str]:
    """What changed since base's merge base with HEAD: committed, staged, not yet staged, and new
    files git would add."""
    since = git(["merge-base", base, "HEAD"]).strip()
    diff = git(["diff", "--name-only", since]).splitlines()
    new = git(["ls-files", "--others", "--exclude-standard"]).splitlines()
    return sorted({f for f in diff + new if f})


def test_texts(root: str = ROOT) -> dict[str, str]:
    """{tests/test_*.py: its text}, of the files there now."""
    out = {}
    for path in sorted(glob.glob(os.path.join(root, "tests", "test_*.py"))):
        with open(path, encoding="utf-8") as f:
            out[os.path.relpath(path, root).replace(os.sep, "/")] = f.read()
    return out


def main(argv: list[str] | None = None, git: Git = git, root: str = ROOT) -> int:
    p = argparse.ArgumentParser(prog="changed_tests.py", description=__doc__.split("\n\n")[0])
    p.add_argument("--base", default="master", help="the branch the change is from (master)")
    a = p.parse_args(argv)
    changed = changed_files(git, a.base)
    files, every = select(changed, test_texts(root))
    if every:
        print(f"changed_tests: {', '.join(every)} changed: every test file", file=sys.stderr)
    for f in files:
        print(f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
