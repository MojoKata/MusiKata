"""Identify by sound in the running app (R16.6, R16.5.1, R16.2, R16.3, R16.7, A7.3).

**Identify by sound** opens on files whose tags and path say nothing: from Needs attention, an
entry's or its group's on every file it lists (`open_entries`), and on any selection of songs, from
the Edit tags panel's tools (`open_songs`). Its songs are read off the GUI thread; then, unless
R16.2's question comes first, they are identified on a thread of its own one after another
(online.identify.identified: each fingerprinted by Chromaprint's fpcalc on this computer, then asked
of AcoustID, then its release fetched from MusicBrainz), its progress said file by file and Cancel
stopping it at once, what was found before it kept.

The preview is Look up tags' and Infer from path's (preview.Preview, PreviewTable.qml), reused: a
row per file, each value the match changes with the old one struck through above the new, and a
last column, Match, with how sure each match is in a pill ("Sure", "Likely", "Doubtful", its tooltip
AcoustID's score and what it found, `mark_of`), a doubtful one unchecked; the files AcoustID can't
name listed after them as "Not recognised" (or why else: not fingerprinted, not reached) and left
alone. Its options are Look up tags': Only fill empty tags or Correct tags that differ (R3.5), Keep
my genres, Save MusicBrainz ids (R16.5.1). **Save N files** writes the files checked through the
batch, its entry in the change history kept first (R3.8, R4.7, R4.9). The footer says what was sent
and to whom (R16.3); a failure says which in R16.7's words. While the root is read-only (R1.5.2)
Save waits, saying why (QML's: Library.writeNote, "Music root is readonly"); identifying still
works.

Until MusiKata has its AcoustID key (acoustid.APPLICATION_KEY, A7.3), Identify by sound is shown
everywhere it is offered, faded, saying why (online.identify.unavailable), and opens on nothing, so
nothing is sent. Set, it works with no other change.

What the dialog says is decided here as plain data and text (`mark_of`, `progress_of`, …), tested
without a window; what a match makes of a file is musikata_core.online.identify's."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import attention, scanner
from musikata_core.attention import Entry
from musikata_core.online import acoustid, fingerprint, http, identify, tagging
from musikata_core.tags import Batch, Failed, Job, Outcome, Written
from musikata_core.tags.tools import Planned

from .albumart import Lookups, question_view
from .edittags import FEW, failed_rows, read_songs
from .history import IDENTIFY, ChangeHistory
from .models import Searcher, plural
from .preview import Preview, failed_text, labels_text, progress_text, save_text
from .tagsonline import CHECKS, NOT_THERE, UNAVAILABLE, checks_of, counts_text, modes_of

log = logging.getLogger(__name__)

TITLE = "Identify by sound"
MATCH = "Match"  # the preview's last column: how sure each match is (R16.6)
TONES = {"Sure": "ok", "Likely": "accent", "Doubtful": "warn"}  # Chip.qml's tones
NOTHING = "None of these songs are in the library any more"


# ---------- what it says ----------


def about_text(files: int) -> str:
    """The line under the title: what it does to how many files."""
    return (f"{plural(files, 'file')}, each fingerprinted on this computer and looked up on"
            " AcoustID. Nothing is written until you save.")  # fmt: skip


def progress_of(i: int, total: int, what: str, name: str) -> str:
    """What it says as it goes (R16.7): Fingerprinting 2 of 12: track02.mp3…; Asking
    api.acoustid.org about 2 of 12: track02.mp3…"""
    if what == "asking":
        return f"Asking {acoustid.HOST} about {i + 1:,} of {total:,}: {name}…"
    return f"Fingerprinting {i + 1:,} of {total:,}: {name}…"


def found_text(found: int, total: int) -> str:
    """What the run found, once it has ended: 2 of 3 files recognised; None of the 3 files
    recognised."""
    if not found:
        return f"None of the {plural(total, 'file')} recognised" if total > 1 else "Not recognised"
    return f"{found:,} of {plural(total, 'file')} recognised"


def mark_of(word: str, tip: str) -> dict[str, str]:
    """A row's pill in the Match column (Chip.qml's): how sure in a word, the detail in its
    tooltip, its tone; {} for a file not identified."""
    return {"word": word, "tip": tip, "tone": TONES.get(word, "")} if word else {}


def description_of(fields: Sequence[str], songs: int, ids: bool) -> str:
    """What the save was, for the change history (R4.9): Identify by sound: Title, Artist and
    Album on 2 songs, with their MusicBrainz ids when they are saved too."""
    with_ids = " and their MusicBrainz ids" if ids else ""
    return f"{TITLE}: {labels_text(fields)} on {plural(songs, 'song')}{with_ids}"


def songs_of(c: sqlite3.Connection, root: str, ids: Sequence[int]) -> tuple[tagging.Song, ...]:
    """The songs of `ids` the index has, in that order, as Identify by sound plans from them:
    their whole paths, tags and lengths."""
    return tuple(tagging.Song(scanner.full_path(root, s.path), s.tags, s.length)
                 for s in read_songs(c, ids))  # fmt: skip


# ---------- the dialog ----------


class IdentifyBySound(QObject):
    """The Identify by sound dialog (R16.6) over songs read from the index on `read`, identified
    with `lookups` (albumart.Lookups: the client, Settings' Online group, R16.2's buttons; None:
    it can't), by the fpcalc `fpcalc` finds, run by `run`, with the AcoustID key `key` gives
    (None: acoustid.APPLICATION_KEY as it is now); saved by `write` as one entry in `history`, the
    songs written handed to `saved`. `undoable`: whether the history keeps its saves (R13.3);
    `available`: whether the root is there (R2.10). Identifying runs on `finder`, a save on
    `executor` (threads of their own when None)."""

    changed = Signal()
    _news = Signal(object)  # (ticket, what, …): the run's, from its thread
    _progressed = Signal(int, int, str)
    _done = Signal(object)

    def __init__(
        self,
        root: str,
        read: Callable[[], sqlite3.Connection],
        write: Callable[[Job], Written] | None,
        history: ChangeHistory | None = None,
        lookups: Lookups | None = None,
        saved: Callable[[Sequence[Written]], object] | None = None,
        undoable: bool = True,
        executor: Executor | None = None,
        finder: Executor | None = None,
        available: Callable[[], bool] = lambda: True,
        fpcalc: Callable[[], str | None] = fingerprint.find,
        run: fingerprint.Runner = fingerprint.run_process,
        key: Callable[[], str | None] = lambda: None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._read, self._write, self._history = root, read, write, history
        self.lookups, self._saved, self._available = lookups, saved, available
        self._fpcalc, self._run_fpcalc, self._key = fpcalc, run, key
        self._undoable = undoable and history is not None
        self._executor, self._finder = executor, finder
        self._searcher = Searcher(self)
        self._preview = Preview(root, parent=self, noun="file")
        self._open = self._loading = self._finding = self._asked = self._closed = False
        self._ended = False  # the run has ended: its preview is shown
        self._shown_writable = False  # the tour's: as a writable root shows it (A1.6)
        self._ticket = 0
        self._cancel = http.Cancel()
        self._songs: tuple[tagging.Song, ...] = ()
        self._found: dict[int, identify.Heard] = {}
        self._question: Any = None
        self._options = tagging.Options()
        self._status = self._message = self._problem = self._description = ""
        self._batch: Batch[Written] | None = None
        self._progress = (0, 0)
        self._failed: list[Failed] = []
        self._news.connect(self._on_news)
        self._progressed.connect(self._on_progress)
        self._done.connect(self._on_done)
        self._preview.changed.connect(self.changed)

    # ---------- opening ----------

    def unavailable(self) -> str:
        """Why Identify by sound can't be used now ("" when it can): no AcoustID key."""
        return identify.unavailable(self._key())

    def open_songs(self, ids: Sequence[int]) -> None:
        """Any selection of songs (the Edit tags panel's): those songs."""
        self._load([int(i) for i in ids])

    def open_entries(self, entries: Sequence[Entry]) -> None:
        """Needs attention's (R2.8): the songs of its entries, an entry's or its group's."""
        self._load([e.song for e in entries if e.song is not None])

    def _load(self, ids: list[int]) -> None:
        if self._batch is not None or self._closed or not ids:
            log.info("identify by sound waits: a save goes on, or there is nothing to identify")
            return
        if self.unavailable():  # faded wherever it is offered: nothing is sent (A7.3)
            log.info("identify by sound: %s", self.unavailable())
            return
        self._stop()
        self._open, self._loading, self._ended = True, True, False
        self._songs, self._found, self._question, self._asked = (), {}, None, False
        self._status = self._message = self._problem = ""
        self._failed = []
        online = self.lookups.online() if self.lookups is not None else None
        self._options = tagging.Options(save_ids=online.save_mbids if online else True)
        ticket, read, root = self._ticket, self._read, self._root
        self._plan()

        def then(found: tuple[tagging.Song, ...] | None) -> None:
            if ticket != self._ticket or self._closed:
                return
            self._loading = False
            self._songs = found or ()
            if not self._songs:
                self._message = NOTHING if found is not None else "The songs couldn't be read"
            elif self.lookups is None:
                self._message = UNAVAILABLE
            else:
                self._question = identify.question(self.lookups.online())
                if self._question is None:
                    self._find()
            self.changed.emit()

        self._searcher.submit(("identify", id(self)), lambda: songs_of(read(), root, ids), then)
        self.changed.emit()

    # ---------- R16.2's question ----------

    @Slot()
    def allowLookups(self) -> None:  # noqa: N802
        """R16.2's Allow online lookups: the setting turned on and kept, then the run."""
        if self.lookups is None or self._question is None:
            return
        self.lookups.allow()
        self._question = identify.question(self.lookups.online())
        if self._question is None:
            self._find()
        self.changed.emit()

    @Slot()
    def openSettings(self) -> None:  # noqa: N802
        """R16.2's Settings…, for AcoustID or MusicBrainz switched off on its own."""
        self._question = None
        if self.lookups is not None:
            self.lookups.settings()
        self.close()

    @Slot()
    def notNow(self) -> None:  # noqa: N802
        """R16.2's Not now: nothing is sent, and the dialog closes."""
        self._question = None
        self.close()

    # ---------- identifying (R16.6), one file after another ----------

    @Slot()
    def findAgain(self) -> None:  # noqa: N802
        """Identify again, after a run failed or was stopped (answers kept in the cache aren't
        asked again, R16.8)."""
        if self._open and not self._finding and self._songs and self.lookups is not None:
            self._question = identify.question(self.lookups.online())
            if self._question is None:
                self._find()
            self.changed.emit()

    def _find(self) -> None:
        assert self.lookups is not None
        self._cancel.set()
        cancel = self._cancel = http.Cancel()
        self._finding, self._asked, self._ended = True, True, False
        self._found, self._message = {}, ""
        self._status = progress_of(0, len(self._songs), "fingerprinting",
                                   identify.name_of(self._songs[0].path))  # fmt: skip
        self._plan()
        ticket, client, emit = self._ticket, self.lookups.client, self._news.emit
        paths = [s.path for s in self._songs]
        fpcalc, run, key = self._fpcalc, self._run_fpcalc, self._key()

        def work() -> None:
            try:
                failure = identify.identified(
                    client, paths, fpcalc(), cancel,
                    each=lambda i, h: emit((ticket, "heard", (i, h))), run=run, key=key,
                    told=lambda i, what: emit((ticket, "status", (i, what))),
                )  # fmt: skip
            except Exception:  # noqa: BLE001  (a run that breaks says so, and is logged)
                log.exception("Identify by sound failed")
                failure = http.Failure(http.BROKEN, acoustid.HOST,
                                       "Identifying failed: the app log says why")  # fmt: skip
            emit((ticket, "end", failure))

        if self._finder is None:
            self._finder = ThreadPoolExecutor(1, thread_name_prefix="identify by sound")
        self._finder.submit(work)
        self.changed.emit()

    @Slot(object)
    def _on_news(self, news: tuple[Any, ...]) -> None:
        ticket, what, value = news
        if ticket != self._ticket or not self._open:
            return
        if what == "status":
            i, step = value
            name = identify.name_of(self._songs[i].path) if i < len(self._songs) else ""
            self._status = progress_of(i, len(self._songs), step, name)
        elif what == "heard":
            i, heard = value
            self._found[i] = heard
        else:
            failure: http.Failure | None = value
            self._finding, self._ended = False, True
            found = sum(h.found for h in self._found.values())
            self._status = found_text(found, len(self._songs))
            if failure is not None and failure.kind == http.CANCELLED:
                self._status = f"Stopped · {self._status}" if self._found else "Stopped"
            elif failure is not None:
                self._message = failure.text
            self._plan()
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        """Cancel while it identifies (R16.7): at once, fpcalc stopped too; what was found before
        stays in the preview, the rest "Not looked up"."""
        if self._finding:
            self._cancel.set()

    def _stop(self) -> None:
        self._cancel.set()
        self._ticket += 1
        self._finding = False

    # ---------- the options (R16.5.1) ----------

    @Slot(str, "QVariant")
    def setOption(self, name: str, value: Any) -> None:  # noqa: N802
        """R3.5's mode ("mode": "fill" or "correct") or one of R16.5.1's checkboxes, by its
        option's name; the preview follows."""
        if self._batch is not None:
            return
        if name == "mode":
            self._options = replace(self._options, fill_only=value == "fill")
        elif name in dict(CHECKS):
            self._options = replace(self._options, **{name: bool(value)})
        else:
            raise ValueError(f"no such option: {name}")
        self._plan()

    @Slot(str)
    def toggle(self, name: str) -> None:
        """One of R16.5.1's checkboxes clicked."""
        if name in dict(CHECKS):
            self.setOption(name, not getattr(self._options, name))

    def _plan(self) -> None:
        if self._ended and self._songs and self._found:
            done = identify.plan(self._songs, self._found, self._options)
            marks = [mark_of(w, t) for w, t in zip(done.words, done.details, strict=True)]
            self._preview.show(done.planned, self._undoable, (MATCH, [""] * len(marks)), marks,
                               done.checked)  # fmt: skip
        else:
            self._preview.show(Planned((), (), ()), self._undoable)
        self.changed.emit()

    # ---------- saving (R3.8, R4.7, R4.9) ----------

    @Slot()
    def save(self) -> None:
        """Save N files: the files checked written, one entry in the change history; Retry when
        files failed: those written again."""
        if self._batch is not None or not self._available() or self._write is None:
            return
        if self._failed:
            jobs = [f.job for f in self._failed]
        else:
            jobs = self._preview.jobs()
            if not jobs:
                return
            self._description = description_of(self._preview.fields(), len(jobs),
                                               self._options.save_ids)  # fmt: skip
        record = self._history.recording() if self._history is not None else None
        batch: Batch[Written] = Batch(jobs, self._write, self._progressed.emit, record=record,
                                      action=IDENTIFY, description=self._description)  # fmt: skip
        self._batch, self._progress, self._failed, self._problem = batch, (0, len(jobs)), [], ""
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="identify by sound save")
        self.changed.emit()
        self._executor.submit(self._save_all, batch, jobs)

    def _save_all(self, batch: Batch[Written], jobs: list[Job]) -> None:
        try:
            out = batch.run()
        except Exception as e:  # noqa: BLE001  (the batch fails its files, never itself; logged)
            log.exception("saving what was identified by sound failed")
            out = Outcome(failed=[Failed(j, f"it wasn't saved: {e}") for j in jobs])
        self._done.emit(out)

    @Slot(int, int, str)
    def _on_progress(self, done: int, total: int, _path: str) -> None:
        self._progress = (done, total)
        self.changed.emit()

    @Slot(object)
    def _on_done(self, out: Outcome[Written]) -> None:
        self._batch = None
        if out.saved and self._saved is not None:
            self._saved(out.saved)
        if self._history is not None:
            self._history.after_save(out)
        self._failed = list(out.failed)
        if self._failed:
            first = self._failed[0]
            name = first.job.path.replace("\\", "/").rpartition("/")[2]
            self._problem = f"{failed_text(len(self._failed))}: {name} {first.why}"
            self.changed.emit()
            return
        if not out.cancelled:
            self._closing()
        self.changed.emit()

    @Slot()
    def cancel(self) -> None:
        """Cancel: a save stops before its next file (what was saved stays, R16.7); a run stops
        at once; otherwise the dialog closes."""
        if self._batch is not None:
            self._batch.cancel()
        elif self._finding:
            self.stop()
        else:
            self.close()

    @Slot()
    def close(self) -> None:
        """×, Esc: the dialog closes, nothing saved; a run stops; a save going on goes on."""
        if self._batch is not None or not self._open:
            return
        self._closing()
        self.changed.emit()

    def _closing(self) -> None:
        self._stop()
        self._open = self._loading = self._shown_writable = self._ended = False
        self._songs, self._found, self._question = (), {}, None
        self._failed, self._message, self._status, self._problem = [], "", "", ""
        self._plan()

    # ---------- the tour, and closing ----------

    def go(
        self,
        step: Mapping[str, Any],
        run: fingerprint.Runner | None = None,
        key: str = "",
    ) -> None:
        """A tour's step (A1.6): {"identify": True} opens the dialog on Needs attention's files
        whose tags and path say nothing, fingerprinted by `run` and looked up with `key` (the
        tour's own, played back: never fpcalc or the network), shown as a root that can be
        written shows it (the tour's demo library is mounted read-only, and a tour saves
        nothing); without it the dialog is closed."""
        if not step.get("identify"):
            if self._open:
                self.close()
            return
        if run is not None:
            self._run_fpcalc, self._fpcalc = run, lambda: "fpcalc"
        if key:
            self._key = lambda: key
        self._load([e.song for e in attention.unnamed(self._read()) if e.song is not None])
        self._shown_writable = True
        self.changed.emit()

    def set_undoable(self, on: bool) -> None:
        """Keep a history of tag changes (R4.9), changed in Settings (R13.3)."""
        self._undoable = on and self._history is not None

    def shut(self) -> None:
        """For closing the window: a run stops, a save stops before its next file and is waited
        for; nothing starts after; what the threads held is let go (A1.3)."""
        self._closed = True
        self._stop()
        if self._batch is not None:
            self._batch.cancel()
        for pool in (self._finder, self._executor):
            if pool is not None:
                pool.shutdown(wait=True)
        self._finder = self._executor = None
        self._batch = None
        self._searcher.wait()
        self._saved = self._history = self._write = None
        self.lookups = None
        self._available = _gone

    # ---------- what QML reads ----------

    def _get_footer(self) -> str:
        if self._batch is not None:
            done, total = self._progress
            return progress_text(done, total) if total > FEW else "Saving…"
        if self._loading:
            return "Reading the songs…"
        if not self._ended or not self._found:
            return ""
        return counts_text(*self._preview.counts(), undoable=self._undoable)

    def _get_save_label(self) -> str:
        if self._failed:
            return f"Retry {plural(len(self._failed), 'file')}"
        return save_text(self._preview.counts()[0])

    def _get_save_later(self) -> str:
        """Why Save can't be pressed now ("" when it can); the root read-only is QML's
        (Library.writeNote, R1.5.2)."""
        if self._batch is not None:
            return "A save is going on"
        if not self._available():
            return NOT_THERE
        if self._failed:
            return ""
        if self._loading or self._finding:
            return "Identifying…"
        return "" if self._preview.chosen() else "Nothing to save"

    def _get_failed(self) -> dict[str, Any]:
        if not self._failed:
            return {}
        return {"title": failed_text(len(self._failed)),
                "rows": failed_rows(self._failed, self._root)}  # fmt: skip

    def _get_progress(self) -> float:
        """How far the run has come, 0 to 1."""
        return len(self._found) / len(self._songs) if self._songs else 0.0

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    loading = QtProperty(bool, lambda self: self._loading or self._finding, notify=changed)
    finding = QtProperty(bool, lambda self: self._finding, notify=changed)
    saving = QtProperty(bool, lambda self: self._batch is not None, notify=changed)
    ended = QtProperty(bool, lambda self: self._ended and bool(self._found), notify=changed)
    title = QtProperty(str, lambda self: TITLE, constant=True)
    about = QtProperty(str, lambda self: about_text(len(self._songs)) if self._songs else "",
                       notify=changed)  # fmt: skip
    modes = QtProperty(list, lambda self: modes_of(self._options), notify=changed)
    checks = QtProperty(list, lambda self: checks_of(self._options), notify=changed)
    preview = QtProperty(QObject, lambda self: self._preview, constant=True)
    progress = QtProperty(float, _get_progress, notify=changed)
    status = QtProperty(str, lambda self: self._status, notify=changed)
    message = QtProperty(str, lambda self: self._message, notify=changed)
    problem = QtProperty(str, lambda self: self._problem, notify=changed)
    question = QtProperty(dict, lambda self: question_view(self._question), notify=changed)
    sent = QtProperty(str, lambda self: identify.SENT if self._asked else identify.SENDS + ".",
                      notify=changed)  # fmt: skip
    footer = QtProperty(str, _get_footer, notify=changed)
    saveLabel = QtProperty(str, _get_save_label, notify=changed)
    saveLater = QtProperty(str, _get_save_later, notify=changed)
    failed = QtProperty(dict, _get_failed, notify=changed)
    shownWritable = QtProperty(bool, lambda self: self._shown_writable, notify=changed)
    canFindAgain = QtProperty(bool, lambda self: (
        self._open and not self._finding and self._question is None and bool(self._songs)
        and self.lookups is not None and bool(self._message)), notify=changed)  # fmt: skip


def _gone() -> bool:
    return False
