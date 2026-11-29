"""A file's audio fingerprint (A7.3, R16.6), made by Chromaprint's `fpcalc` from the file's first
120 seconds, for AcoustID's lookup: the fingerprint and the file's length, which are all Identify by
sound sends (R16.1).

- `located`: where fpcalc is. A build carries it beside MusiKata's packages (the AppImage's
  `usr/lib/musikata`, PyInstaller's `_internal` or the macOS bundle's `Contents/Frameworks`: the
  folder `musikata_core` is in, A6.1); in development it is the copy `scripts/python-standalone.sh`
  puts in the checkout's `build/fpcalc/`, else the one on the PATH.
- `command` and `parse`: what fpcalc is asked (`-json`, the first SECONDS) and what it says, in the
  shapes it says it: `{"duration": 233.45, "fingerprint": "AQAD…"}`, the duration a whole number or
  a fraction, its older `DURATION=` and `FINGERPRINT=` lines, a fingerprint empty (a file too short
  or silent to fingerprint), its `ERROR:` lines on stderr.
- `run_process`: the thin edge that runs it, off the GUI thread (on Identify by sound's own thread):
  at most TIMEOUT seconds, ended at once by a Cancel, with no console window on Windows.
- `made`: the fingerprint of one file, or why there is none, in plain words; a missing fpcalc, one
  that fails, a timeout and a file it can't read are each a plain failure, never an exception."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from musikata_core.online import http

log = logging.getLogger(__name__)

SECONDS = 120  # A7.3: fpcalc reads the first 120 seconds of a file
TIMEOUT = 60.0  # seconds fpcalc may take over one file before it is stopped
POLL = 0.05  # seconds between looks at a Cancel while fpcalc runs
MISSING = "Identify by sound needs Chromaprint's fpcalc, which this MusiKata can't find"


def program(platform: str = sys.platform) -> str:
    """fpcalc's file name on `platform` (a sys.platform)."""
    return "fpcalc.exe" if platform == "win32" else "fpcalc"


def packages_folder() -> str:
    """The folder MusiKata's packages are in: the one `musikata_core` is in."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def located(
    packages: str,
    platform: str = sys.platform,
    which: Callable[[str], str | None] = shutil.which,
    is_file: Callable[[str], bool] = os.path.isfile,
) -> str | None:
    """Where fpcalc is, or None: beside the packages in `packages` (a build's), else in the
    checkout's `build/fpcalc/` (development's and tier 1's), else on the PATH (`which`)."""
    name = program(platform)
    for path in (
        os.path.join(packages, name),
        os.path.join(os.path.dirname(packages), "build", "fpcalc", name),
    ):
        if is_file(path):
            return path
    return which(name)


def find() -> str | None:
    """Where this MusiKata's fpcalc is (`located`), or None."""
    return located(packages_folder())


def command(fpcalc: str, path: str) -> list[str]:
    """What fpcalc is asked for one file: its fingerprint of the first SECONDS, as JSON."""
    return [fpcalc, "-json", "-length", str(SECONDS), path]


@dataclass(frozen=True)
class Fingerprint:
    """A file's fingerprint as fpcalc gives it (Chromaprint's compressed, base64 form) and the
    file's length in seconds."""

    fingerprint: str
    length: float


@dataclass(frozen=True)
class Made:
    """One file's fingerprint (`value`), or why there is none (`why`, in plain words), or that it
    was cancelled."""

    value: Fingerprint | None = None
    why: str = ""
    cancelled: bool = False


def parse(out: bytes) -> Fingerprint:
    """fpcalc's answer for one file: `-json`'s object, or the older `KEY=value` lines; Unreadable
    when it holds no fingerprint, or no length."""
    text = out.decode("utf-8", "replace").strip()
    found: dict[str, object] = {}
    if text.startswith("{"):
        try:
            value = json.loads(text)
        except ValueError, RecursionError:
            raise http.Unreadable("fpcalc's answer isn't JSON") from None
        found = value if isinstance(value, dict) else {}
    else:
        for line in text.splitlines():
            key, sep, value_ = line.partition("=")
            if sep:
                found[key.strip().lower()] = value_.strip()
    fingerprint = http.text(found, "fingerprint")
    length = http.number(found, "duration")
    if not fingerprint:
        raise http.Unreadable("fpcalc gave no fingerprint: too short or silent to fingerprint")
    if length is None or length <= 0:
        raise http.Unreadable("fpcalc gave no length")
    return Fingerprint(fingerprint, length)


def error_of(err: bytes, status: int) -> str:
    """What fpcalc said went wrong: its last `ERROR:` line, else its status."""
    lines = [ln.strip() for ln in err.decode("utf-8", "replace").splitlines() if ln.strip()]
    said = [ln.partition(":")[2].strip() for ln in lines if ln.upper().startswith("ERROR")]
    if said and said[-1]:
        return said[-1]
    return f"fpcalc ended with {status}"


@dataclass(frozen=True)
class Ran:
    """How a program ran: its status and what it wrote; `cancelled` or `timed_out` when it was
    stopped."""

    status: int = 0
    out: bytes = b""
    err: bytes = b""
    cancelled: bool = False
    timed_out: bool = False


Runner = Callable[[Sequence[str], float, http.Cancel], Ran]


def run_process(
    args: Sequence[str],
    timeout: float,
    cancel: http.Cancel,
    clock: Callable[[], float] = time.monotonic,
) -> Ran:
    """Runs `args` to its end, or stops it at `timeout` seconds or as soon as `cancel` is set.
    Raises OSError when it can't be started."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    child = subprocess.Popen(
        list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=flags,
    )  # fmt: skip
    end = clock() + timeout
    while True:
        try:
            out, err = child.communicate(timeout=POLL)
            return Ran(child.returncode, out, err)
        except subprocess.TimeoutExpired:
            stopped = cancel.is_set()
            if stopped or clock() >= end:
                child.kill()
                child.communicate()
                return Ran(-1, cancelled=stopped, timed_out=not stopped)


def made(
    path: str,
    fpcalc: str | None,
    run: Runner = run_process,
    cancel: http.Cancel | None = None,
    timeout: float = TIMEOUT,
) -> Made:
    """The fingerprint of the file at `path` by `fpcalc` (None: there is none, MISSING), or why
    there is none: fpcalc couldn't start, failed, took over `timeout` seconds, or gave nothing."""
    if fpcalc is None:
        return Made(why=MISSING)
    name = os.path.basename(path)
    try:
        ran = run(command(fpcalc, path), timeout, cancel or http.Cancel())
    except OSError as e:
        log.warning("fpcalc (%s) couldn't start for %s: %s", fpcalc, path, e)
        return Made(why=f"fpcalc couldn't start: {e.strerror or e}")
    if ran.cancelled:
        return Made(cancelled=True)
    if ran.timed_out:
        log.warning("fpcalc took over %g s on %s; stopped", timeout, path)
        return Made(why=f"fpcalc took over {timeout:g} seconds on {name}")
    if ran.status != 0:
        why = error_of(ran.err, ran.status)
        log.warning("fpcalc couldn't fingerprint %s: %s", path, why)
        return Made(why=f"fpcalc couldn't read it: {why}")
    try:
        return Made(parse(ran.out))
    except http.Unreadable as e:
        log.warning("fpcalc's answer for %s: %s", path, e)
        return Made(why=str(e))
