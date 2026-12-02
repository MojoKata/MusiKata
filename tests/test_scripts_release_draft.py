"""scripts/release-draft.sh, the draft release CI's `release` job makes for a v* tag once its
AppImage is signed (docs/process/release.md, 3): the nine files publish.sh verify checks and the
record's notes, against a stand-in for gh."""

import os
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "scripts", "release-draft.sh")

pytestmark = pytest.mark.skipif(
    not (shutil.which("sh") and shutil.which("sha256sum")), reason="runs release-draft.sh"
)

GH = """#!/bin/sh
# gh, without GitHub: each call logged with its notes file's text; a release is there only with
# FAKE_GH_EXISTS
d=$(dirname "$0")
echo "$*" >> "$d/calls"
case "$1 $2" in
    "release view") [ -n "${FAKE_GH_EXISTS:-}" ] && exit 0; echo "release not found" >&2; exit 1 ;;
    "release create")
        while [ $# -gt 0 ]; do
            [ "$1" = --notes-file ] && cp "$2" "$d/notes"
            shift
        done ;;
esac
"""
RECORD = """# MusiKata 0.9.9

## Notes


What a user sees: a new thing.

- And a list.

## Prepared

- [x] **tier1** passed
"""
NAMES = ["x86_64.AppImage", "setup.exe", "arm64.dmg", "x86_64.dmg"]


def _release(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir()
    for name in NAMES:
        f = f"MusiKata-0.9.9-{name}"
        (folder / f).write_bytes(name.encode())
        sums = subprocess.run(["sha256sum", f], cwd=folder, check=True, capture_output=True)
        (folder / f"{f}.sha256").write_bytes(sums.stdout)
    (folder / "MusiKata-0.9.9-x86_64.AppImage.asc").write_text("-----BEGIN PGP SIGNATURE-----")
    record = tmp_path / "0.9.9.md"
    record.write_text(RECORD)
    return folder, record


def _draft(tmp_path, folder, record, **env):
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir(exist_ok=True)
    gh.write_text(GH)
    gh.chmod(0o755)
    path = f"{gh.parent}{os.pathsep}{os.environ['PATH']}"
    done = subprocess.run(
        ["sh", SCRIPT, "--record", str(record), "0.9.9", str(folder)],
        env={**os.environ, "GITHUB_REPOSITORY": "owner/name", **env, "PATH": path},
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    calls = tmp_path / "bin" / "calls"
    return done, (calls.read_text().splitlines() if calls.exists() else [])


def test_the_draft_holds_the_nine_files_and_the_records_notes(tmp_path):
    folder, record = _release(tmp_path)
    done, calls = _draft(tmp_path, folder, record)
    assert done.returncode == 0, done.stderr
    assert calls[0] == "release view v0.9.9 --repo owner/name"
    made = calls[1].split()
    assert made[:7] == ["release", "create", "v0.9.9", "--repo", "owner/name", "--draft",
                        "--verify-tag"]  # fmt: skip
    assert "--title MusiKata 0.9.9 --notes-file" in calls[1]
    files = sorted(os.path.basename(f) for f in made if f.startswith(str(folder)))
    assert files == sorted(os.listdir(folder)) and len(files) == 9
    notes = (tmp_path / "bin" / "notes").read_text()
    assert notes == "What a user sees: a new thing.\n\n- And a list.\n\n"


def test_it_refuses_a_file_missing_or_extra_or_not_matching_its_sha256(tmp_path):
    folder, record = _release(tmp_path)
    (folder / "MusiKata-0.9.9-x86_64.AppImage.asc").unlink()
    done, calls = _draft(tmp_path, folder, record)
    assert done.returncode == 1 and "a release holds" in done.stderr and calls == []
    (folder / "MusiKata-0.9.9-x86_64.AppImage.asc").write_text("sig")
    (folder / "notes.txt").write_text("extra")
    done, calls = _draft(tmp_path, folder, record)
    assert done.returncode == 1 and "a release holds" in done.stderr and calls == []
    (folder / "notes.txt").unlink()
    (folder / "MusiKata-0.9.9-setup.exe").write_bytes(b"another")
    done, calls = _draft(tmp_path, folder, record)
    assert done.returncode == 1 and "doesn't match its .sha256" in done.stderr and calls == []


def test_it_refuses_without_notes_or_when_the_tag_has_a_release_already(tmp_path):
    folder, record = _release(tmp_path)
    record.write_text("# MusiKata 0.9.9\n\n## Notes\n\n\n## Prepared\n")
    done, calls = _draft(tmp_path, folder, record)
    assert done.returncode == 1 and "has no Notes" in done.stderr and calls == []
    done, calls = _draft(tmp_path, folder, tmp_path / "none.md")
    assert done.returncode == 1 and "the release pull request isn't in this tag" in done.stderr
    record.write_text(RECORD)
    done, calls = _draft(tmp_path, folder, record, FAKE_GH_EXISTS="1")
    assert done.returncode == 1 and "has a release v0.9.9 already" in done.stderr
    assert calls == ["release view v0.9.9 --repo owner/name"]


def test_it_names_the_repository_and_says_how_it_is_used(tmp_path):
    folder, record = _release(tmp_path)
    done, _calls = _draft(tmp_path, folder, record, GITHUB_REPOSITORY="")
    assert done.returncode == 1 and "no repository" in done.stderr
    usage = subprocess.run(["sh", SCRIPT], capture_output=True, text=True)
    assert usage.returncode == 2 and "release-draft.sh [--record FILE] VERSION DIR" in usage.stdout
