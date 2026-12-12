"""A save of many files (R4.7): each written in turn, off the GUI thread, its progress reported
after each file, cancellable between files, and ending with the files that failed, each with why,
the others saved. A file is written by the writer the batch is given (safe.save, in MusiKata), so
the batch is plain logic, tested with a writer that writes nothing; showing it and Retry are the
Edit tags panel's.

Every save goes through a batch, so the change history (R4.9, A3.5) is kept here, ahead of the
files: a batch given a `record` (history.Recording, in MusiKata) first tells it each file it will
write (`ahead`: the file read, what it holds and what it will hold), then has it write the entry
(`keep`), and only then writes the files. An entry that can't be written (`Unkept`) stops the save
before any file is touched: every file is listed as failed, with why, and `Outcome.refused` says
it. There is no "done" step: a save that stops partway leaves its entry naming files it never
reached, which Undo passes by as it finds them holding their old values (R4.9.1); an entry whose
save wrote no file at all is removed (`drop`). Once the save ends (cancelled or not), the record is
told what each file written gave (`finished`), so a paired library logs what the save wrote in the
sync log (A8.10, sync.journal). A batch without a record records, refuses and logs nothing; each
save of MusiKata's has one, which keeps no entry when the history is off (R13.3)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from .safe import WriteError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    """One file to write: its path, and the R4.1 fields to set in it (safe.save's `changes`)."""

    path: str
    changes: Mapping[str, object]


@dataclass(frozen=True)
class Failed:
    """A file that wasn't written, and why, in words a person can act on (R4.7)."""

    job: Job
    why: str


@dataclass
class Outcome[T]:
    """How a batch ended: what each file written gave, the files that failed, and, when it was
    cancelled, the files it didn't come to; when its entry couldn't be kept (`refused`, why),
    nothing was written."""

    saved: list[T] = field(default_factory=list)
    failed: list[Failed] = field(default_factory=list)
    cancelled: bool = False
    left: list[Job] = field(default_factory=list)
    entry: str | None = None  # the change history's entry it made, by name (None: none)
    refused: str = ""  # why nothing was written: no entry could be kept ("": it wasn't refused)

    def retry(self) -> list[Job]:
        """The files that failed, to be written again (R4.7's Retry)."""
        return [f.job for f in self.failed]


# told after each file: how many are done, of how many, and the file's path
Progress = Callable[[int, int, str], None]

# a file of a save refused (Outcome.refused), as R4.7 lists it
UNKEPT = "wasn't changed, as no Undo could be kept"
UNKEPT_ANY = "No Undo could be kept, so nothing was changed"  # a fault of its own, logged


class Unkept(Exception):
    """The change history's entry couldn't be written, so the save isn't made (R4.9): `why`, the
    message the user sees (R6.7)."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


class Recorder(Protocol):
    """What keeps a save in the change history (R4.9), ahead of its files (A3.5): told each file
    the save will write (`ahead`, raising WriteError when it can't be read), then asked to write
    the entry (`keep`: its name, None when there is nothing to keep; raising Unkept when it can't
    be written), told to take it out again when the save wrote no file (`drop`), and told what each
    file written gave once the save ends (`finished`, for the sync log; it never raises)."""

    def ahead(self, job: Job) -> None: ...

    def keep(self, action: str, description: str) -> str | None: ...

    def drop(self, name: str) -> None: ...

    def finished(self, saved: Sequence[object]) -> None: ...


class Batch[T]:
    """Writes `jobs` in turn with `write`, which gives what a file written is (safe.Written) or
    raises safe.WriteError. `run` does it, on whichever thread calls it: a pool's, never the GUI
    thread (A1.3). `cancel`, from any thread, stops it before the next file; the file being
    written is finished first, so none is left half done. `record` keeps the save in the change
    history as one entry, written before the first file (A3.5), `action` (edit-tags, undo, …) and
    `description` (what the save was, in words, for the Change history view) saying what it was;
    when it can't be written, no file is. `then`, run once the entry is written and before the
    first file, makes the changes the entry names that aren't files written (R2.12's plays an
    undo gives back, noted on `record` beforehand) and says whether it made any. Cancelled
    before the entry is written, nothing is."""

    def __init__(
        self,
        jobs: Sequence[Job],
        write: Callable[[Job], T],
        progress: Progress | None = None,
        *,
        record: Recorder | None = None,
        action: str = "edit-tags",
        description: str = "",
        then: Callable[[], bool] | None = None,
    ) -> None:
        self._jobs, self._write, self._progress = list(jobs), write, progress
        self._record, self._action, self._description = record, action, description
        self._then = then
        self._cancel = threading.Event()

    def cancel(self) -> None:
        """Stops the batch before its next file."""
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> Outcome[T]:
        """Keeps the entry, then writes each file in turn, until done or cancelled, and says how
        it went."""
        out: Outcome[T] = Outcome()
        total = len(self._jobs)
        # what the save is, so the App log says why each file after it was written (R14.1)
        log.info("%s: saving %d files", self._action, total)
        jobs = self._jobs if self._record is None else self._ahead(self._record, out)
        if out.cancelled or out.refused:
            return out
        made = self._then() if self._then is not None else False
        for n, job in enumerate(jobs):
            if self._cancel.is_set():
                out.cancelled, out.left = True, jobs[n:]
                break
            try:
                written = self._write(job)
                out.saved.append(written)
            except WriteError as e:
                out.failed.append(Failed(job, e.why))
            except Exception as e:  # noqa: BLE001  (one file's fault: listed, and the rest written)
                log.exception("writing the tags of %s failed", job.path)
                out.failed.append(Failed(job, f"it couldn't be written: {type(e).__name__}: {e}"))
            if self._progress is not None:
                self._progress(n + 1, total, job.path)
        if out.entry is not None and not out.saved and not made and self._record is not None:
            self._record.drop(out.entry)  # no file written: no save to list or undo (A3.5)
            out.entry = None
        if self._record is not None and out.saved:
            self._record.finished(out.saved)  # logged once it ends, what it wrote (A8.10)
        log.info(
            "%s: saved %d of %d files%s%s",
            self._action,
            len(out.saved),
            total,
            f", {len(out.failed)} failed" if out.failed else "",
            f", cancelled before {len(out.left)}" if out.cancelled else "",
        )
        return out

    def _ahead(self, record: Recorder, out: Outcome[T]) -> list[Job]:
        """Each file read and told to `record`, then the entry written (A3.5): the files to
        write, those that couldn't be read listed as failed. When the entry can't be written,
        none: every file is listed as failed, and `out.refused` says why (R4.9)."""
        jobs = []
        for job in self._jobs:
            if self._cancel.is_set():  # nothing written yet: every file left
                out.cancelled, out.left, out.failed = True, list(self._jobs), []
                return []
            try:
                record.ahead(job)
            except WriteError as e:
                out.failed.append(Failed(job, e.why))
                continue
            except Exception as e:  # noqa: BLE001  (one file's fault: listed, and the rest kept)
                log.exception("reading %s for the change history failed", job.path)
                out.failed.append(Failed(job, f"it couldn't be read: {type(e).__name__}: {e}"))
                continue
            jobs.append(job)
        try:
            out.entry = record.keep(self._action, self._description)
        except Exception as e:  # noqa: BLE001  (no entry, whyever: no file is written, R4.9)
            why = e.why if isinstance(e, Unkept) else UNKEPT_ANY
            if not isinstance(e, Unkept):
                log.exception("%s: keeping the change history's entry failed", self._action)
            log.warning("%s: %s; none of its %d files was written", self._action, why,
                        len(self._jobs))  # fmt: skip
            out.refused = why
            out.failed = [Failed(job, UNKEPT) for job in self._jobs]
            return []
        return jobs
