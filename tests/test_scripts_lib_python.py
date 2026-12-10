"""scripts/lib-python.sh's sha256_ok, which checks each fpcalc a build fetches (fetch_fpcalc, A7.3)
against its pin in packaging/versions.env: by GNU's sha256sum, else by shasum, run here with
stand-ins for each on the PATH.

Why: macOS has a sha256sum of its own that fails GNU's check form whatever the file, so both macOS
builds of #118 stopped at "isn't the file packaging/versions.env pins" on Chromaprint's own fpcalc,
whose pin was right; a check that passed a file that isn't its pin would carry what nobody chose
into every build."""

import hashlib
import os
import subprocess

from waits import PROCESS_S

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "scripts", "lib-python.sh")
GNU = "/usr/bin/sha256sum"
# macOS's sha256sum, to GNU's check form: no, whatever the file
NO = "#!/bin/sh\ncat >/dev/null\nexit 1\n"
# shasum -a 256 -c -s, as GNU's sha256sum checks it here
SHASUM = f'#!/bin/sh\n[ "$*" = "-a 256 -c -s" ] || exit 2\nexec {GNU} -c --quiet\n'


def ok(tmp_path, tools, pin, name="fpcalc.tar.gz"):
    """sha256_ok's answer for `pin` and the file `name`, with only `tools` (a name and its script,
    or GNU's sha256sum itself) on the PATH."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for tool, script in tools.items():
        if script == GNU:
            os.symlink(GNU, bin_ / tool)
        else:
            (bin_ / tool).write_text(script)
            (bin_ / tool).chmod(0o755)
    env = {"PATH": str(bin_)}
    run = subprocess.run(
        ["/bin/sh", "-c", f'. "{LIB}" && sha256_ok "$0" "$1"', pin, str(tmp_path / name)],
        env=env, timeout=PROCESS_S,
    )  # fmt: skip
    return run.returncode == 0


def archive(tmp_path):
    """A file standing for a downloaded fpcalc, and its SHA-256."""
    data = b"Chromaprint's fpcalc, as its release gives it"
    (tmp_path / "fpcalc.tar.gz").write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def test_gnus_sha256sum_passes_the_pinned_file_and_no_other(tmp_path):
    pin = archive(tmp_path)
    assert ok(tmp_path, {"sha256sum": GNU}, pin)
    assert not ok(tmp_path, {}, "0" * 64)  # the same tools, another pin
    assert not ok(tmp_path, {}, pin, name="missing.tar.gz")


def test_where_sha256sum_fails_gnus_form_shasum_is_asked(tmp_path):
    """macOS: its own sha256sum says no to the pinned file; shasum says yes."""
    pin = archive(tmp_path)
    assert ok(tmp_path, {"sha256sum": NO, "shasum": SHASUM}, pin)
    assert not ok(tmp_path, {}, "0" * 64)


def test_with_only_shasum_it_checks_and_with_neither_nothing_passes(tmp_path):
    pin = archive(tmp_path)
    assert ok(tmp_path, {"shasum": SHASUM}, pin)
    assert not ok(tmp_path, {}, "0" * 64)
    (tmp_path / "bin" / "shasum").unlink()
    assert not ok(tmp_path, {}, pin)
