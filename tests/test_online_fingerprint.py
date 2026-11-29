"""A file's fingerprint (src/musikata_core/online/fingerprint.py; A7.3, R16.6): where Chromaprint's
fpcalc is found, what it is asked, what it says in the shapes it says it (testing.md, "Shapes"),
and each way it fails becoming a plain failure; the process it runs in stopped by a timeout or a
Cancel; and the real fpcalc, the one the AppImage carries (scripts/python-standalone.sh puts it in
build/fpcalc/), fingerprinting a generated tone.

fpcalc's answers here are its own shapes: `-json`'s `{"duration": 20.00, "fingerprint": "AQAD…"}`
(Chromaprint 1.6's fpcalc.cpp, `PrintResult`), its plain `DURATION=`/`FINGERPRINT=` lines, and its
`ERROR: …` lines on stderr with status 1.

Why: Identify by sound (R16.6) sends what this reads; a fingerprint misread, a hung fpcalc or a
missing one must say so plainly, never hang the dialog or send something wrong."""

import json
import os
import sys

import pytest

from musikata_core.online import fingerprint, http

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

GOOD = json.dumps({"duration": 233.45, "fingerprint": "AQADtEmUaEkS"}).encode()


def ran(status=0, out=b"", err=b"", **kw):
    return lambda args, timeout, cancel: fingerprint.Ran(status, out, err, **kw)


def test_fpcalc_is_asked_for_the_first_120_seconds_as_json():
    assert fingerprint.command("/opt/fpcalc", "/m/a b.flac") == [
        "/opt/fpcalc", "-json", "-length", "120", "/m/a b.flac",
    ]  # fmt: skip
    assert fingerprint.program("win32") == "fpcalc.exe" and fingerprint.program("linux") == "fpcalc"


def test_fpcalc_is_found_beside_the_packages_then_in_build_then_on_the_path(tmp_path):
    src = tmp_path / "src"
    found = set()

    def located(platform="linux", which=lambda n: None):
        return fingerprint.located(str(src), platform, which, lambda p: p in found)

    assert located() is None
    assert located(which=lambda n: f"/usr/bin/{n}") == "/usr/bin/fpcalc"
    dev = str(tmp_path / "build" / "fpcalc" / "fpcalc")
    found.add(dev)
    assert located(which=lambda n: "/usr/bin/fpcalc") == dev  # the checkout's, before the PATH's
    beside = str(src / "fpcalc")
    found.add(beside)
    assert located() == beside  # a build's, first
    found.add(str(src / "fpcalc.exe"))
    assert located("win32") == str(src / "fpcalc.exe")


def test_the_packages_folder_is_the_one_musikata_core_is_in():
    import musikata_core

    assert fingerprint.packages_folder() == os.path.dirname(
        os.path.dirname(os.path.abspath(musikata_core.__file__))
    )


@pytest.mark.parametrize(
    "out, expected",
    [
        (GOOD, ("AQADtEmUaEkS", 233.45)),
        (b'{"fingerprint": "AQAD", "duration": 200}', ("AQAD", 200.0)),  # another order, whole
        (b'{"duration": "61.5", "fingerprint": "AQAD", "extra": 1}\n', ("AQAD", 61.5)),  # text
        (b"DURATION=233\nFINGERPRINT=AQADtE\n", ("AQADtE", 233.0)),  # the plain lines
        (b"FILE=/m/a.flac\r\nDURATION=12\r\nFINGERPRINT=AQ==\r\n", ("AQ==", 12.0)),  # CRLF
    ],
)
def test_fpcalcs_answer_is_read_in_its_shapes(out, expected):
    got = fingerprint.parse(out)
    assert (got.fingerprint, got.length) == expected


@pytest.mark.parametrize(
    "out",
    [
        b'{"duration": 2.0, "fingerprint": ""}',  # too short, or silent
        b'{"duration": 2.0}',
        b'{"fingerprint": "AQAD"}',
        b'{"duration": 0, "fingerprint": "AQAD"}',
        b'{"duration": null, "fingerprint": "AQAD"}',
        b'{"duration": true, "fingerprint": "AQAD"}',
        b'{"duration": 2.0, "fingerprint": []}',
        b"[1, 2]",
        b"{not json",
        b'{"a": ' + b"[" * 100_000,  # nested too deep
        b"",
        b"\xff\xfe",
    ],
)
def test_an_answer_with_no_fingerprint_or_length_is_unreadable(out):
    with pytest.raises(http.Unreadable):
        fingerprint.parse(out)


def test_what_went_wrong_is_fpcalcs_last_error_line_else_its_status():
    err = b"[mp3 @ 0x1] Estimating duration\nERROR: Could not open the input file (No such file)\n"
    assert fingerprint.error_of(err, 1) == "Could not open the input file (No such file)"
    assert fingerprint.error_of(b"error: first\nERROR: last\n", 2) == "last"
    assert fingerprint.error_of(b"something else\n", 2) == "fpcalc ended with 2"
    assert fingerprint.error_of(b"ERROR:\n", 3) == "fpcalc ended with 3"


def test_a_file_is_fingerprinted_or_says_why_not_in_plain_words(caplog):
    made = fingerprint.made("/m/a.flac", "/opt/fpcalc", ran(out=GOOD))
    assert made.value == fingerprint.Fingerprint("AQADtEmUaEkS", 233.45) and made.why == ""
    assert fingerprint.made("/m/a.flac", None, ran(out=GOOD)).why == fingerprint.MISSING
    failed = fingerprint.made("/m/a.flac", "/opt/fpcalc", ran(1, err=b"ERROR: Empty file\n"))
    assert failed.value is None and failed.why == "fpcalc couldn't read it: Empty file"
    late = fingerprint.made("/m/a.flac", "/opt/fpcalc", ran(-1, timed_out=True), timeout=5)
    assert late.why == "fpcalc took over 5 seconds on a.flac"
    stopped = fingerprint.made("/m/a.flac", "/opt/fpcalc", ran(-1, cancelled=True))
    assert stopped.cancelled and stopped.value is None and stopped.why == ""
    empty = fingerprint.made("/m/a.flac", "/opt/fpcalc", ran(out=b'{"duration": 1}'))
    assert empty.why.startswith("fpcalc gave no fingerprint")

    def refused(args, timeout, cancel):
        raise PermissionError(13, "Permission denied")

    assert fingerprint.made("/m/a.flac", "/opt/fpcalc", refused).why == (
        "fpcalc couldn't start: Permission denied"
    )
    assert "couldn't fingerprint /m/a.flac" in caplog.text


def test_fpcalc_is_given_the_files_path_the_timeout_and_the_cancel():
    seen = []
    cancel = http.Cancel()

    def run(args, timeout, given):
        seen.append((args, timeout, given))
        return fingerprint.Ran(0, GOOD)

    fingerprint.made("/m/a.flac", "/opt/fpcalc", run, cancel, timeout=7)
    assert seen == [(fingerprint.command("/opt/fpcalc", "/m/a.flac"), 7, cancel)]


@pytest.mark.slow
def test_the_process_runs_to_its_end_and_gives_what_it_wrote():
    script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    got = fingerprint.run_process([sys.executable, "-c", script], 30, http.Cancel())
    assert (got.status, got.out.strip(), got.err.strip()) == (3, b"out", b"err")
    assert not got.cancelled and not got.timed_out


@pytest.mark.slow
def test_a_process_past_its_time_or_cancelled_is_stopped_at_once():
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    times = iter([0.0, 100.0, 100.0, 100.0])
    late = fingerprint.run_process(sleeper, 5, http.Cancel(), clock=lambda: next(times))
    assert late.timed_out and not late.cancelled
    cancel = http.Cancel()
    cancel.set()
    stopped = fingerprint.run_process(sleeper, 60, cancel)
    assert stopped.cancelled and not stopped.timed_out
    with pytest.raises(OSError):
        fingerprint.run_process(["/no/such/fpcalc"], 5, http.Cancel())


@pytest.mark.slow
def test_the_real_fpcalc_fingerprints_a_tone(tmp_path):
    """The fpcalc the AppImage carries (FPCALC_LINUX_URL), in build/fpcalc/ (tier 1's)."""
    fpcalc = fingerprint.find()
    if fpcalc is None:
        pytest.skip("no fpcalc: scripts/python-standalone.sh puts it in build/fpcalc/")
    path = str(tmp_path / "tone.flac")
    demo.encode(path, "flac", 20.0, 440)
    made = fingerprint.made(path, fpcalc)
    assert made.why == "" and made.value is not None
    assert made.value.fingerprint.startswith("AQA") and abs(made.value.length - 20.0) < 0.5
    broken = tmp_path / "broken.flac"
    broken.write_bytes(b"fLaC not really")
    failed = fingerprint.made(str(broken), fpcalc)
    assert failed.value is None and failed.why.startswith("fpcalc")
