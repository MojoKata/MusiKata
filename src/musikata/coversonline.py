"""Covers found online in the running app (R16.4, R16.4.1, R16.2, R16.3, R16.7).

**Find covers online** (`FindCovers`, R16.4.1): Needs attention's group of albums with no cover
  or a small one, looked up one album after another, never in parallel (A7.2), on a thread of its
  own; a row per album with its current cover or none, the best cover found with its size and
  release, its match's word and detail (a pill and its tooltip, match.Score), and a checkbox, on
  for a clear match (every song of the album found on the release by its title and length) and
  off for a doubtful one. The progress shows, and Cancel stops the lookup at once; the rows found
  stay. Save does R5.3 for the checked rows as one batch (tags.Batch), so the change history keeps
  one entry (R4.9), with progress, Cancel (what was saved stays, R16.7), the files that failed and
  Retry. A failure says which in R16.7's words; no network or no answer stops the lookup, and
  nothing changes. While the root is read-only (R1.5.2) Save waits, saying why; finding still
  runs. It looks up with what the Album art dialog does (albumart.Lookups: the online client,
  Settings' Online group, R16.2's buttons), each album as albumart.asked_of reads it.

What a row and the dialog say are plain functions (`row_view`, `looking_text`, …), tested
without a window; the lookups' steps are musikata_core.online.covers'. Each best cover is decoded
off the GUI thread, the way covers.py decodes (covers.thumbnail), and kept at its full size, which
saving writes."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QImage

from musikata_core import art
from musikata_core.attention import COVER_NONE, COVER_SMALL, Entry
from musikata_core.online import covers, http
from musikata_core.settings import RootArt
from musikata_core.tags import Batch, Failed, Job, Outcome, Written

from . import covers as cover_images
from .albumart import (
    ArtImages,
    Lookups,
    asked_of,
    match_tone,
    prepare,
    question_view,
    read_images,
    read_songs,
    target_of_album,
)
from .edittags import FEW, failed_rows
from .history import ChangeHistory, kept_trash
from .models import cover_url, plural
from .preview import failed_text, progress_text

log = logging.getLogger(__name__)

THUMB = 112  # a row's covers, in pixels (56 drawn, at twice the density)
TITLE = "Find covers online"
ABOUT = (
    "Albums with no cover or a small one, looked up on MusicBrainz and the Cover Art Archive; "
    "a clear match is checked."
)
# a row's state
WAITING, LOOKING, FOUND, NONE = "waiting", "looking", "found", "none"
# the lookups that end the whole run: no network, no answer, lookups off (R16.7)
STOPS = (http.OFF, http.OFFLINE, http.NO_ANSWER, http.NO_KEY)


# ---------- Find covers online's rows (R16.4.1) ----------


@dataclass(frozen=True)
class Row:
    """An album of Find covers online: its id, title and artist, its current cover (its
    thumbnail's address, "" for none) and what it is ("No cover", "300 × 300"); what the lookup
    has come to (`state`: waiting, looking, found, none) and why there is none; the best cover
    found, at its full size, with its size, its release (Kindling · 2015 · GB · CD), its match's
    word and detail, whether the match is clear; and its checkbox."""

    album: int
    title: str
    artist: str
    current: str = ""
    current_text: str = "No cover"
    state: str = WAITING
    why: str = ""
    data: bytes | None = field(default=None, repr=False)
    size: tuple[int, int] | None = None
    release: str = ""
    word: str = ""
    tip: str = ""
    clear: bool = False
    checked: bool = False


def row_of(e: Entry) -> Row:
    """A row for a Needs attention entry of no cover or a small one (R5.6)."""
    small = e.kind != COVER_NONE and e.width is not None and e.height is not None
    return Row(e.album if e.album is not None else -1, e.title, e.artist, cover_url(e.thumb),
               f"{e.width:,} × {e.height:,}" if small else "No cover")  # fmt: skip


@dataclass(frozen=True)
class Found:
    """What a lookup gave one album: the best cover's bytes at full size, its size, release, word,
    tip and clearness (covers.Best's), and its thumbnail; or why there is none."""

    why: str = ""
    data: bytes | None = field(default=None, repr=False)
    size: tuple[int, int] | None = None
    release: str = ""
    word: str = ""
    tip: str = ""
    clear: bool = False
    thumb: QImage = field(default_factory=QImage, repr=False)


def found_of(best: covers.Best, thumb: int = THUMB) -> Found:
    """The best cover of an album found (covers.best), read off the GUI thread: its size from its
    header and its thumbnail decoded as covers.py decodes (covers.thumbnail); one that can't be
    used says why."""
    info = art.sniff(best.data)
    why = art.problem(best.data, info)
    if why or info is None:
        return Found(f"The cover found can't be used: {why}")
    score = best.scored.score
    title = best.scored.release.title
    release = " · ".join(p for p in (title, best.scored.line) if p)
    return Found("", best.data, (info.width, info.height), release, score.quality, score.text,
                 score.clear, cover_images.thumbnail(best.data, thumb))  # fmt: skip


def with_found(row: Row, found: Found) -> Row:
    """The row once its album has been looked up: its cover, checked when the match is clear."""
    if found.data is None:
        return replace(row, state=NONE, why=found.why, checked=False)
    return replace(row, state=FOUND, why="", data=found.data, size=found.size,
                   release=found.release, word=found.word, tip=found.tip, clear=found.clear,
                   checked=found.clear)  # fmt: skip


def row_view(row: Row, generation: int) -> dict[str, Any]:
    """A row as QML shows it: the album, its current cover, the cover found or why none, the
    match's pill and its tooltip, and the checkbox (only for a cover found)."""
    found = ""
    if row.state == FOUND:
        found = f"image://foundcovers/{row.album}?{generation}"
    size = f"{row.size[0]} × {row.size[1]}" if row.size else ""
    line = {WAITING: "Waiting", LOOKING: "Looking…", NONE: row.why}.get(row.state, size)
    return {
        "album": row.album, "title": row.title, "artist": row.artist or "Unknown artist",
        "current": row.current, "currentText": row.current_text, "found": found,
        "foundText": line, "release": row.release, "word": row.word, "tip": row.tip,
        "tone": match_tone(row.word), "checked": row.checked,
        "checkable": row.state == FOUND, "state": row.state,
    }  # fmt: skip


def looking_text(at: int, total: int, title: str) -> str:
    """The lookup's progress: Looking up 2 of 3 albums: Kindling…"""
    return f"Looking up {at:,} of {plural(total, 'album')}: {title}…"


def summary_text(rows: Sequence[Row], stopped: bool) -> str:
    """What the lookup came to: Found covers for 2 of 3 albums; Stopped after 1 of 3 albums."""
    done = [r for r in rows if r.state in (FOUND, NONE)]
    found = sum(r.state == FOUND for r in rows)
    if stopped:
        return f"Stopped after {len(done):,} of {plural(len(rows), 'album')}"
    return f"Found covers for {found:,} of {plural(len(rows), 'album')}"


def save_label(checked: int) -> str:
    """Save's button: Save 2 albums."""
    return f"Save {plural(checked, 'album')}" if checked else "Save"


def description_of(checked: int) -> str:
    """What the save was, for the change history (R4.9)."""
    return f"Find covers online: {plural(checked, 'album')}"


# ---------- the dialog ----------


class FindCovers(QObject):
    """Find covers online as the window sees it (R16.4.1). `read` gives this thread's reading
    connection to the root's index; `write` writes one song (as AlbumArt's); `history` keeps the
    save and says its message (R4.9, R6.7); `saved` is told of the songs written; `lookups` is
    what it looks up with (None: it can't); `available` says whether the root is there (R2.10);
    `cover` gives the root's Album art settings (R13.5). The lookup runs on `finder`, a save on
    `executor` (threads of their own when None)."""

    changed = Signal()
    _at = Signal(object)  # (ticket, row)
    _found = Signal(object)  # (ticket, row, Found)
    _ended = Signal(object)  # (ticket, why it stopped: "" when it ran to its end)
    _planned = Signal(object)  # (jobs, what couldn't be saved)
    _progressed = Signal(int, int, str)
    _done = Signal(object)

    def __init__(
        self,
        root: str,
        read: Callable[[], sqlite3.Connection],
        write: Callable[[Job], Written],
        history: ChangeHistory | None = None,
        lookups: Lookups | None = None,
        saved: Callable[[Sequence[Written]], object] | None = None,
        trash: art.Trash = art.to_trash_at,
        executor: Executor | None = None,
        finder: Executor | None = None,
        images: ArtImages | None = None,
        available: Callable[[], bool] = lambda: True,
        cover: Callable[[], RootArt] = RootArt,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._read, self._write, self._trash = root, read, write, trash
        self._history, self.lookups, self._saved = history, lookups, saved
        self._executor, self._finder = executor, finder
        self._available, self._cover = available, cover
        self.images = images or ArtImages()
        self._open = self._finding = self._closed = self._planning = False
        self._shown_writable = False  # the tour's: as a writable root shows it (Preferences.go)
        self._rows: list[Row] = []
        self._ticket = self._generation = 0
        self._cancel = http.Cancel()
        self._status = ""
        self._at_row = -1
        self._question: covers.Question | None = None
        self._asked = False
        self._message = ""
        self._batch: Batch[Written | art.ImageWritten] | None = None
        self._progress = (0, 0)
        self._failed: list[Failed] = []
        self._description = ""
        self._at.connect(self._on_at)
        self._found.connect(self._on_found)
        self._ended.connect(self._on_ended)
        self._planned.connect(self._on_planned)
        self._progressed.connect(self._on_progress)
        self._done.connect(self._on_done)

    # ---------- opening and finding ----------

    def open(self, entries: Sequence[Entry]) -> None:
        """Find covers online on Needs attention's albums with no cover or a small one: a row
        each, looked up at once, or R16.2's question first while lookups are off."""
        if self._batch is not None:
            log.info("find covers online waits: a save goes on")
            return
        self._stop()
        self._rows = [row_of(e) for e in entries if e.album is not None]
        self._open, self._message, self._failed, self._asked = True, "", [], False
        self._status, self._at_row = "", -1
        self.images.clear()
        self._generation += 1
        self._question = None
        if self.lookups is None:
            self._message = "Online lookups aren't available in this MusiKata"
        elif self._rows:
            self._question = covers.question(self.lookups.online())
            if self._question is None:
                self._find()
        self.changed.emit()

    @Slot()
    def allowLookups(self) -> None:  # noqa: N802
        """R16.2's Allow online lookups: the setting turned on and kept, then the lookup."""
        if self.lookups is None or self._question is None:
            return
        self.lookups.allow()
        self._question = covers.question(self.lookups.online())
        if self._question is None:
            self._find()
        self.changed.emit()

    @Slot()
    def openSettings(self) -> None:  # noqa: N802
        """R16.2's Settings…, for a service switched off on its own: Settings at Online."""
        if self.lookups is not None:
            self._question = None
            self.lookups.settings()
            self.close()

    @Slot()
    def notNow(self) -> None:  # noqa: N802
        """R16.2's Not now: nothing is looked up, and the dialog closes."""
        self._question = None
        self.close()

    @Slot()
    def findAgain(self) -> None:  # noqa: N802
        """Find again, after a lookup stopped: the albums not found yet, looked up again (answers
        kept in the cache aren't asked again, R16.8)."""
        if self._open and not self._finding and self._batch is None and self.lookups is not None:
            self._question = covers.question(self.lookups.online())
            if self._question is None:
                self._find()
            self.changed.emit()

    def _find(self) -> None:
        assert self.lookups is not None
        self._ticket += 1
        self._cancel = http.Cancel()
        self._finding, self._asked, self._message = True, True, ""
        todo = [i for i, r in enumerate(self._rows) if r.state != FOUND]
        for i in todo:
            self._rows[i] = replace(self._rows[i], state=WAITING, why="")
        ticket, cancel, client, read = self._ticket, self._cancel, self.lookups.client, self._read
        albums = [(i, self._rows[i].album) for i in todo]

        def work() -> None:
            try:
                look(albums)
            except Exception:  # noqa: BLE001  (a lookup that breaks says so, and is logged)
                log.exception("Find covers online failed")
                self._ended.emit((ticket, "The lookup failed: the app log says why"))

        def look(albums: list[tuple[int, int]]) -> None:
            for i, album_id in albums:
                if cancel.is_set():
                    break
                self._at.emit((ticket, i))
                c = read()
                target = target_of_album(c, album_id)
                if target is None:
                    self._found.emit((ticket, i, Found("This album's songs aren't in the library "
                                                       "any more")))  # fmt: skip
                    continue
                got = covers.best(client, asked_of(c, target), cancel)
                if got.failure is not None:
                    if got.failure.kind == http.CANCELLED:
                        break
                    if got.failure.kind in STOPS:
                        self._ended.emit((ticket, got.failure.text))
                        return
                    self._found.emit((ticket, i, Found(got.failure.text)))
                    continue
                assert got.value is not None
                self._found.emit((ticket, i, found_of(got.value)))
            self._ended.emit((ticket, "Stopped" if cancel.is_set() else ""))

        if self._finder is None:
            self._finder = ThreadPoolExecutor(1, thread_name_prefix="find covers")
        self._finder.submit(work)

    @Slot(object)
    def _on_at(self, at: tuple[int, int]) -> None:
        ticket, i = at
        if ticket != self._ticket or not 0 <= i < len(self._rows):
            return
        self._rows[i] = replace(self._rows[i], state=LOOKING)
        self._at_row = i
        self.changed.emit()

    @Slot(object)
    def _on_found(self, got: tuple[int, int, Found]) -> None:
        ticket, i, found = got
        if ticket != self._ticket or not 0 <= i < len(self._rows):
            return
        self._rows[i] = with_found(self._rows[i], found)
        if found.data is not None:
            self.images.put(str(self._rows[i].album), found.thumb)
            self._generation += 1
        self.changed.emit()

    @Slot(object)
    def _on_ended(self, got: tuple[int, str]) -> None:
        ticket, why = got
        if ticket != self._ticket:
            return
        self._finding, self._at_row = False, -1
        for i, r in enumerate(self._rows):  # those it didn't come to wait for Find again
            if r.state in (WAITING, LOOKING):
                self._rows[i] = replace(r, state=WAITING)
        stopped = bool(why)
        self._status = summary_text(self._rows, stopped)
        self._message = "" if why in ("", "Stopped") else why
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        """Cancel while it looks up (R16.7): it stops at once; the rows found stay."""
        if self._finding:
            self._cancel.set()

    def _stop(self) -> None:
        self._cancel.set()
        self._ticket += 1
        self._finding = False

    @Slot(int)
    def toggle(self, i: int) -> None:
        """A row's checkbox, for a cover found."""
        if 0 <= i < len(self._rows) and self._rows[i].state == FOUND and self._batch is None:
            self._rows[i] = replace(self._rows[i], checked=not self._rows[i].checked)
            self.changed.emit()

    # ---------- saving (R5.3, R4.9) ----------

    def _checked(self) -> list[Row]:
        return [r for r in self._rows if r.checked and r.state == FOUND and r.data is not None]

    @Slot()
    def save(self) -> None:
        """Save: R5.3 for each checked row, as the root's Album art settings say, in one batch
        and one entry of the change history (R4.9). The plan is made off the GUI thread."""
        rows = self._checked()
        if self._batch is not None or self._finding or not rows:
            return
        if not self._available():
            self._message = "Nothing can be saved while the music folder isn't available"
            self.changed.emit()
            return
        kept = self._cover()
        options = art.Options(side=kept.embed_max, name=kept.file_name)
        root, read, quality = self._root, self._read, kept.jpeg_quality
        self._description = description_of(len(rows))
        self._message = ""

        def work() -> None:
            try:
                self._planned.emit(plan())
            except Exception:  # noqa: BLE001  (a plan that breaks saves nothing, and is logged)
                log.exception("find covers online's save couldn't be planned")
                self._planned.emit(([], ["Nothing was saved: the app log says why"]))

        def plan() -> tuple[list[Job], list[str]]:
            jobs: list[Job] = []
            skipped: list[str] = []
            for row in rows:
                target = target_of_album(read(), row.album)
                if target is None or row.data is None:
                    skipped.append(f"{row.title}: its songs aren't in the library any more")
                    continue
                album = art.gather(
                    read_songs(root, target.paths),
                    read_images(root, target.folders),
                    folders=target.folders,
                )
                ready = prepare(row.data, options.side, quality=quality)
                if ready.forms is None:
                    skipped.append(f"{row.title}: {ready.problem}")
                    continue
                jobs += art.plan(album, ready.forms, options, root).jobs
            return jobs, skipped

        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="find covers save")
        self._progress = (0, 0)
        self._planning = True
        self._executor.submit(work)
        self.changed.emit()

    @Slot(object)
    def _on_planned(self, planned: tuple[list[Job], list[str]]) -> None:
        jobs, skipped = planned
        self._planning = False
        if self._closed:
            return
        self._message = "; ".join(skipped)
        if not jobs:
            if not skipped:
                self.close()  # every checked album has its cover already
            self.changed.emit()
            return
        self._start(jobs)

    def _start(self, jobs: list[Job]) -> None:
        record = self._history.recording() if self._history is not None else None
        batch: Batch[Written | art.ImageWritten] = Batch(
            jobs, art.writer(self._write, kept_trash(self._history, self._trash)),
            self._progressed.emit, record=record,
            action="album-art", description=self._description,
        )  # fmt: skip
        self._batch, self._progress, self._failed = batch, (0, len(jobs)), []
        assert self._executor is not None
        self._executor.submit(self._run, batch, jobs)
        self.changed.emit()

    def _run(self, batch: Batch[Written | art.ImageWritten], jobs: list[Job]) -> None:
        try:
            out = batch.run()
        except Exception as e:  # noqa: BLE001  (the batch fails its files, never itself; logged)
            log.exception("find covers online's save failed")
            out = Outcome(failed=[Failed(j, f"it wasn't saved: {e}") for j in jobs])
        self._done.emit(out)

    @Slot(int, int, str)
    def _on_progress(self, done: int, total: int, _path: str) -> None:
        self._progress = (done, total)
        self.changed.emit()

    @Slot(object)
    def _on_done(self, out: Outcome[Written | art.ImageWritten]) -> None:
        self._batch = None
        self._failed = list(out.failed)
        songs = art.written_songs(out.saved)
        if songs and self._saved is not None:
            self._saved(songs)
        if self._history is not None:
            self._history.after_save(out)  # type: ignore[arg-type]
        if not self._failed and not out.cancelled and not self._message:
            self.close()
        self.changed.emit()

    @Slot()
    def retry(self) -> None:
        """R4.7's Retry: the files that failed, written again."""
        if self._batch is None and self._failed:
            self._start([f.job for f in self._failed])

    @Slot()
    def dismissFailed(self) -> None:  # noqa: N802
        self._failed = []
        self.changed.emit()

    @Slot()
    def cancel(self) -> None:
        """Cancel: a save stops before its next file (what was saved stays, R16.7); a lookup
        stops at once; otherwise the dialog closes."""
        if self._batch is not None:
            self._batch.cancel()
        elif self._finding:
            self.stop()
        else:
            self.close()

    @Slot()
    def close(self) -> None:
        """×, Esc, Close: the dialog closes; a lookup stops; a save going on goes on."""
        if not self._open:
            return
        self._stop()
        self._open = self._shown_writable = False
        self._question = None
        if self._batch is None:
            self._rows, self._failed, self._message, self._status = [], [], "", ""
            self.images.clear()
        self.changed.emit()

    def go(self, step: dict[str, Any], model: QObject) -> None:
        """A tour's step (A1.6): {"findCovers": n} opens the dialog on the first n of Needs
        attention's covers, shown as a root that can be written shows it (the tour's demo library
        is mounted read-only, and a tour saves nothing)."""
        n = step.get("findCovers")
        if not n:
            if self._open:
                self.close()
            return
        entries = model.entries_of(COVER_NONE, COVER_SMALL)  # type: ignore[attr-defined]
        self.open(entries[: int(n)])
        self._shown_writable = True
        self.changed.emit()

    def shut(self) -> None:
        """For closing the window: a lookup stops, a save stops before its next file and is
        waited for; nothing starts after; what the threads held is let go (A1.3)."""
        self._closed = True
        self._stop()
        if self._batch is not None:
            self._batch.cancel()
        for pool in (self._finder, self._executor):
            if pool is not None:
                pool.shutdown(wait=True)
        self._finder = self._executor = None
        self._batch = None
        self._saved = self._history = None
        self.lookups = None
        self._available = _gone
        self.images.clear()

    # ---------- what QML reads ----------

    def _get_progress(self) -> dict[str, Any]:
        if self._batch is not None:
            done, total = self._progress
            if total <= FEW:
                return {"text": "Saving…", "fraction": 0}
            return {"text": progress_text(done, total), "fraction": done / total}
        if self._finding and self._rows:
            at = max(self._at_row, 0)
            title = self._rows[at].title
            return {"text": looking_text(at + 1, len(self._rows), title),
                    "fraction": at / len(self._rows)}  # fmt: skip
        return {}

    def _get_failed(self) -> dict[str, Any]:
        if not self._failed:
            return {}
        return {"title": failed_text(len(self._failed)),
                "rows": failed_rows(self._failed, self._root)}  # fmt: skip

    def _get_save_later(self) -> str:
        """Why Save can't be pressed now ("" when it can); the root read-only is QML's
        (Library.writeNote, R1.5.2)."""
        if self._batch is not None or self._planning:
            return "Saving…"
        if self._finding:
            return "Finding covers…"
        return "" if self._checked() else "Check an album to save its cover"

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    finding = QtProperty(bool, lambda self: self._finding, notify=changed)
    saving = QtProperty(bool, lambda self: self._batch is not None, notify=changed)
    title = QtProperty(str, lambda self: TITLE, constant=True)
    about = QtProperty(str, lambda self: ABOUT, constant=True)
    rows = QtProperty(list, lambda self: [row_view(r, self._generation) for r in self._rows],
                      notify=changed)  # fmt: skip
    status = QtProperty(str, lambda self: self._status, notify=changed)
    message = QtProperty(str, lambda self: self._message, notify=changed)
    progress = QtProperty(dict, _get_progress, notify=changed)
    question = QtProperty(dict, lambda self: question_view(self._question), notify=changed)
    sent = QtProperty(str, lambda self: covers.SENT_MANY if self._asked else covers.SENDS + ".",
                      notify=changed)  # fmt: skip
    saveLabel = QtProperty(str, lambda self: save_label(len(self._checked())), notify=changed)
    saveLater = QtProperty(str, _get_save_later, notify=changed)
    failed = QtProperty(dict, _get_failed, notify=changed)
    shownWritable = QtProperty(bool, lambda self: self._shown_writable, notify=changed)
    canFindAgain = QtProperty(
        bool,
        lambda self: (
            not self._finding
            and any(r.state == WAITING for r in self._rows)
            and self._question is None
        ),
        notify=changed,
    )


def _gone() -> bool:
    return False
