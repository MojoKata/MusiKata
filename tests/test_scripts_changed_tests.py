"""The tests a change needs while working (scripts/changed_tests.py, scripts/test-changed.sh;
docs/process/development.md, "While working"): the test files of the areas it touched and those
that name what it touched, or all of them when it touched what every test runs on.

Why: the whole suite is CI's to run; a person or an agent at work runs what their change can break,
in parallel, and a rule of thumb for "what it can break" drifts from person to person, so the areas
the coverage is counted by choose it, the same way each time."""

import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import changed_tests as ct  # noqa: E402

TESTS = {
    "tests/test_library_db.py": "from musikata_core import db\n",
    "tests/test_library_scanner.py": "import fakes\n",
    "tests/test_app_views.py": "the views\n",
    "tests/test_online_http.py": "recorded answers\n",
    "tests/test_scripts_ci_times.py": 'DOC = os.path.join(ROOT, "docs", "process", "ci.md")\n',
    "tests/test_areas.py": "import areas  # noqa\n",
    "tests/test_skip_lists.py": "the lists\n",
    "tests/test_doccheck.py": "the documents\n",
}


def test_a_changed_file_counts_in_its_area():
    assert ct.areas_of("src/musikata_core/db.py") == {"library"}
    assert ct.areas_of("src/musikata/qml/Main.qml") == {"app"}  # its tests drive the QML
    assert ct.areas_of("tests/test_online_http.py") == {"online"}
    assert ct.areas_of("tests/skips/tier1.txt") == {"tooling"}
    assert ct.areas_of("tests/data/online/lrclib/get.json") == {"online"}
    assert ct.areas_of("docs/process/ci.md") == {"docs"} and ct.areas_of("README.md") == {"docs"}
    assert ct.areas_of("scripts/check.sh") == {"scripts"} == ct.areas_of(".github/workflows/ci.yml")
    assert ct.areas_of("packaging/windows/musikata.iss") == {"scripts"}
    assert ct.areas_of("tests/fakes.py") == set() == ct.areas_of("src/musikata_core/schemas/x.json")


def test_a_test_names_a_file_by_its_name_or_a_module_by_its_import():
    assert ct.names("docs/process/ci.md", 'os.path.join("docs", "process", "ci.md")')
    assert not ct.names("docs/process/ci.md", "the ci.mdx of it, or myci.md")
    assert ct.names("tests/fakes.py", "import os\nimport fakes\n")
    assert ct.names("tests/fakes.py", "from fakes import Walker\n")
    assert not ct.names("tests/fakes.py", "import fakesmore\n# the fakes\n")
    assert not ct.names("docs/a.json", "import a\n")  # only a module is imported


def test_a_change_needs_its_areas_tests_and_those_that_name_what_it_touched():
    files, every = ct.select(["src/musikata_core/db.py", "docs/process/ci.md"], TESTS)
    assert every == []
    assert files == [
        "tests/test_doccheck.py",  # docs
        "tests/test_library_db.py",
        "tests/test_library_scanner.py",  # library
        "tests/test_scripts_ci_times.py",  # names ci.md
    ]
    assert ct.select(["tests/fakes.py"], TESTS)[0] == ["tests/test_library_scanner.py"]
    assert ct.select(["scripts/areas.py"], TESTS)[0] == [
        "tests/test_areas.py",  # imports it
        "tests/test_scripts_ci_times.py",  # the scripts' area
    ]
    assert ct.select(["tests/test_misc_new.py"], {"tests/test_misc_new.py": ""})[0] == [
        "tests/test_misc_new.py"  # a test file no area holds yet: itself
    ]
    assert ct.select(["LICENSE"], TESTS) == ([], [])


def test_what_every_test_runs_on_needs_them_all():
    files, every = ct.select(["src/musikata_core/db.py", "tests/conftest.py"], TESTS)
    assert files == sorted(TESTS) and every == ["tests/conftest.py"]
    assert ct.select(["packaging/versions.env"], TESTS)[1] == ["packaging/versions.env"]


class Git:
    def __init__(self, diff, new=""):
        self.diff, self.new, self.calls = diff, new, []

    def __call__(self, args):
        self.calls.append(args)
        return {"merge-base": "abc\n", "diff": self.diff, "ls-files": self.new}[args[0]]


def test_what_changed_is_since_the_merge_base_committed_or_not_and_new_files():
    fake = Git("src/a.py\ndocs/b.md\n", "scripts/c.py\nsrc/a.py\n")
    assert ct.changed_files(fake, "upstream/master") == ["docs/b.md", "scripts/c.py", "src/a.py"]
    assert fake.calls[0] == ["merge-base", "upstream/master", "HEAD"]
    assert fake.calls[1] == ["diff", "--name-only", "abc"]  # against the working tree


def test_it_prints_the_test_files_a_line_each_and_says_when_it_takes_them_all(tmp_path, capsys):
    (tmp_path / "tests").mkdir()
    for name, text in TESTS.items():
        (tmp_path / name).write_text(text)
    assert ct.test_texts(str(tmp_path)) == TESTS
    assert ct.main(["--base", "m"], git=Git("tests/test_online_http.py\n"), root=str(tmp_path)) == 0
    assert capsys.readouterr().out == "tests/test_online_http.py\n"
    ct.main([], git=Git("pyproject.toml\n"), root=str(tmp_path))
    out = capsys.readouterr()
    assert out.out.splitlines() == sorted(TESTS) and "pyproject.toml changed" in out.err


def test_git_is_run_in_the_repository_and_its_output_returned(monkeypatch):
    seen = []

    class Done:
        stdout = "out"

    monkeypatch.setattr(ct.subprocess, "run", lambda cmd, **kw: seen.append((cmd, kw)) or Done())
    assert ct.git(["diff"]) == "out" and seen[0][0] == ["git", "diff"]
    assert seen[0][1]["cwd"] == ct.ROOT


# test-changed.sh: a venv whose python says how it was called, and what changed_tests.py prints
PYTHON = """#!/bin/sh
if [ "$1" = scripts/changed_tests.py ]; then printf '%s' "$CHANGED"; exit 0; fi
echo "$MUSIKATA_SPEED $*"
eval "exit \${PYTEST_EXIT_$MUSIKATA_SPEED:-0}"
"""


@pytest.fixture
def venv(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "python").write_text(PYTHON)
    (tmp_path / "bin" / "python").chmod(0o755)
    return str(tmp_path)


# the run's environment without what the script reads, which tier 1 sets (MUSIKATA_WORKERS)
OWN_ENV = {k: v for k, v in os.environ.items() if k not in ("MUSIKATA_WORKERS", "MUSIKATA_BASE")}


def changed(venv, *args, files="", **env):
    run = subprocess.run(
        ["sh", os.path.join(ROOT, "scripts", "test-changed.sh"), *args],
        capture_output=True,
        text=True,
        env=dict(OWN_ENV, MUSIKATA_VENV=venv, CHANGED=files, **env),
    )
    assert run.returncode == 0, run.stderr
    return run


def test_the_script_runs_what_changed_in_parallel_then_its_speed_tests_alone(venv):
    run = changed(venv, "-x", files="tests/test_a.py\ntests/test_b.py\n")
    parallel, alone = run.stdout.splitlines()
    kept = "-o tmp_path_retention_count=1 tests/test_a.py tests/test_b.py -x"
    assert parallel.split() == (
        f"apart -m pytest -q -p no:cacheprovider -n auto --dist worksteal {kept}".split()
    )
    assert alone.split() == f"only -m pytest -q -p no:cacheprovider -n 0 {kept}".split()
    assert "2 test files" in run.stderr
    assert "-n 3 " in changed(venv, files="tests/test_a.py\n", MUSIKATA_WORKERS="3").stdout


def test_the_script_runs_the_test_files_or_names_given_instead(venv):
    named = changed(venv, "tests/test_c.py", files="tests/test_a.py\n").stdout
    assert named.splitlines()[0].split()[-1] == "tests/test_c.py" and "test_a" not in named
    kept = changed(venv, "-k", "seek", files="tests/test_a.py\n").stdout.splitlines()
    assert all(line.split()[-2:] == ["-k", "seek"] for line in kept)


def test_a_run_with_no_test_of_one_kind_passes_and_a_failure_fails(venv):
    """pytest's 5 (no test collected) when the files chosen hold no speed test, or only them."""
    script = os.path.join(ROOT, "scripts", "test-changed.sh")

    def code(apart, only):
        env = dict(OWN_ENV, MUSIKATA_VENV=venv, CHANGED="tests/test_a.py\n",
                   PYTEST_EXIT_apart=apart, PYTEST_EXIT_only=only)  # fmt: skip
        return subprocess.run(["sh", script], capture_output=True, env=env).returncode

    assert code("0", "5") == 0 and code("5", "0") == 0  # one kind only: it passes
    assert code("5", "5") == 5  # neither run found a test
    assert code("1", "0") == 1 and code("0", "1") == 1 and code("2", "1") == 2


def test_the_script_runs_nothing_when_no_test_covers_what_changed(venv):
    run = changed(venv)
    assert run.stdout == "" and "nothing changed since master that a test covers" in run.stderr
    assert changed(venv, "--help").stdout.startswith("test-changed.sh: the tests of what")
