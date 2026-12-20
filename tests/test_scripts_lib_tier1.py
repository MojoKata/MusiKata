"""Tier 1's container (scripts/lib-tier1.sh). Its image kept between runs (tier1_image;
docs/process/ci.md, "Time budget"): with MUSIKATA_IMAGE_CACHE set, an image that isn't here is
loaded from the cache's <tag>.tar, and one built is saved there; without it, it is built as it
always was. And the repository's .git it is given (tier1_git), in a clone and in a worktree.

Why: every CI runner built the image with apt-get, about 40 s of a pull request's critical path
twice over (tier1 and the tour); a load from CI's cache takes a few. A cache that is broken or
missing must never fail a run, only cost it the build. And a worktree's .git names the main
repository's, which the container didn't have: the three tests that ask git which files it tracks
failed in every run from one."""

import os
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LIB = os.path.join(ROOT, "scripts", "lib-tier1.sh")
IMG = "musikata-tier1:0123456789ab"
pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="no sh (Windows)")

# docker as the function sees it: each call kept in calls.txt; the image is here while the file
# `image` is; a load of a readable tar makes it here unless BAD_LOAD; a build reads its recipe and
# makes it; a save writes the image's name to -o's file unless BAD_SAVE
DOCKER = r"""#!/bin/sh
echo "$*" >> "$STATE/calls.txt"
case "$1 $2" in
    "image inspect") [ -f "$STATE/image" ] ;;
    "load -q") [ -z "$BAD_LOAD" ] && [ -f "$4" ] && touch "$STATE/image" ;;
    "build --progress=plain") cat > "$STATE/recipe.txt" && touch "$STATE/image" ;;
    "save -o") [ -z "$BAD_SAVE" ] && echo "$4" > "$3" ;;
    *) exit 9 ;;
esac
"""


@pytest.fixture
def docker(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(DOCKER)
    (bin_ / "docker").chmod(0o755)
    return tmp_path


def image(state, cache=None, **env):
    """tier1_image run with the fake docker: (its exit code, the calls' verbs, its stderr)."""
    more = {"STATE": str(state), "PATH": f"{state / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    if cache is not None:
        more["MUSIKATA_IMAGE_CACHE"] = str(cache)
    run = subprocess.run(
        ["sh", "-c", '. "$0" && tier1_image "$1" "$2"', LIB, IMG, "FROM ubuntu"],
        env={**{k: v for k, v in os.environ.items() if k != "MUSIKATA_IMAGE_CACHE"}, **more, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )
    calls = (state / "calls.txt").read_text().splitlines() if (state / "calls.txt").exists() else []
    return run.returncode, [" ".join(c.split()[:2]) for c in calls], run.stderr


def test_an_image_here_is_used_as_it_is(docker):
    (docker / "image").touch()
    assert image(docker, docker / "cache") == (0, ["image inspect"], "")


def test_without_the_cache_the_image_is_built_and_kept_nowhere(docker):
    code, calls, _ = image(docker)
    assert code == 0 and calls == ["image inspect", "build --progress=plain"]
    assert (docker / "recipe.txt").read_text() == "FROM ubuntu\n"


def test_with_the_cache_an_image_built_is_saved_there_under_its_tag(docker):
    code, calls, _ = image(docker, docker / "cache")
    assert code == 0 and calls == ["image inspect", "build --progress=plain", "save -o"]
    assert (docker / "cache" / "0123456789ab.tar").read_text() == IMG + "\n"
    assert not (docker / "cache" / "0123456789ab.tar.part").exists()


def test_with_the_cache_holding_the_tag_the_image_is_loaded_not_built(docker):
    (docker / "cache").mkdir()
    (docker / "cache" / "0123456789ab.tar").write_text(IMG)
    code, calls, _ = image(docker, docker / "cache")
    assert code == 0 and calls == ["image inspect", "load -q", "image inspect"]


def test_a_file_that_doesnt_load_is_built_over_and_saved_again(docker):
    (docker / "cache").mkdir()
    (docker / "cache" / "0123456789ab.tar").write_text("broken")
    code, calls, err = image(docker, docker / "cache", BAD_LOAD="1")
    assert code == 0 and calls == ["image inspect", "load -q", "build --progress=plain", "save -o"]
    assert (
        "didn't load" in err and (docker / "cache" / "0123456789ab.tar").read_text() == IMG + "\n"
    )


def test_a_save_that_fails_is_said_and_the_run_goes_on(docker):
    code, calls, err = image(docker, docker / "cache", BAD_SAVE="1")
    assert code == 0 and calls[-1] == "save -o" and "couldn't save" in err
    assert os.listdir(docker / "cache") == []  # no half-written file left to load next time


# ---------- the repository's .git


def gitdir(checkout):
    """tier1_git's GITDIR for `checkout`."""
    said = '. "$0" && tier1_git "$1" && printf %s "$GITDIR"'
    run = subprocess.run(["sh", "-c", said, LIB, checkout], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    return run.stdout


@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_a_worktree_is_given_the_main_repositorys_git_and_a_clone_its_own(tmp_path):
    main, tree = tmp_path / "main", tmp_path / "another place" / "tree"

    def git(*args):
        who = ["-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(main), *who, *args], check=True, capture_output=True)

    main.mkdir()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "one")
    git("worktree", "add", "-q", str(tree))
    own = os.path.realpath(main / ".git")
    assert os.path.isfile(tree / ".git") and os.path.realpath(gitdir(str(tree))) == own
    assert gitdir(str(main)) == f"{main}/.git"


def test_a_checkout_with_no_git_at_all_is_given_nothing_more(tmp_path):
    assert gitdir(str(tmp_path)) == str(tmp_path)  # itself: a folder there is to mount


@pytest.mark.parametrize("script", ["test-tier1.sh", "test-tour.sh", "test-mutate.sh"])
def test_each_container_that_runs_the_checkout_is_given_its_git_read_only(script):
    with open(os.path.join(ROOT, "scripts", script), encoding="utf-8") as f:
        text = f.read()
    assert 'tier1_git "$HERE"' in text and '-v "$GITDIR:$GITDIR:ro"' in text
