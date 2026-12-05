"""Wrong extension's Rename in the running app (R2.8, #155): a file whose first bytes are another
kind than its name says given its kind's extension, from Needs attention's heading, a file's row,
the selection bar or the Problems panel's card (attention.Attention's `rename`).

The files whose new name is free are renamed as Organize files moves them (organize.move_file, a
tags.Batch's writer, never over another file), off the GUI thread, as one entry in the change
history that Undo reverses (`RENAME`); a file whose new name another file has, or another file
renamed before it took, is left alone, and the message says so (misnamed.plan). The moves are then
followed as Organize files' are (organize.Follower): each song keeps its row and id, so its plays,
rating and place in the playlists follow it, and, its extension now saying another kind, it is
read again and joins the library as a song like any other. While the root is read-only the
batch is refused, and the button waits saying why (`writes`).

What the message says is decided here as plain text (`description_of`, `done_text`), tested
without a window; the plan is musikata_core.misnamed's, the move musikata_core.organize's."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import misnamed, organize, scanner
from musikata_core.attention import Entry
from musikata_core.organize import Followed
from musikata_core.tags import Batch, Failed, Job, Outcome

from .history import RENAME, ChangeHistory
from .models import plural

log = logging.getLogger(__name__)

NOT_THERE = "Files can't be renamed while the music folder isn't available"  # R2.10


def description_of(renames: Sequence[misnamed.Rename]) -> str:
    """The change history's words for a rename: Renamed Signal Fires.mp3 to Signal Fires.m4a;
    Renamed 12 files to their format's extension."""
    if len(renames) == 1:
        r = renames[0]
        return f"Renamed {r.old.rpartition('/')[2]} to {r.new.rpartition('/')[2]}"
    return f"Renamed {plural(len(renames), 'file')} to their format's extension"


def done_text(outcome: Outcome[Any], left: Sequence[misnamed.Rename], followed: Followed) -> str:
    """The message after a rename (R6.7): how many were renamed, the first that wasn't with why,
    the first left alone for its name being taken, and what didn't follow."""
    done, failed = len(outcome.saved), len(outcome.failed)
    if outcome.cancelled:
        text = f"Renamed {done:,} of {plural(done + failed + len(outcome.left), 'file')}"
    elif failed:
        first = outcome.failed[0]
        text = (f"Renamed {done:,} of {plural(done + failed, 'file')}:"
                f" {os.path.basename(first.job.path)} {first.why}"
                + (f", and {failed - 1:,} more" if failed > 1 else ""))  # fmt: skip
    else:
        text = f"Renamed {plural(done, 'file')}"
    if left:
        text += f"; {misnamed.taken_text(left[0].taken)}"
        if len(left) > 1:
            text += f", and {len(left) - 1:,} more {'name is' if len(left) == 2 else 'names are'}"
            text += " taken"
    if followed.playlists:
        text += f" · {plural(len(followed.playlists), 'playlist')} updated"
    if followed.failed:
        text += f"; {' and '.join(followed.failed)} will follow at the next scan"
    return text


def taken_on_disk(root: str) -> Callable[[str], str]:
    """Whether a path under `root` names a file there: its name, "" for none."""

    def exists(path: str) -> str:
        return path.rpartition("/")[2] if os.path.lexists(scanner.full_path(root, path)) else ""

    return exists


class Renamer(QObject):
    """Rename (R2.8) under `root`: the files of the entries given (`rename`) renamed in one batch
    kept in `history` as one entry, followed by `follow` (organize.Follower: the index, the
    playlists, each file read again), then `done` (Library.reload, and the plays named anew) and
    the message with Undo. `available` says whether the root is there (R2.10); `exists` whether a
    path under it names a file (`taken_on_disk`)."""

    _done = Signal(object, object, object)  # the outcome, the files left alone, what followed

    def __init__(
        self,
        root: str,
        history: ChangeHistory | None = None,
        follow: Callable[[Sequence[tuple[str, str]]], object] | None = None,
        done: Callable[[], object] | None = None,
        available: Callable[[], bool] = lambda: True,
        exists: Callable[[str], str] | None = None,
        executor: Executor | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._history, self._follow, self._then = root, history, follow, done
        self._available = available
        self._exists = exists or taken_on_disk(root)
        self._executor = executor
        self._busy = False
        self._done.connect(self._on_done)

    def __call__(self, entries: Sequence[Entry]) -> None:
        self.rename(entries)

    def rename(self, entries: Sequence[Entry]) -> None:
        """The files of `entries` (Wrong extension's) renamed to their kind's extension, those
        whose new name is free, off this thread; nothing while a rename runs."""
        if self._busy or not entries:
            return
        if not self._available():
            self._say(NOT_THERE)
            return
        planned = misnamed.plan([(e.song or 0, e.about, e.key) for e in entries], self._exists)
        go = [r for r in planned if not r.taken]
        left = [r for r in planned if r.taken]
        if not go:
            if left:
                self._say(f"Nothing renamed: {misnamed.taken_text(left[0].taken)}")
            return
        moves = [organize.Move(r.old, r.new, r.song) for r in go]
        jobs = organize.move_jobs(self._root, moves)
        record = self._history.recording() if self._history is not None else None
        batch: Batch[Any] = Batch(jobs, organize.move_file, record=record, action=RENAME,
                                  description=description_of(go))  # fmt: skip
        self._busy = True
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="rename")
        self._executor.submit(self._work, batch, jobs, left)

    def _work(self, batch: Batch[Any], jobs: list[Job], left: list[misnamed.Rename]) -> None:
        followed = Followed()
        try:
            out = batch.run()
        except Exception as e:  # noqa: BLE001  (the batch fails its files, never itself; logged)
            log.exception("renaming files failed")
            out = Outcome(failed=[Failed(j, f"it wasn't renamed: {e}") for j in jobs])
        try:
            if self._follow is not None:
                done = self._follow(organize.pairs_of(self._root, out.saved))
                followed = done if isinstance(done, Followed) else followed
        except Exception:  # noqa: BLE001  (logged; the next scan finds the files)
            log.exception("the files renamed weren't followed in the library")
            followed.failed.append("the library")
        self._done.emit(out, left, followed)

    @Slot(object, object, object)
    def _on_done(self, out: Outcome[Any], left: list[misnamed.Rename], followed: Followed) -> None:
        self._busy = False
        if self._then is not None:
            self._then()
        if self._history is not None:
            self._history.after_save(out, done_text(out, left, followed))

    def _say(self, text: str) -> None:
        if self._history is not None:
            self._history.say(text)

    def close(self) -> None:
        """Waits for a rename going on; nothing starts after."""
        self._busy = True
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._history = self._then = self._follow = None
