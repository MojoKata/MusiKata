"""Look up tags in the running app (R16.5, R16.5.1, R16.9, R16.2, R16.3, R16.7, T05-look-up-tags).

**Look up tags…** opens on an album: from its page (`openAlbum`), from the Edit tags panel when it
edits one album (`open_songs`: the album its songs are on), and from Needs attention's album
entries (`open`). Its songs are read off the GUI thread; then, unless R16.2's question comes first,
the album is looked up on a thread of its own with Find online…'s steps (online.covers.releases:
MusicBrainz's search, each release fetched and scored, A7.4), its progress said and Cancel stopping
it at once. The releases found are listed best first, each with its title, a line of its artist,
year, country, format, label and tracks (tagging.release_line), and its match's word in a pill
with the detail in its tooltip ("9 of 9 songs · lengths within 2 s", match.Score); the best is
chosen, and choosing another changes the preview.

The preview is Infer from path's (preview.Preview, PreviewTable.qml): a row per song, each value
the release changes with the old one struck through above the new, unchanged songs unchecked, the
songs the release doesn't hold listed apart with "Not on this release" and left alone, and the
song's length beside its track's in a last column (T05). Its options: Only fill empty tags or
Correct tags that differ (R3.5), Keep my genres (on), Save MusicBrainz ids (as Settings says,
R16.9: a song whose ids, read from its file, are missing or another release's is changed by them,
its row saying so in a line under its file, the ids in its tooltip), each changing the preview
(online.tagging.plan). **Save N files** writes the songs checked
through the batch, its entry in the change history kept first (R3.8, R4.7, R4.9), with its progress,
Cancel and Retry. The footer says what was sent and to whom (R16.3). A failure says which in
R16.7's words, and nothing changes. While the root is read-only (R1.5.2) Save waits, saying why
(QML's: Library.writeNote); looking up still works.

What the dialog says is decided here as plain data and text (`release_row`, `description_of`,
…), tested without a window; what a release makes of the songs is musikata_core.online.tagging's."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import attention, scanner
from musikata_core.attention import Entry
from musikata_core.online import covers, http, match, musicbrainz, tagging
from musikata_core.tags import Batch, Failed, Job, MusicBrainzIds, Outcome, TagReadError, Written
from musikata_core.tags import read as read_tags
from musikata_core.tags.tools import Planned

from .albumart import Lookups, album_titled, match_tone, question_view, target_of_songs
from .edittags import FEW, failed_rows, read_songs
from .history import LOOKUP, ChangeHistory
from .models import Searcher, plural
from .preview import Preview, failed_text, labels_text, progress_text, save_text

log = logging.getLogger(__name__)

TITLE = "Look up tags"
LENGTHS = "Length · on release"  # T05's last column
MODES = (("fill", "Only fill empty tags"), ("correct", "Correct tags that differ"))  # R3.5
CHECKS = (("keep_genres", "Keep my genres"), ("save_ids", "Save MusicBrainz ids"))  # R16.5.1
NOT_THERE = "Saving waits until the music folder is back"  # R2.10
NOT_ONE = "Look up tags works on one album: edit an album's songs"
UNAVAILABLE = "Online lookups aren't available in this MusiKata"


# ---------- what it says ----------


def title_of(album: str) -> str:
    """The dialog's title (T05): Look up tags · Tide Tables."""
    return f"{TITLE} · {album}" if album else TITLE


def about_text(songs: int) -> str:
    """The line under the title (T05): Releases on MusicBrainz that fit the 9 songs of this album.
    Nothing is written until you save."""
    return (f"Releases on MusicBrainz that fit the {plural(songs, 'song')} of this album. Nothing"
            " is written until you save.")  # fmt: skip


def release_row(scored: covers.Scored, chosen: bool) -> dict[str, Any]:
    """A release as the list shows it (R16.5, T05): its title, its line (tagging.release_line),
    its match's word in a pill with the detail in its tooltip and the pill's tone, and whether
    it is chosen."""
    score = scored.score
    return {"title": scored.release.title or "(no title)",
            "line": tagging.release_line(scored.release), "word": score.quality,
            "tip": score.text, "tone": match_tone(score.quality), "chosen": chosen}  # fmt: skip


def modes_of(options: tagging.Options) -> list[dict[str, Any]]:
    """R3.5's radio buttons, each its name, label and whether it is chosen."""
    return [{"name": name, "label": label, "chosen": options.fill_only == (name == "fill")}
            for name, label in MODES]  # fmt: skip


def checks_of(options: tagging.Options) -> list[dict[str, Any]]:
    """R16.5.1's checkboxes, each its option, label and whether it is on."""
    return [{"name": name, "label": label, "on": bool(getattr(options, name))}
            for name, label in CHECKS]  # fmt: skip


def counts_text(files: int, changes: int, undoable: bool = True) -> str:
    """R3.8's footer in T05's words: 3 files · 3 changes · Undo puts them back; what nothing will
    change says."""
    if not files:
        return "Nothing will change"
    then = "Undo puts them back" if undoable else "the change history is off: no Undo"
    return f"{plural(files, 'file')} · {plural(changes, 'change')} · {then}"


def description_of(fields: Sequence[str], songs: int) -> str:
    """What the save was, for the change history (R4.9): Look up tags: Artist, Year and
    MusicBrainz ids on 3 songs."""
    return f"{TITLE}: {labels_text(fields)} on {plural(songs, 'song')}"


@dataclass(frozen=True)
class Album:
    """What the dialog is open on: the album as it is looked up (covers.Asked: its album artist,
    title and songs), and its songs as Look up tags plans from them (tagging.Song), in the album's
    order; or why it can't be looked up (`why`)."""

    asked: covers.Asked | None = None
    songs: tuple[tagging.Song, ...] = ()
    why: str = ""


def ids_in(path: str) -> MusicBrainzIds:
    """The MusicBrainz ids the song at `path` holds now (R16.9), which the index doesn't keep;
    none when it can't be read (logged: its ids are then written as if it had none)."""
    try:
        return read_tags(path)[0].mbids
    except (OSError, TagReadError) as e:
        log.warning("couldn't read the MusicBrainz ids of %s: %s", path, e)
        return MusicBrainzIds()


def album_of(c: sqlite3.Connection, root: str, album_id: int) -> Album:
    """The album `album_id` as the index has it: its songs in disc and track order, their tags and
    lengths, and the MusicBrainz ids each file holds (`ids_in`); why not when it has no songs."""
    found = c.execute("SELECT title, artist FROM album WHERE id = ?", (album_id,)).fetchone()
    ids = [int(i) for (i,) in c.execute(
        f"SELECT id FROM song WHERE album_id = ? ORDER BY {attention.SONG_ORDER}", (album_id,)
    )]  # fmt: skip
    songs = read_songs(c, ids)
    if found is None or not songs:
        return Album(why="This album's songs aren't in the library any more")
    planned = tuple(
        tagging.Song(full, replace(s.tags, mbids=ids_in(full)), s.length)
        for s in songs
        for full in (scanner.full_path(root, s.path),)
    )
    heard = tuple(match.Song(s.tags.title or "", s.length) for s in songs)
    asked = covers.Asked(str(found[1] or ""), str(found[0] or ""), heard)
    return Album(asked, planned)


# ---------- the dialog ----------


class LookUpTags(QObject):
    """The Look up tags dialog (R16.5, T05) over the album read from the index on `read`, looked
    up with `lookups` (albumart.Lookups: the client, Settings' Online group, R16.2's buttons; None:
    it can't), saved by `write` as one entry in `history`, the songs written handed to `saved`.
    `undoable` says whether the history keeps its saves (R13.3); `available` whether the root is
    there (R2.10). The lookup runs on `finder`, a save on `executor` (threads of their own when
    None)."""

    changed = Signal()
    _looked = Signal(object)  # (ticket, what, …): the lookup's news, from its thread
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
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._read, self._write, self._history = root, read, write, history
        self.lookups, self._saved, self._available = lookups, saved, available
        self._undoable = undoable and history is not None
        self._executor, self._finder = executor, finder
        self._searcher = Searcher(self)
        self._preview = Preview(root, parent=self, noun="song")
        self._open = self._loading = self._finding = self._asked = self._closed = False
        self._shown_writable = False  # the tour's: as a writable root shows it (A1.6)
        self._ticket = 0
        self._cancel = http.Cancel()
        self._album = Album()
        self._question: covers.Question | None = None
        self._releases: list[covers.Scored] = []
        self._chosen = -1
        self._options = tagging.Options()
        self._status = self._message = self._problem = self._description = ""
        self._batch: Batch[Written] | None = None
        self._progress = (0, 0)
        self._failed: list[Failed] = []
        self._looked.connect(self._on_looked)
        self._progressed.connect(self._on_progress)
        self._done.connect(self._on_done)
        self._preview.changed.connect(self.changed)

    # ---------- opening ----------

    @Slot(int)
    def openAlbum(self, album_id: int) -> None:  # noqa: N802
        """An album's page (R16.5): that album."""
        root = self._root
        self._load(lambda c: album_of(c, root, album_id))

    def open_songs(self, ids: Sequence[int]) -> None:
        """The Edit tags panel's, when it edits one album: the album most of its songs are on."""
        wanted, root = [int(i) for i in ids], self._root

        def find(c: sqlite3.Connection) -> Album:
            target = target_of_songs(c, wanted, "")
            if target is None or target.album_id < 0:
                return Album(why=NOT_ONE)
            return album_of(c, root, target.album_id)

        self._load(find)

    def open(self, entry: Entry) -> None:
        """Needs attention's album entries (R2.8): the entry's album."""
        if entry.album is not None:
            self.openAlbum(entry.album)

    def _load(self, find: Callable[[sqlite3.Connection], Album]) -> None:
        if self._batch is not None or self._closed:
            log.info("look up tags waits: a save goes on")
            return
        self._stop()
        self._open, self._loading = True, True
        self._album, self._releases, self._chosen = Album(), [], -1
        self._question, self._asked = None, False
        self._status = self._message = self._problem = ""
        self._failed = []
        online = self.lookups.online() if self.lookups is not None else None
        self._options = tagging.Options(save_ids=online.save_mbids if online else True)
        ticket, read = self._ticket, self._read
        self._plan()

        def then(found: Album | None) -> None:
            if ticket != self._ticket or self._closed:
                return
            self._loading = False
            self._album = found if found is not None else Album(why="The songs couldn't be read")
            if self._album.why:
                self._message = self._album.why
            elif self.lookups is None:
                self._message = UNAVAILABLE
            else:
                self._question = tagging.question(self.lookups.online())
                if self._question is None:
                    self._find()
            self.changed.emit()

        self._searcher.submit(("look up tags", id(self)), lambda: find(read()), then)
        self.changed.emit()

    # ---------- R16.2's question ----------

    @Slot()
    def allowLookups(self) -> None:  # noqa: N802
        """R16.2's Allow online lookups: the setting turned on and kept, then the lookup."""
        if self.lookups is None or self._question is None:
            return
        self.lookups.allow()
        self._question = tagging.question(self.lookups.online())
        if self._question is None:
            self._find()
        self.changed.emit()

    @Slot()
    def openSettings(self) -> None:  # noqa: N802
        """R16.2's Settings…, for MusicBrainz switched off on its own: Settings at Online."""
        self._question = None
        if self.lookups is not None:
            self.lookups.settings()
        self.close()

    @Slot()
    def notNow(self) -> None:  # noqa: N802
        """R16.2's Not now: nothing is looked up, and the dialog closes."""
        self._question = None
        self.close()

    # ---------- looking up (A7.4) ----------

    @Slot()
    def findAgain(self) -> None:  # noqa: N802
        """Look up again, after a lookup failed or was stopped (answers kept in the cache aren't
        asked again, R16.8)."""
        if self._open and not self._finding and self._album.asked is not None and self.lookups:
            self._question = tagging.question(self.lookups.online())
            if self._question is None:
                self._find()
            self.changed.emit()

    def _find(self) -> None:
        assert self.lookups is not None and self._album.asked is not None
        self._cancel.set()
        cancel = self._cancel = http.Cancel()
        self._finding, self._asked, self._message = True, True, ""
        self._status = f"Asking {musicbrainz.HOST}…"
        ticket, client, asked, emit = self._ticket, self.lookups.client, self._album.asked, (
            self._looked.emit)  # fmt: skip

        def work() -> None:
            try:
                got = covers.releases(client, asked, cancel, lambda t: emit((ticket, "status", t)))
            except Exception:  # noqa: BLE001  (a lookup that breaks says so, and is logged)
                log.exception("Look up tags failed")
                got = http.failed(http.BROKEN, musicbrainz.HOST,
                                  "The lookup failed: the app log says why")  # fmt: skip
            emit((ticket, "end", got))

        if self._finder is None:
            self._finder = ThreadPoolExecutor(1, thread_name_prefix="look up tags")
        self._finder.submit(work)

    @Slot(object)
    def _on_looked(self, news: tuple[Any, ...]) -> None:
        ticket, what, value = news
        if ticket != self._ticket or not self._open:
            return
        if what == "status":
            self._status = str(value)
        else:
            got: http.Result[list[covers.Scored]] = value
            self._finding, self._status = False, ""
            if got.failure is not None:
                if got.failure.kind != http.CANCELLED:
                    self._message = got.failure.text
                else:
                    self._status = "Stopped"
            else:
                self._releases = list(got.value or ())
                self._chosen = 0 if self._releases else -1
                self._plan()
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        """Cancel while it looks up (R16.7): at once; nothing changes."""
        if self._finding:
            self._cancel.set()

    def _stop(self) -> None:
        self._cancel.set()
        self._ticket += 1
        self._finding = False

    # ---------- the release and the options (R16.5, R16.5.1) ----------

    @Slot(int)
    def choose(self, i: int) -> None:
        """Another release chosen: the preview follows."""
        if self._batch is None and 0 <= i < len(self._releases) and i != self._chosen:
            self._chosen = i
            self._plan()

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
        if 0 <= self._chosen < len(self._releases) and self._album.songs:
            looked = tagging.plan(self._album.songs, self._releases[self._chosen].release,
                                  self._options)  # fmt: skip
            self._preview.show(looked.planned, self._undoable, (LENGTHS, looked.lengths))
        else:
            self._preview.show(Planned((), (), ()), self._undoable)
        self.changed.emit()

    # ---------- saving (R3.8, R4.7, R4.9) ----------

    @Slot()
    def save(self) -> None:
        """Save N files: the songs checked written, one entry in the change history; Retry when
        files failed: those written again."""
        if self._batch is not None or not self._available() or self._write is None:
            return
        if self._failed:
            jobs = [f.job for f in self._failed]
        else:
            jobs = self._preview.jobs()
            if not jobs:
                return
            self._description = description_of(self._preview.fields(), len(jobs))
        record = self._history.recording() if self._history is not None else None
        batch: Batch[Written] = Batch(jobs, self._write, self._progressed.emit, record=record,
                                      action=LOOKUP, description=self._description)  # fmt: skip
        self._batch, self._progress, self._failed, self._problem = batch, (0, len(jobs)), [], ""
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="look up tags save")
        self.changed.emit()
        self._executor.submit(self._run, batch, jobs)

    def _run(self, batch: Batch[Written], jobs: list[Job]) -> None:
        try:
            out = batch.run()
        except Exception as e:  # noqa: BLE001  (the batch fails its files, never itself; logged)
            log.exception("saving tags looked up failed")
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
        """×, Esc: the dialog closes, nothing saved; a lookup stops; a save going on goes on."""
        if self._batch is not None or not self._open:
            return
        self._closing()
        self.changed.emit()

    def _closing(self) -> None:
        self._stop()
        self._open = self._loading = self._shown_writable = False
        self._album, self._releases, self._chosen, self._question = Album(), [], -1, None
        self._failed, self._message, self._status, self._problem = [], "", "", ""
        self._plan()

    # ---------- the tour, and closing ----------

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"lookUp": title} opens the dialog on the album titled so, shown
        as a root that can be written shows it (the tour's demo library is mounted read-only, and
        a tour saves nothing), as T05 draws it; without it the dialog is closed."""
        title = step.get("lookUp")
        if not title:
            if self._open:
                self.close()
            return
        self.openAlbum(album_titled(self._read(), str(title)))
        self._shown_writable = True
        self.changed.emit()

    def set_undoable(self, on: bool) -> None:
        """Keep a history of tag changes (R4.9), changed in Settings (R13.3)."""
        self._undoable = on and self._history is not None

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
        self._searcher.wait()
        self._saved = self._history = self._write = None
        self.lookups = None
        self._available = _gone

    # ---------- what QML reads ----------

    def _get_title(self) -> str:
        asked = self._album.asked
        return title_of(asked.title if asked is not None else "")

    def _get_about(self) -> str:
        return about_text(len(self._album.songs)) if self._album.songs else ""

    def _get_footer(self) -> str:
        if self._batch is not None:
            done, total = self._progress
            return progress_text(done, total) if total > FEW else "Saving…"
        if self._loading:
            return "Reading the songs…"
        if not self._releases:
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
            return "Looking up…"
        return "" if self._preview.chosen() else "Nothing to save"

    def _get_failed(self) -> dict[str, Any]:
        if not self._failed:
            return {}
        return {"title": failed_text(len(self._failed)),
                "rows": failed_rows(self._failed, self._root)}  # fmt: skip

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    loading = QtProperty(bool, lambda self: self._loading or self._finding, notify=changed)
    finding = QtProperty(bool, lambda self: self._finding, notify=changed)
    saving = QtProperty(bool, lambda self: self._batch is not None, notify=changed)
    title = QtProperty(str, _get_title, notify=changed)
    about = QtProperty(str, _get_about, notify=changed)
    releases = QtProperty(list, lambda self: [release_row(r, i == self._chosen)
                          for i, r in enumerate(self._releases)], notify=changed)  # fmt: skip
    modes = QtProperty(list, lambda self: modes_of(self._options), notify=changed)
    checks = QtProperty(list, lambda self: checks_of(self._options), notify=changed)
    preview = QtProperty(QObject, lambda self: self._preview, constant=True)
    status = QtProperty(str, lambda self: self._status, notify=changed)
    message = QtProperty(str, lambda self: self._message, notify=changed)
    problem = QtProperty(str, lambda self: self._problem, notify=changed)
    question = QtProperty(dict, lambda self: question_view(self._question), notify=changed)
    sent = QtProperty(str, lambda self: tagging.SENT if self._asked else tagging.SENDS + ".",
                      notify=changed)  # fmt: skip
    footer = QtProperty(str, _get_footer, notify=changed)
    saveLabel = QtProperty(str, _get_save_label, notify=changed)
    saveLater = QtProperty(str, _get_save_later, notify=changed)
    failed = QtProperty(dict, _get_failed, notify=changed)
    shownWritable = QtProperty(bool, lambda self: self._shown_writable, notify=changed)
    canFindAgain = QtProperty(bool, lambda self: (
        self._open and not self._finding and not self._releases and self._question is None
        and self._album.asked is not None and bool(self._message or self._status)),
        notify=changed)  # fmt: skip


def _gone() -> bool:
    return False
