"""The App log (R14) in the running app: where it is written, how each line reads, and ⋮ › Show app
log.

- **Logging stays Python's.** Each module logs through `logging.getLogger(__name__)`; `start` only
  gives the root logger its level and its two handlers, stderr's and the file's, each writing
  R14.5's line (`LineFormatter`). The level is INFO, DEBUG with `MUSIKATA_DEBUG=1`.
- **The files** (R14.3): `musikata.log` in the log folder of R1.5 (`roots.logs_dir`), made when it
  isn't there; at 2 MB it becomes `musikata.log.1`, over the one there, and a new `musikata.log`
  starts (a rotating handler keeping one). `MUSIKATA_DATA` moves it beside the indexes, as it
  moves them, so a test or the tour never writes the real one. A folder that can't be written
  leaves the log on stderr, which says so, and MusiKata starts all the same.
- **Threads.** A line logged from any thread is written whole: each handler takes its own lock,
  Python's, and neither calls into Qt, so a line logged while Qt holds one of its locks waits on
  nothing Qt holds (docs/process/coding.md, "Threads and processes"). Qt's own messages are left to
  stderr: a Qt message handler in Python would take the GIL inside Qt, under its locks.
- **Show app log** (R14.4): the log file selected in the system's file manager, as Show in folder
  shows a song (`attention.reveal_command`: Explorer's `/select,` on Windows, Finder's `open -R`
  on macOS, FileManager1's `ShowItems` over D-Bus on Linux), off the GUI thread; where that can't
  be done (no file yet, no D-Bus, no file manager answering it) its folder is opened instead."""

from __future__ import annotations

import faulthandler
import logging
import os
import shutil
import sys
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from types import TracebackType
from typing import TextIO

from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import roots

from .attention import open_in_file_manager, reveal_command, run_file_manager

log = logging.getLogger(__name__)

LOG_NAME = "musikata.log"  # R14.3; the one before it is LOG_NAME + ".1"
MAX_BYTES = 2 * 1024 * 1024  # R14.3: each file at most 2 MB


def debug_on(env: Mapping[str, str]) -> bool:
    """Whether DEBUG lines are logged (R14.5): MUSIKATA_DEBUG set, and not to 0."""
    return env.get("MUSIKATA_DEBUG", "") not in ("", "0")


def level_word(levelno: int) -> str:
    """A level as R14.5 writes it: INFO, WARN or ERROR (Python's WARNING as WARN, CRITICAL as
    ERROR), and DEBUG below INFO."""
    if levelno >= logging.ERROR:
        return "ERROR"
    if levelno >= logging.WARNING:
        return "WARN"
    if levelno >= logging.INFO:
        return "INFO"
    return "DEBUG"


class LineFormatter(logging.Formatter):
    """R14.5's line: the local time to the millisecond, the level (`level_word`), the logger's
    name and the message, a traceback on the lines after it."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(level_word)s %(name)s: %(message)s")

    def formatTime(  # noqa: N802  (logging's name)
        self, record: logging.LogRecord, datefmt: str | None = None
    ) -> str:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created))
        return f"{when}.{int(record.msecs):03d}"

    def format(self, record: logging.LogRecord) -> str:
        record.__dict__["level_word"] = level_word(record.levelno)
        return super().format(record)


def file_of(env: Mapping[str, str], platform: str = sys.platform) -> str:
    """The App log's file (R14.3) in the log folder of R1.5."""
    return os.path.join(roots.logs_dir(env, platform), LOG_NAME)


@dataclass(frozen=True)
class Started:
    """The log as `start` set it up: its file, None when it couldn't be written (stderr only),
    and the handlers it gave the logger."""

    file: str | None
    handlers: tuple[logging.Handler, ...]


def start(
    env: Mapping[str, str],
    logger: logging.Logger | None = None,
    stream: TextIO | None = None,
    platform: str = sys.platform,
) -> Started:
    """Sets up the log on `logger` (the root logger, unless given): its level (`debug_on`), and
    R14.5's lines to `stream` (stderr, unless given) and to the file of R14.3, its folder made
    first. When the file can't be written, the lines go to `stream` alone, and it says so."""
    logger = logger if logger is not None else logging.getLogger()
    logger.setLevel(logging.DEBUG if debug_on(env) else logging.INFO)
    line = LineFormatter()
    err = logging.StreamHandler(stream if stream is not None else sys.stderr)
    err.setFormatter(line)
    logger.addHandler(err)
    path = file_of(env, platform)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        file = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=1, encoding="utf-8")
    except OSError as e:
        err.handle(
            log.makeRecord(
                log.name,
                logging.WARNING,
                __file__,
                0,
                "the app log can't be written in %s: %s; it is on stderr only",
                (os.path.dirname(path), e),
                None,
            )  # fmt: skip
        )
        return Started(None, (err,))
    file.setFormatter(line)
    logger.addHandler(file)
    return Started(path, (err, file))


def stop(started: Started, logger: logging.Logger | None = None) -> None:
    """Takes `start`'s handlers off `logger` again and closes them."""
    logger = logger if logger is not None else logging.getLogger()
    for handler in started.handlers:
        logger.removeHandler(handler)
        handler.close()


def started_text(version: str, system: str, python: str, qt: str) -> str:
    """The line a run starts with (R14.1): MusiKata's version and the platform's."""
    return f"MusiKata {version} started on {system} (Python {python}, Qt {qt})"


def stopped_text(version: str, code: int) -> str:
    """The line a run ends with (R14.1)."""
    return f"MusiKata {version} stopped, exit status {code}"


def uncaught(
    kind: type[BaseException],
    value: BaseException | None,
    traceback: TracebackType | None,
    thread: str = "",
) -> None:
    """An exception nothing caught, logged as an ERROR with its traceback, so the log says why a
    run ended or what went wrong in a slot (`sys.excepthook`, `threading.excepthook`)."""
    where = f" in the thread {thread}" if thread else ""
    if value is None:  # a thread's exception can come without its value
        log.error("an uncaught %s%s", kind.__name__, where)
    else:
        log.error("an uncaught %s%s", kind.__name__, where, exc_info=(kind, value, traceback))


def catch_uncaught() -> None:
    """Sends the exceptions nothing caught, on any thread, into the log (`uncaught`)."""
    sys.excepthook = uncaught

    def in_thread(args: threading.ExceptHookArgs) -> None:
        name = args.thread.name if args.thread is not None else ""
        uncaught(args.exc_type, args.exc_value, args.exc_traceback, name)

    threading.excepthook = in_thread


def crash_stacks(stream: TextIO | None = None) -> bool:
    """A fatal signal (a crash, or the SIGABRT a test's watchdog sends a run that hangs) prints
    every thread's stack to stderr, so it says where each thread was. False when there is no
    stderr to print to (a windowed app on Windows)."""
    out = sys.stderr if stream is None else stream
    try:
        faulthandler.enable(out, all_threads=True)
    except AttributeError, ValueError, OSError, RuntimeError:  # no stream, or no file under it
        return False
    return True


# ---------- Show app log (R14.4) ----------


def show_command(
    path: str, platform: str = sys.platform, have: Callable[[str], object] = shutil.which
) -> list[str] | None:
    """The command that shows the log file at `path` selected in the system's file manager
    (R14.4), as Show in folder shows a song: Explorer's `/select,` on Windows, Finder's `open -R`
    on macOS, FileManager1's `ShowItems` over D-Bus on Linux when `dbus-send` is there (`have`);
    None when there is none, and its folder is opened instead."""
    return reveal_command(path, platform, have)


class AppLog(QObject):
    """⋮ › Show app log (R14.4) as QML sees it: `show` runs the file manager's command off the
    GUI thread, since one may take a moment to answer; its folder is opened instead when the
    file isn't there, there is no command, or the command fails (`run` says whether it did)."""

    _fallback = Signal(str)  # the file couldn't be shown selected: its folder is opened

    def __init__(
        self,
        file: str,
        command: Callable[[str], list[str] | None] = show_command,
        run: Callable[[list[str]], bool] = run_file_manager,
        open_folder: Callable[[str], object] = open_in_file_manager,
        executor: Executor | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._file, self._command, self._run, self._open = file, command, run, open_folder
        self._executor = executor
        self._closed = False
        self._fallback.connect(self._on_fallback)

    @property
    def file(self) -> str:
        return self._file

    @Slot()
    def show(self) -> None:
        """Show app log: the file selected in the file manager, else its folder opened."""
        if self._closed:
            return
        file, command, run = self._file, self._command, self._run
        folder = os.path.dirname(file)

        def job() -> None:
            how = command(file) if os.path.isfile(file) else None
            if how is None or not run(how):
                self._fallback.emit(folder)

        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="applog")
        self._executor.submit(self._guarded, job)

    @staticmethod
    def _guarded(job: Callable[[], None]) -> None:
        try:
            job()
        except Exception:  # noqa: BLE001  (logged: the menu stays as it was)
            log.exception("showing the app log failed")

    @Slot(str)
    def _on_fallback(self, folder: str) -> None:
        if not self._closed:
            self._open(folder)

    def close(self) -> None:
        """Waits for a command going on; nothing starts after."""
        self._closed = True
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
