"""scripts/release-dev.sh, the draft pre-release `dev` CI's `dev` job makes on each push to master
once `ci` has passed (docs/process/build-and-release.md, "Dev builds"): the eight files, the old
drafts deleted first, a published `dev` refused, and no tag, against a stand-in for gh; and the
job itself in ci.yml."""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "scripts", "release-dev.sh")

needs_sh = pytest.mark.skipif(
    not (shutil.which("sh") and shutil.which("sha256sum")), reason="runs release-dev.sh"
)

GH = """#!/bin/sh
# gh, without GitHub: each call logged with its notes file's text; the releases named dev are
# FAKE_GH_DEV's lines ("ID DRAFT"), and the list fails with FAKE_GH_FAIL
d=$(dirname "$0")
echo "$*" >> "$d/calls"
case "$1 $2" in
    "api repos/"*) [ -z "${FAKE_GH_FAIL:-}" ] || { echo "HTTP 502" >&2; exit 1; }
        [ -z "${FAKE_GH_DEV:-}" ] || printf '%s\\n' "$FAKE_GH_DEV" ;;
    "release create")
        while [ $# -gt 0 ]; do
            [ "$1" = --notes-file ] && cp "$2" "$d/notes"
            shift
        done ;;
esac
"""
NAMES = ["x86_64.AppImage", "setup.exe", "arm64.dmg", "x86_64.dmg"]
SHA = "0123456789abcdef0123456789abcdef01234567"
LIST = (
    "api repos/owner/name/releases --paginate --jq "
    '.[] | select(.tag_name == "dev") | "\\(.id) \\(.draft)"'
)


def _builds(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir(parents=True)
    for name in NAMES:
        f = f"MusiKata-0.1.0.dev0-{name}"
        (folder / f).write_bytes(name.encode())
        sums = subprocess.run(["sha256sum", f], cwd=folder, check=True, capture_output=True)
        (folder / f"{f}.sha256").write_bytes(sums.stdout)
    return folder


def _dev(tmp_path, folder, commit=SHA, **env):
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir(exist_ok=True)
    gh.write_text(GH)
    gh.chmod(0o755)
    calls = tmp_path / "bin" / "calls"
    calls.unlink(missing_ok=True)
    path = f"{gh.parent}{os.pathsep}{os.environ['PATH']}"
    done = subprocess.run(
        ["sh", SCRIPT, "0.1.0.dev0", commit, str(folder)],
        env={**os.environ, "GITHUB_REPOSITORY": "owner/name", **env, "PATH": path},
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    return done, (calls.read_text().splitlines() if calls.exists() else [])


@needs_sh
def test_the_dev_draft_holds_the_eight_builds_at_the_commit_and_makes_no_tag(tmp_path):
    folder = _builds(tmp_path)
    done, calls = _dev(tmp_path, folder)
    assert done.returncode == 0, done.stderr
    assert calls[0] == LIST and len(calls) == 2
    made = calls[1].split()
    assert made[:9] == ["release", "create", "dev", "--repo", "owner/name", "--draft",
                        "--prerelease", "--target", SHA]  # fmt: skip
    assert "--title Dev build 0123456 (unsigned) --notes-file" in calls[1]
    assert "--verify-tag" not in made and not any(m.startswith("v0") for m in made)
    files = sorted(os.path.basename(f) for f in made if f.startswith(str(folder)))
    assert files == sorted(os.listdir(folder)) and len(files) == 8


@needs_sh
def test_every_old_dev_draft_is_deleted_before_the_new_one_is_made(tmp_path):
    folder = _builds(tmp_path)
    done, calls = _dev(tmp_path, folder, FAKE_GH_DEV="11 true\n12 true")
    assert done.returncode == 0, done.stderr
    assert calls[:3] == [LIST, "api -X DELETE repos/owner/name/releases/11",
                         "api -X DELETE repos/owner/name/releases/12"]  # fmt: skip
    assert calls[3].startswith("release create dev ") and len(calls) == 4


@needs_sh
def test_a_published_dev_release_is_refused_and_nothing_is_touched(tmp_path):
    folder = _builds(tmp_path)
    done, calls = _dev(tmp_path, folder, FAKE_GH_DEV="11 true\n12 false")
    assert done.returncode == 1 and "has a published release dev" in done.stderr
    assert "nothing was changed" in done.stderr and calls == [LIST]
    done, calls = _dev(tmp_path, folder, FAKE_GH_FAIL="1")
    assert done.returncode == 1 and "couldn't be read" in done.stderr and calls == [LIST]


@needs_sh
def test_the_notes_name_the_commit_and_say_how_to_start_each_unsigned_build(tmp_path):
    folder = _builds(tmp_path)
    done, _calls = _dev(tmp_path, folder)
    assert done.returncode == 0, done.stderr
    notes = (tmp_path / "bin" / "notes").read_text()
    assert f"[`0123456`](https://github.com/owner/name/commit/{SHA})" in notes
    assert "Unsigned, and never published" in notes and "write access" in notes
    assert "update check never offers it" in notes and "90 days" in notes
    rows = {line.split(" | ")[0].lstrip("| "): line for line in notes.splitlines()
            if line.startswith("| ") and "`MusiKata-" in line}  # fmt: skip
    assert sorted(rows) == ["Linux", "Windows", "macOS, Apple silicon", "macOS, Intel"]
    assert "`chmod +x`" in rows["Linux"]
    assert "**More info** › **Run anyway**" in rows["Windows"]
    assert all("Privacy & Security › **Open Anyway**" in rows[m] for m in rows if "macOS" in m)
    assert "`.sha256` is beside it" in notes


@needs_sh
def test_it_refuses_a_file_missing_or_extra_or_not_matching_its_sha256(tmp_path):
    folder = _builds(tmp_path)
    (folder / "MusiKata-0.1.0.dev0-x86_64.AppImage.asc").write_text("sig")
    done, calls = _dev(tmp_path, folder)
    assert done.returncode == 1 and "the dev builds are" in done.stderr and calls == []
    (folder / "MusiKata-0.1.0.dev0-x86_64.AppImage.asc").unlink()
    (folder / "MusiKata-0.1.0.dev0-arm64.dmg.sha256").unlink()
    done, calls = _dev(tmp_path, folder)
    assert done.returncode == 1 and "the dev builds are" in done.stderr and calls == []
    folder = _builds(tmp_path / "again")
    (folder / "MusiKata-0.1.0.dev0-setup.exe").write_bytes(b"another")
    done, calls = _dev(tmp_path / "again", folder)
    assert done.returncode == 1 and "doesn't match its .sha256" in done.stderr and calls == []


@needs_sh
def test_it_names_the_repository_and_the_commit_and_says_how_it_is_used(tmp_path):
    folder = _builds(tmp_path)
    done, calls = _dev(tmp_path, folder, GITHUB_REPOSITORY="")
    assert done.returncode == 1 and "no repository" in done.stderr and calls == []
    for commit in ("0123456", SHA.upper(), "master"):
        done, calls = _dev(tmp_path, folder, commit=commit)
        assert done.returncode == 1 and "isn't a commit's full SHA" in done.stderr and calls == []
    usage = subprocess.run(["sh", SCRIPT], capture_output=True, text=True)
    assert usage.returncode == 2 and "release-dev.sh VERSION COMMIT DIR" in usage.stdout


def test_ci_makes_the_dev_draft_only_on_a_push_to_master_once_everything_passed():
    """ci.yml's `dev` job: master's pushes alone, never a fork's, after `ci`, writing contents and
    nothing more, from the four builds' artifacts."""
    with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
        text = f.read()
    jobs = text[text.index("\njobs:\n") :]
    parts = re.split(r"^  ([a-z0-9_-]+):\n", jobs, flags=re.M)
    dev = dict(zip(parts[1::2], parts[2::2], strict=True))["dev"]
    assert (
        "if: github.event_name == 'push' && github.ref == 'refs/heads/master'"
        " && !github.event.repository.fork\n" in dev
    )
    assert "needs: [ci]\n" in dev and re.search(r"timeout-minutes: \d+\n", dev)
    assert "permissions:\n      contents: write\n    steps:" in dev
    assert "secrets." not in dev and "environment:" not in dev
    downloaded = re.findall(r"name: ([a-z0-9_-]+)\n\s+path: build/release", dev)
    assert sorted(downloaded) == sorted(["appimage", "windows", "macos-arm64", "macos-x86_64"])
    assert 'sh scripts/release-dev.sh "$v" "$GITHUB_SHA" build/release' in dev
