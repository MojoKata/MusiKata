"""Lyrics found online in the running app (R17.4, R16.2, R16.3, R16.7, R4.9).

**Find online…** (`FindLyrics`): Now Playing's lyrics view opens it on the song shown (R17.3,
R17.3.1). It asks LRCLIB for the song's artist, title, album and length, `get` first and `search`
when that has nothing (musikata_core.online.lyrics, A7.6), on a thread of its own, and lists what
it has: timed versions first, each with its kind in a pill (the detail in its tooltip), its
length and its first lines; LRCLIB's instrumental shown as such. Save keeps the chosen one where
Settings says (R13.11) through 8.4's save (lyrics.jobs_of), as one batch whose change history
entry is written first, so Undo puts it back (R4.9).

**Find lyrics** (`AlbumLyrics`): an album's ⋯ menu. Its songs are read off the GUI thread, those
with lyrics of their own left out; the rest are looked up one after another through the client's
pace, never in parallel (A7.2), a row each with its title, what was found (its kind and first
line) or "Not found", and a checkbox, on where found. The progress shows, and Cancel stops at
once; the rows found stay, and Find again looks up the rest. Save writes the checked ones in one
undoable change, with progress, Cancel (what was saved stays, R16.7), the files that failed and
Retry.

Both say what is sent and to whom in their footers (R16.3), ask R16.2's question while lookups
are off (covers.question's, in lyrics' words), and say a failure in R16.7's words, nothing
changed; no network or no answer stops an album's lookup. While the root is read-only (R1.5.2)
Save waits, saying why (QML: Library.writeNote); finding still runs. What a row and the dialogs
say are plain functions (`version_view`, `row_view`, …), tested without a window."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import art, scanner
from musikata_core.online import http, lrclib
from musikata_core.online import lyrics as found_online
from musikata_core.online.covers import Question
from musikata_core.online.lyrics import Asked, Version
from musikata_core.tags import Batch, Failed, Job, Outcome, Written

from .albumart import Lookups, album_titled, question_view
from .coversonline import STOPS
from .edittags import FEW, failed_rows
from .history import LYRICS, ChangeHistory, kept_trash
from .lyrics import NO_LOOKUPS, NOT_HERE, NOT_THERE, Loaded, jobs_of, load
from .models import plural, time_text
from .preview import failed_text, progress_text

log = logging.getLogger(__name__)

SONG_TITLE = "Find lyrics online"
ALBUM_TITLE = "Find lyrics"
# an album's row's state
WAITING, LOOKING, FOUND, NONE = "waiting", "looking", "found", "none"
NOT_FOUND = "Not found"
NO_WORDS = "No words; saving it marks the song instrumental"  # an instrumental's lines (R17.2)
# a kind's pill's tone (Chip.qml): timed lyrics, which follow the song, stand out
TONES = {found_online.TIMED: "accent", found_online.PLAIN: "quiet",
         found_online.INSTRUMENTAL: "quiet"}  # fmt: skip
FAILED = "The lookup failed: the app log says why"


# ---------- what they say (plain) ----------


def asked_text(asked: Asked | None) -> str:
    """The song looked up, under the dialog's title: Signal Fires · Lumen Drift · Glass Harbor ·
    4:18."""
    if asked is None:
        return ""
    parts = (asked.title or "Untitled", asked.artist, asked.album, time_text(asked.length))
    return " · ".join(p for p in parts if p)


def version_view(version: Version, chosen: bool) -> dict[str, Any]:
    """A version as the dialog lists it: its kind's pill and tooltip, the song and artist it is
    LRCLIB's of, its album and length, its first lines (NO_WORDS for an instrumental), and
    whether it is the one chosen."""
    found = version.found
    title = " · ".join(p for p in (found.title, found.artist) if p)
    detail = " · ".join(p for p in (found.album, time_text(found.length)) if p)
    lines = "\n".join(version.first) if version.first else NO_WORDS
    return {"word": version.kind, "tone": TONES[version.kind], "tip": version.tip,
            "title": title or "Untitled", "detail": detail, "lines": lines,
            "chosen": chosen}  # fmt: skip


def found_text(n: int) -> str:
    """What Find online… came to: Found 3 versions on lrclib.net."""
    return f"Found {plural(n, 'version')} on {lrclib.HOST}"


def song_description(title: str) -> str:
    """What the save was, for the change history: Lyrics found online for Signal Fires."""
    return f"Lyrics found online for {title or 'a song'}"


def under(root: str, path: str) -> bool:
    """Whether `path` is a file under the music root: only a song of the library can have lyrics
    saved."""
    top = os.path.normcase(os.path.abspath(root))
    return os.path.normcase(os.path.abspath(path)).startswith(top.rstrip(os.sep) + os.sep)


@dataclass(frozen=True)
class Row:
    """A song of Find lyrics: its whole path, its title, its lyrics as read (none: why it is
    listed), what the lookup has come to (`state`: waiting, looking, found, none) and why there is
    none, the version found, and its checkbox."""

    path: str
    title: str
    loaded: Loaded = field(repr=False)
    state: str = WAITING
    why: str = ""
    version: Version | None = field(default=None, repr=False)
    checked: bool = False


def with_found(row: Row, got: http.Result[list[Version]]) -> Row:
    """The row once its song has been looked up: the best version found, checked; or why there
    is none ("Not found" when LRCLIB has nothing)."""
    if got.failure is not None:
        why = NOT_FOUND if got.failure.kind == http.NOT_FOUND else got.failure.text
        return replace(row, state=NONE, why=why, version=None, checked=False)
    assert got.value
    return replace(row, state=FOUND, why="", version=got.value[0], checked=True)


def row_view(row: Row) -> dict[str, Any]:
    """A row as QML shows it: the song, what was found (its first line) or why none, its kind's
    pill and tooltip, and the checkbox (only for a version found)."""
    version = row.version if row.state == FOUND else None
    found = {WAITING: "Waiting", LOOKING: "Looking…", NONE: row.why}.get(row.state, "")
    if version is not None:
        found = version.first[0] if version.first else NO_WORDS
    return {
        "title": row.title or os.path.basename(row.path), "state": row.state, "foundText": found,
        "word": version.kind if version is not None else "",
        "tone": TONES[version.kind] if version is not None else "",
        "tip": version.tip if version is not None else "", "checked": row.checked,
        "checkable": version is not None,
    }  # fmt: skip


def looking_text(at: int, total: int, title: str) -> str:
    """The lookup's progress: Looking up 2 of 9 songs: Neap Tide…"""
    return f"Looking up {at:,} of {plural(total, 'song')}: {title}…"


def summary_text(rows: Sequence[Row], stopped: bool) -> str:
    """What the lookup came to: Found lyrics for 7 of 9 songs; Stopped after 3 of 9 songs."""
    done = sum(r.state in (FOUND, NONE) for r in rows)
    found = sum(r.state == FOUND for r in rows)
    if stopped:
        return f"Stopped after {done:,} of {plural(len(rows), 'song')}"
    return f"Found lyrics for {found:,} of {plural(len(rows), 'song')}"


def save_label(checked: int) -> str:
    """Save's button: Save 7 songs."""
    return f"Save {plural(checked, 'song')}" if checked else "Save"


def album_description(checked: int, album: str) -> str:
    """What the save was, for the change history: Find lyrics: 7 songs of Glass Harbor."""
    return f"Find lyrics: {plural(checked, 'song')}" + (f" of {album}" if album else "")


def all_have_text(album: str) -> str:
    """When every song of the album has lyrics already: nothing is looked up."""
    return f"Every song of {album or 'this album'} has lyrics"


def album_songs(c: sqlite3.Connection, album_id: int) -> tuple[str, list[tuple[str, str]]]:
    """An album's title and its songs in its order, each (path under the root, title)."""
    r = c.execute("SELECT title FROM album WHERE id = ?", (album_id,)).fetchone()
    songs = c.execute("SELECT path, title FROM song WHERE album_id = ? ORDER BY disc, track, path",
                      (album_id,)).fetchall()  # fmt: skip
    return (str(r[0]) if r is not None else ""), [(str(p), str(t or "")) for p, t in songs]


# ---------- what both dialogs share ----------


class _Finding(QObject):
    """What Find online… and Find lyrics share: R16.2's question, the lookup's ticket and Cancel,
    the save through the batch (R4.7: its progress, Cancel, the files that failed and Retry) as
    one entry of `history`, whose message it says (R4.9); `saved` is told of the songs written;
    `setting` says where saved lyrics go (R13.11), `available` whether the root is there (R2.10),
    `legacy` the system's encoding an `.lrc` is read in, `read` how a song's lyrics are read
    (lyrics.load). The lookup runs on `finder`, a save on `executor` (threads of their own when
    None)."""

    changed = Signal()
    _progressed = Signal(int, int, str)
    _done = Signal(object)

    def __init__(
        self,
        root: str,
        write: Callable[[Job], Written],
        history: ChangeHistory | None = None,
        lookups: Lookups | None = None,
        saved: Callable[[Sequence[Written]], object] | None = None,
        trash: art.Trash = art.to_trash_at,
        setting: Callable[[], str] = lambda: "lrc",
        available: Callable[[], bool] = lambda: True,
        legacy: str = "cp1252",
        read: Callable[[str, str], Loaded] = load,
        executor: Executor | None = None,
        finder: Executor | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._write, self._history, self.lookups = root, write, history, lookups
        self._saved, self._trash, self._setting = saved, trash, setting
        self._available, self._legacy, self._read = available, legacy, read
        self._executor, self._finder = executor, finder
        self._open = self._finding = self._closed = self._asked = False
        self._shown_writable = False  # the tour's: as a writable root shows it
        self._ticket = 0
        self._cancel = http.Cancel()
        self._question: Question | None = None
        self._message = self._status = self._description = ""
        self._batch: Batch[Written | art.ImageWritten] | None = None
        self._progress = (0, 0)
        self._failed: list[Failed] = []
        self._progressed.connect(self._on_progress)
        self._done.connect(self._on_done)

    # ---------- asking (R16.2) ----------

    def _ask(self) -> None:
        """The lookup, or R16.2's question first while lookups are off."""
        self._question = None
        if self.lookups is None:
            self._message = NO_LOOKUPS
            return
        self._question = found_online.question(self.lookups.online())
        if self._question is None:
            self._find()

    def _find(self) -> None:  # pragma: no cover  (each dialog's own)
        raise NotImplementedError

    @Slot()
    def allowLookups(self) -> None:  # noqa: N802
        """R16.2's Allow online lookups: the setting turned on and kept, then the lookup."""
        if self.lookups is None or self._question is None:
            return
        self.lookups.allow()
        self._ask()
        self.changed.emit()

    @Slot()
    def openSettings(self) -> None:  # noqa: N802
        """R16.2's Settings…, for LRCLIB switched off on its own: Settings at Online."""
        if self.lookups is not None:
            self._question = None
            self.lookups.settings()
            self.close()

    @Slot()
    def notNow(self) -> None:  # noqa: N802
        """R16.2's Not now: nothing is looked up, and the dialog closes."""
        self._question = None
        self.close()

    def _next(self) -> tuple[int, http.Cancel]:
        """A new lookup's ticket and Cancel."""
        self._ticket += 1
        self._cancel = http.Cancel()
        self._finding, self._asked, self._message = True, True, ""
        return self._ticket, self._cancel

    def _submit_find(self, work: Callable[[], None], name: str) -> None:
        if self._finder is None:
            self._finder = ThreadPoolExecutor(1, thread_name_prefix=name)
        self._finder.submit(work)

    @Slot()
    def stop(self) -> None:
        """Cancel while it looks up (R16.7): it stops at once; what was found stays."""
        if self._finding:
            self._cancel.set()

    def _stop(self) -> None:
        self._cancel.set()
        self._ticket += 1
        self._finding = False

    # ---------- saving (R4.7, R4.9) ----------

    def _start(self, jobs: list[Job]) -> None:
        record = self._history.recording() if self._history is not None else None
        batch: Batch[Written | art.ImageWritten] = Batch(
            jobs, art.writer(self._write, kept_trash(self._history, self._trash)),
            self._progressed.emit, record=record,
            action=LYRICS, description=self._description,
        )  # fmt: skip
        self._batch, self._progress, self._failed, self._message = batch, (0, len(jobs)), [], ""
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="lyrics found save")
        self._executor.submit(self._run, batch, jobs)
        self.changed.emit()

    def _run(self, batch: Batch[Written | art.ImageWritten], jobs: list[Job]) -> None:
        try:
            out = batch.run()
        except Exception as e:  # noqa: BLE001  (the batch fails its files, never itself; logged)
            log.exception("saving lyrics found online failed")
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
        if not self._failed and not out.cancelled and not self._closed:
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

    def _can_save_here(self) -> str:
        """Why nothing can be saved now ("" when it can): a save going on, a lookup, the root not
        there (R2.10); the root read-only is QML's (Library.writeNote, R1.5.2)."""
        if self._batch is not None:
            return "Saving…"
        if self._finding:
            return "Finding lyrics…"
        return "" if self._available() else NOT_THERE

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
            self._reset()
        self.changed.emit()

    def _reset(self) -> None:
        self._failed, self._message, self._status = [], "", ""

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

    # ---------- what QML reads ----------

    def _save_progress(self) -> dict[str, Any] | None:
        if self._batch is None:
            return None
        done, total = self._progress
        if total <= FEW:
            return {"text": "Saving…", "fraction": 0}
        return {"text": progress_text(done, total), "fraction": done / total}

    def _get_failed(self) -> dict[str, Any]:
        if not self._failed:
            return {}
        return {"title": failed_text(len(self._failed)),
                "rows": failed_rows(self._failed, self._root)}  # fmt: skip

    # what each dialog says (its own, in FindLyrics and AlbumLyrics); one set of properties here,
    # where `changed` is: PySide's metaobject of a subclass breaks on a property whose notify is a
    # signal of its base
    def _get_title(self) -> str:
        return ""

    def _get_about(self) -> str:
        return ""

    def _get_versions(self) -> list[dict[str, Any]]:
        return []

    def _get_rows(self) -> list[dict[str, Any]]:
        return []

    def _get_sent(self) -> str:
        return ""

    def _get_save_label(self) -> str:
        return "Save"

    def _get_save_later(self) -> str:
        return ""

    def _get_progress(self) -> dict[str, Any]:
        return {}

    def _get_can_find_again(self) -> bool:
        return False

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    finding = QtProperty(bool, lambda self: self._finding, notify=changed)
    saving = QtProperty(bool, lambda self: self._batch is not None, notify=changed)
    status = QtProperty(str, lambda self: self._status, notify=changed)
    message = QtProperty(str, lambda self: self._message, notify=changed)
    question = QtProperty(dict, lambda self: question_view(self._question), notify=changed)
    failed = QtProperty(dict, _get_failed, notify=changed)
    shownWritable = QtProperty(bool, lambda self: self._shown_writable, notify=changed)
    title = QtProperty(str, lambda self: self._get_title(), notify=changed)
    about = QtProperty(str, lambda self: self._get_about(), notify=changed)
    versions = QtProperty(list, lambda self: self._get_versions(), notify=changed)  # FindLyrics'
    rows = QtProperty(list, lambda self: self._get_rows(), notify=changed)  # AlbumLyrics'
    sent = QtProperty(str, lambda self: self._get_sent(), notify=changed)
    saveLabel = QtProperty(str, lambda self: self._get_save_label(), notify=changed)
    saveLater = QtProperty(str, lambda self: self._get_save_later(), notify=changed)
    progress = QtProperty(dict, lambda self: self._get_progress(), notify=changed)
    canFindAgain = QtProperty(bool, lambda self: self._get_can_find_again(), notify=changed)


def _gone() -> bool:
    return False


# ---------- Find online… (R17.4) ----------


class FindLyrics(_Finding):
    """Find online… in Now Playing's lyrics view (R17.4): the versions LRCLIB has for one song,
    one chosen, Save keeping it where Settings says (R13.11). `shown` gives the whole path of the
    song Now Playing shows (Lyrics' Find online… opens it with it, `open`)."""

    _loaded = Signal(object)  # (ticket, Loaded)
    _looked = Signal(object)  # (ticket, Result of the versions)

    def __init__(self, *args: Any, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self._path = ""
        self._song: Loaded | None = None
        self._versions: list[Version] = []
        self._chosen = 0
        self._loaded.connect(self._on_loaded)
        self._looked.connect(self._on_looked)

    def open(self, path: str) -> None:
        """Find online… on the song at the whole path `path`: looked up at once, or R16.2's
        question first while lookups are off."""
        if self._batch is not None:
            log.info("find lyrics online waits: a save goes on")
            return
        self._stop()
        self._open, self._path, self._song, self._asked = True, path, None, False
        self._versions, self._chosen = [], 0
        self._reset()
        self._ask()
        self.changed.emit()

    def _find(self) -> None:
        assert self.lookups is not None
        ticket, cancel = self._next()
        path, legacy, read, client = self._path, self._legacy, self._read, self.lookups.client
        known = self._song
        self._status = f"Asking {lrclib.HOST}…"

        def work() -> None:
            try:
                song = known if known is not None else read(path, legacy)
                self._loaded.emit((ticket, song))
                if song.song is None:
                    self._looked.emit(
                        (
                            ticket,
                            http.failed(
                                http.BROKEN, lrclib.HOST, "This song's tags couldn't be read"
                            ),
                        )
                    )
                    return  # fmt: skip
                self._looked.emit((ticket, found_online.find(client, song.song, cancel)))
            except Exception:  # noqa: BLE001  (a lookup that breaks says so, and is logged)
                log.exception("Find lyrics online failed")
                self._looked.emit((ticket, http.failed(http.BROKEN, lrclib.HOST, FAILED)))

        self._submit_find(work, "find lyrics")

    @Slot(object)
    def _on_loaded(self, got: tuple[int, Loaded]) -> None:
        ticket, song = got
        if ticket == self._ticket:
            self._song = song
            self.changed.emit()

    @Slot(object)
    def _on_looked(self, got: tuple[int, http.Result[list[Version]]]) -> None:
        ticket, result = got
        if ticket != self._ticket:
            return
        self._finding = False
        if result.failure is not None:
            self._versions, self._status = [], ""
            if result.failure.kind != http.CANCELLED:
                self._message = result.failure.text
        else:
            assert result.value is not None
            self._versions, self._chosen = result.value, 0
            self._status = found_text(len(result.value))
        self.changed.emit()

    @Slot()
    def findAgain(self) -> None:  # noqa: N802
        """Find again, after a lookup stopped or failed (answers kept aren't asked again,
        R16.8)."""
        if self._open and not self._finding and self._batch is None:
            self._ask()
            self.changed.emit()

    @Slot(int)
    def choose(self, i: int) -> None:
        """A version chosen, its radio button."""
        if 0 <= i < len(self._versions) and self._batch is None:
            self._chosen = i
            self.changed.emit()

    @Slot()
    def save(self) -> None:
        """Save: the version chosen written where R13.11's setting says (lyrics.jobs_of: its
        `.lrc`, its tags, or both), one entry in the change history (R4.9); the dialog closes once
        done, or lists what failed, with Retry."""
        if self._get_save_later() or self._song is None or not self._versions:
            return
        version = self._versions[self._chosen]
        jobs = jobs_of(self._setting(), version.text, self._song)
        if not jobs:
            self.close()
            return
        title = self._song.song.title if self._song.song is not None else ""
        self._description = song_description(title or os.path.basename(self._path))
        self._start(jobs)

    def go(self, step: dict[str, Any], shown: str) -> None:
        """A tour's step (A1.6): {"findLyrics": True} opens Find online… on the song shown (its
        whole path, `shown`), as a root that can be written shows it (the tour's demo library is
        mounted read-only, and a tour saves nothing)."""
        if not step.get("findLyrics"):
            if self._open:
                self.close()
            return
        self.open(shown)
        self._shown_writable = True
        self.changed.emit()

    def _reset(self) -> None:
        super()._reset()
        if not self._open:
            self._versions, self._song = [], None

    # ---------- what QML reads ----------

    def _get_save_later(self) -> str:
        """Why Save can't be pressed now ("" when it can)."""
        later = self._can_save_here()
        if later:
            return later
        if not under(self._root, self._path):
            return NOT_HERE
        return "" if self._versions and self._song is not None else "Nothing found to save"

    def _get_progress(self) -> dict[str, Any]:
        saving = self._save_progress()
        if saving is not None:
            return saving
        if self._finding:
            return {"text": self._status, "fraction": 0}
        return {}

    def _get_title(self) -> str:
        return SONG_TITLE

    def _get_about(self) -> str:
        return asked_text(self._song.song if self._song is not None else None)

    def _get_versions(self) -> list[dict[str, Any]]:
        return [version_view(v, i == self._chosen) for i, v in enumerate(self._versions)]

    def _get_sent(self) -> str:
        return found_online.SENT if self._asked else found_online.SENDS + "."

    def _get_can_find_again(self) -> bool:
        return (
            self._open and not self._finding and self._asked and not self._versions
            and self._question is None
        )  # fmt: skip


# ---------- Find lyrics, for an album (R17.4) ----------


class AlbumLyrics(_Finding):
    """An album's Find lyrics (R17.4): its songs without lyrics looked up one after another, a
    row each, the checked ones saved in one change. `index` gives this thread's reading connection
    to the root's index."""

    _listed = Signal(object)  # (ticket, album title, rows)
    _at = Signal(object)  # (ticket, row)
    _found = Signal(object)  # (ticket, row, Result)
    _ended = Signal(object)  # (ticket, why it stopped: "" when it ran to its end)

    def __init__(
        self, root: str, index: Callable[[], sqlite3.Connection], *args: Any, **kw: Any
    ) -> None:
        super().__init__(root, *args, **kw)
        self._index = index
        self._album_id = -1
        self._album = ""
        self._rows: list[Row] = []
        self._listing = False
        self._at_row = -1
        self._listed.connect(self._on_listed)
        self._at.connect(self._on_at)
        self._found.connect(self._on_found)
        self._ended.connect(self._on_ended)

    @Slot(int)
    def openAlbum(self, album_id: int) -> None:  # noqa: N802
        """Find lyrics on the album: its songs read, those without lyrics looked up, or R16.2's
        question first while lookups are off."""
        if self._batch is not None:
            log.info("find lyrics waits: a save goes on")
            return
        self._stop()
        self._open, self._album_id, self._asked = True, album_id, False
        self._rows, self._album, self._listing, self._at_row = [], "", False, -1
        self._reset()
        self._ask()
        self.changed.emit()

    def _find(self) -> None:
        assert self.lookups is not None
        ticket, cancel = self._next()
        client, read, legacy, index = self.lookups.client, self._read, self._legacy, self._index
        root, album_id = self._root, self._album_id
        listed = list(self._rows) if self._rows else None
        if listed is None:
            self._listing = True
        else:
            for i, r in enumerate(self._rows):
                if r.state != FOUND:
                    self._rows[i] = replace(r, state=WAITING, why="")

        def work() -> None:
            try:
                rows = listed
                if rows is None:
                    album, songs = album_songs(index(), album_id)
                    rows = []
                    for rel, title in songs:
                        if cancel.is_set():
                            break
                        loaded = read(scanner.full_path(root, rel), legacy)
                        if loaded.found is None:  # only songs that have none (R17.4)
                            rows.append(Row(loaded.path, title, loaded))
                    self._listed.emit((ticket, album, rows))
                look(rows)
            except Exception:  # noqa: BLE001  (a lookup that breaks says so, and is logged)
                log.exception("Find lyrics failed")
                self._ended.emit((ticket, FAILED))

        def look(rows: list[Row]) -> None:
            for i, row in enumerate(rows):
                if cancel.is_set():
                    break
                if row.state == FOUND:
                    continue
                self._at.emit((ticket, i))
                song = row.loaded.song
                if song is None:
                    got: http.Result[list[Version]] = http.failed(
                        http.BROKEN, lrclib.HOST, "Its tags couldn't be read"
                    )
                else:
                    got = found_online.find(client, song, cancel)
                if got.failure is not None:
                    if got.failure.kind == http.CANCELLED:
                        break
                    if got.failure.kind in STOPS:
                        self._ended.emit((ticket, got.failure.text))
                        return
                self._found.emit((ticket, i, got))
            self._ended.emit((ticket, "Stopped" if cancel.is_set() else ""))

        self._submit_find(work, "find lyrics")

    @Slot(object)
    def _on_listed(self, got: tuple[int, str, list[Row]]) -> None:
        ticket, album, rows = got
        if ticket != self._ticket:
            return
        self._listing, self._album, self._rows = False, album, rows
        self.changed.emit()

    @Slot(object)
    def _on_at(self, got: tuple[int, int]) -> None:
        ticket, i = got
        if ticket != self._ticket or not 0 <= i < len(self._rows):
            return
        self._rows[i] = replace(self._rows[i], state=LOOKING)
        self._at_row = i
        self.changed.emit()

    @Slot(object)
    def _on_found(self, got: tuple[int, int, http.Result[list[Version]]]) -> None:
        ticket, i, result = got
        if ticket != self._ticket or not 0 <= i < len(self._rows):
            return
        self._rows[i] = with_found(self._rows[i], result)
        self.changed.emit()

    @Slot(object)
    def _on_ended(self, got: tuple[int, str]) -> None:
        ticket, why = got
        if ticket != self._ticket:
            return
        self._finding, self._listing, self._at_row = False, False, -1
        for i, r in enumerate(self._rows):  # those it didn't come to wait for Find again
            if r.state in (WAITING, LOOKING):
                self._rows[i] = replace(r, state=WAITING)
        if not self._rows and not why:
            self._status, self._message = "", all_have_text(self._album)
        else:
            self._status = summary_text(self._rows, bool(why))
            self._message = "" if why in ("", "Stopped") else why
        self.changed.emit()

    @Slot()
    def findAgain(self) -> None:  # noqa: N802
        """Find again, after a lookup stopped: the songs not found yet, looked up again (answers
        kept in the cache aren't asked again, R16.8)."""
        if self._open and not self._finding and self._batch is None:
            self._ask()
            self.changed.emit()

    @Slot(int)
    def toggle(self, i: int) -> None:
        """A row's checkbox, for lyrics found."""
        if 0 <= i < len(self._rows) and self._rows[i].state == FOUND and self._batch is None:
            self._rows[i] = replace(self._rows[i], checked=not self._rows[i].checked)
            self.changed.emit()

    def _checked(self) -> list[Row]:
        return [r for r in self._rows if r.checked and r.state == FOUND and r.version is not None]

    @Slot()
    def save(self) -> None:
        """Save: each checked song's lyrics written where R13.11's setting says (lyrics.jobs_of),
        in one batch and one entry of the change history (R4.9)."""
        rows = self._checked()
        if self._get_save_later() or not rows:
            return
        setting = self._setting()
        jobs: list[Job] = []
        for row in rows:
            assert row.version is not None
            jobs += jobs_of(setting, row.version.text, row.loaded)
        self._description = album_description(len(rows), self._album)
        self._start(jobs)

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"albumLyrics": "Glass Harbor"} opens Find lyrics on that album,
        as a root that can be written shows it (the tour's demo library is mounted read-only, and
        a tour saves nothing)."""
        title = step.get("albumLyrics")
        if not title:
            if self._open:
                self.close()
            return
        self.openAlbum(album_titled(self._index(), str(title)))
        self._shown_writable = True
        self.changed.emit()

    def _reset(self) -> None:
        super()._reset()
        if not self._open:
            self._rows = []

    # ---------- what QML reads ----------

    def _get_save_later(self) -> str:
        later = self._can_save_here()
        if later:
            return later
        return "" if self._checked() else "Check a song to save its lyrics"

    def _get_progress(self) -> dict[str, Any]:
        saving = self._save_progress()
        if saving is not None:
            return saving
        if self._listing:
            return {"text": "Reading the album's songs…", "fraction": 0}
        if self._finding and self._rows:
            at = max(self._at_row, 0)
            return {"text": looking_text(at + 1, len(self._rows), self._rows[at].title),
                    "fraction": at / len(self._rows)}  # fmt: skip
        return {}

    def _get_about(self) -> str:
        what = "songs without lyrics, looked up on LRCLIB; what's found is checked"
        return f"{self._album}: its {what}" if self._album else f"The album's {what}"

    def _get_title(self) -> str:
        return ALBUM_TITLE

    def _get_rows(self) -> list[dict[str, Any]]:
        return [row_view(r) for r in self._rows]

    def _get_sent(self) -> str:
        return found_online.SENT_MANY if self._asked else found_online.SENDS + "."

    def _get_save_label(self) -> str:
        return save_label(len(self._checked()))

    def _get_can_find_again(self) -> bool:
        return (
            not self._finding
            and any(r.state == WAITING for r in self._rows)
            and self._question is None
        )
