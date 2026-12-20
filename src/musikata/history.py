"""The change history in the running app (R4.9, R4.9.1, R6.7): the root's entries read into the
index at start (the old ones removed first, A3.5) and again when the watcher sees the history
folder change, another computer's included; ⋮ › **Change history**, a panel docked on the right
(as L03's Edit tags panel) listing the entries by day, each with the files it touched and the
computer that saved it, undoing any entry, or any file of it; Ctrl+Z / ⌘Z undoing the most recent
entry still in effect; and the message that follows a save or an undo, with **Undo** (R6.7). A
change kept outside the history, a playlist's songs added (R8.5), offers an Undo of its own in the
message (`offer`), which Ctrl+Z does too while the message shows.

Undo reads the entry and plans it on a thread of its own (history.plan): a file changed since
(R4.9.1) stops it for the question, which says what undoing would lose, file by file, and takes
the answer (overwrite them, skip them, or cancel); then the old values are written as another save
(history.undo), recorded as an entry when the history is on, the rows of the files written updated
in the index (`saved`, Library.saved), and the message says what was undone. One undo at a time.

What the panel, the question and the message say is decided here as plain data and text
(`view_rows`, `question_of`, `saved_text`, `undone_text`), tested without a window; the QML lays
it out. Nothing here reads a file or waits on the GUI thread."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from datetime import datetime, timedelta, tzinfo
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from musikata_core import art, db, history, organize, ratings, rootfiles, scanner, settings, watch
from musikata_core.clock import Clock
from musikata_core.history import Lost, Plan, Recording, Row
from musikata_core.sync import choices
from musikata_core.sync import journal as sync_journal
from musikata_core.tags import Job, Outcome, Written
from musikata_core.tags import save as save_tags

log = logging.getLogger(__name__)

LISTED = 300  # the most recent entries the panel lists
FILES = 3  # the files an entry shows until it is opened whole
NOT_THERE = "Nothing can be undone while the music folder isn't available"  # R2.10
MESSAGE_MS = 8_000  # how long a message stays (R6.7: short-lived)
IN_TRASH = "Undo can't take files out of the trash"  # R2.11
SETTLED = "This choice can't be undone: every computer has acted on it"  # R20.16's deletes
DELETED = "Undo can't bring back files deleted for good"  # R2.12's Delete
# why an action that would change the root's files is disabled: its .musikata can't be written, so
# no Undo could be kept (R1.5.2; app.Library.writeNote)
READ_ONLY = "Music root is readonly"
LABELS = {
    "title": "Title", "artist": "Artist", "album": "Album", "albumartist": "Album artist",
    "track": "Track", "tracktotal": "Track total", "disc": "Disc", "disctotal": "Disc total",
    "year": "Year", "genres": "Genre", "composer": "Composer", "comment": "Comment",
    "compilation": "Compilation", "rating": "Rating", "artistsort": "Artist sort",
    "albumartistsort": "Album artist sort", "albumsort": "Album sort", "cover": "Cover",
    "others": "Other pictures", "plays": "Plays", "trashed": "Moved to the trash",
    "deleted": "Deleted for good", "added": "Added",
    "path": "Place", "lyrics": "Lyrics", "mbids": "MusicBrainz ids",
}  # fmt: skip
RATE = "rate"  # a save of ratings (R10.2)
ART = "album-art"  # a save of the Album art dialog, or Save cover (R5.3, R5.5)
GENRE = "genres"  # a genre renamed or merged (R9.4, R9.5)
NAMES = "names"  # an artist's or an album's names merged, from Needs attention (R2.8)
COPIES = "copies"  # a song's other copies moved to the trash or deleted (R2.12's Clean up)
ENCODING = "encoding"  # text in the wrong encoding written as Unicode (R4.10)
INFER = "infer"  # tags filled or corrected from the files' paths (R3.8)
ORGANIZE = "organize"  # files moved and renamed to match their tags (R12)
TRASH = "trash"  # songs, folders and the files beside them moved to the trash (R2.11)
RENAME = "rename"  # files given the extension of the kind their bytes say (R2.8's Rename)
LYRICS = "lyrics"  # a song's lyrics edited or added (R17.5)
LOOKUP = "look-up-tags"  # tags looked up on MusicBrainz (R16.5.1)
IDENTIFY = "identify-by-sound"  # tags of the recordings files were found to be by sound (R16.6)
OFFERED = "offered"  # a message's Undo that isn't an entry's: the change's own (`offer`)
ACTIONS = {history.ACTION: "Edited tags", history.UNDO: "Undo", RATE: "Rated songs",
           ART: "Album art", GENRE: "Genres", NAMES: "Names merged",
           COPIES: "Copies cleaned up", ENCODING: "Encoding fixed",
           INFER: "Tags from paths", ORGANIZE: "Organize files",
           TRASH: "Moved to the trash", LYRICS: "Lyrics",
           LOOKUP: "Tags looked up", IDENTIFY: "Identified by sound",
           RENAME: "Renamed files", choices.ACTION: "Settled"}  # fmt: skip  # an entry
# with no description, by its action


# ---------- what the panel, the question and the message say ----------


def day_text(day: datetime, today: datetime) -> str:
    """A day's heading: Today, Yesterday, else its date in full (Tuesday, November 24, 2026)."""
    if day.date() == today.date():
        return "Today"
    if day.date() == (today - timedelta(days=1)).date():
        return "Yesterday"
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


def clock_text(when: datetime) -> str:
    """A time of day as the lists show it: 8:45 PM."""
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"


def computer_text(computer: str, own: str | None, own_name: str, names: Mapping[str, str]) -> str:
    """The computer that saved an entry (R4.9): this computer's name, another's as its play file
    names it (A2.8), else "another computer" and the start of its id."""
    if computer == own:
        return own_name
    return names.get(computer) or f"another computer ({computer[:8]})"


def who_text(row: Row, own: str | None, own_name: str, names: Mapping[str, str]) -> str:
    """Whom an entry's line names (R4.9, A8.19, X11): a batch received from other copies its
    senders ("Laptop", "Laptop and Desktop"), every other entry the computer that saved it."""
    if row.senders:
        return names_text([computer_text(c, own, own_name, names) for c in row.senders])
    return computer_text(row.computer, own, own_name, names)


def files_text(n: int) -> str:
    return f"{n:,} file" if n == 1 else f"{n:,} files"


def title_of(row: Row) -> str:
    """What an entry was, for its heading: its description, else what its action was."""
    return row.description or ACTIONS.get(row.action, row.action)


def view_rows(
    rows: Sequence[Row],
    undone: Collection[str],
    now: datetime,
    own: str | None,
    own_name: str,
    names: Mapping[str, str],
    zone: tzinfo | None = None,
) -> list[dict[str, object]]:
    """The panel's list (R4.9), newest first, by day in the local zone (`zone`; None: the
    system's): a heading per day ("day"), each entry ("entry": its name, what it was, when, on
    which computer and how many files, whether it is undone and whether it is an undo), its files
    ("file": the file's name, its folder, the fields it changed, its place in the entry) and, when
    some aren't listed, how many more ("more")."""
    out: list[dict[str, object]] = []
    today = now.astimezone(zone)
    day = None
    for r in rows:
        local = r.time.astimezone(zone)
        if local.date() != day:
            day = local.date()
            out.append({"kind": "day", "text": day_text(local, today)})
        line = " · ".join(
            (clock_text(local), who_text(r, own, own_name, names), files_text(r.file_count))
        )
        out.append({
            "kind": "entry", "name": r.name, "text": title_of(r), "line": line,
            "undone": r.name in undone, "isUndo": r.action == history.UNDO,
        })  # fmt: skip
        for n, (path, fields) in enumerate(r.files):
            folder, name = path.rpartition("/")[::2]
            out.append({
                "kind": "file", "name": r.name, "position": n, "text": name, "folder": folder,
                "fields": ", ".join(LABELS.get(f, f) for f in fields),
            })  # fmt: skip
        more = r.file_count - len(r.files)
        if more > 0:
            noun = "file" if more == 1 else "files"
            out.append({"kind": "more", "name": r.name, "text": f"{more:,} more {noun}"})
    return out


def value_text(field: str, value: object) -> str:
    """A field's value as the question shows it: — for none, genres joined, stars, Yes or No."""
    if field == "cover":
        return "a cover" if value else "no cover"
    if field == "lyrics":  # their text, or an .lrc's hash (R17.5): too long to show
        return "lyrics" if value else "no lyrics"
    if field == "others":  # the other pictures' hashes (R5.3)
        n = len(value) if isinstance(value, tuple | list) else 0
        return (
            "no other pictures" if not n else "1 other picture" if n == 1 else f"{n} other pictures"
        )
    if value is None or value == "" or value == []:
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if field == "rating":
        return f"{value} stars" if value != 1 else "1 star"
    if isinstance(value, list):
        return "; ".join(str(v) for v in value) or "—"
    return str(value)


def lost_text(lost: Lost) -> str:
    """What undoing would lose of one field (R4.9.1): Title: Spring Tide (edit) → Neap Tide."""
    label = LABELS.get(lost.field, lost.field)
    return f"{label}: {value_text(lost.field, lost.now)} → {value_text(lost.field, lost.back)}"


SKIP = "Undo the rest"  # R4.9.1's button for the files not changed since; how many: its tooltip


def question_of(plan: Plan) -> dict[str, object]:
    """R4.9.1's question, for the files changed since the entry: its heading, a line per file
    with what undoing it would lose, and whether skipping them leaves files to undo; and the files
    moved (R12) whose old place another file has taken since, which stay where they are, never
    written over (R12.4), so Undo anyway is offered only when files changed."""
    changed, taken = plan.changed, plan.taken
    lines = []
    for f in changed:
        name = (f.path or f.change.path).rpartition("/")[2]
        lines.append({"file": name, "lost": "; ".join(lost_text(x) for x in f.lost)})
    for f in taken:
        name = (f.path or f.change.path).rpartition("/")[2]
        lines.append({"file": name, "lost": f"Stays where it is: {f.why}"})
    rest = [f for f in plan.files if not f.why and not f.lost]
    n = len(changed)
    if n:
        title = f"{files_text(n)} changed since this save" if n != 1 else (
            "1 file has changed since this save")  # fmt: skip
        detail = "Undoing puts back the old values over what is there now:"
    else:
        title = f"{files_text(len(taken))} can't go back" if len(taken) != 1 else (
            "1 file can't go back")  # fmt: skip
        detail = "Another file is where it was; it stays where it is now:"
    return {
        "title": title,
        "detail": detail,
        "lines": lines,
        "anyway": bool(n),
        "skip": bool(rest),
        "skipText": SKIP if rest else "",
        "skipTip": (
            f"Undo the other {files_text(len(rest))}, leaving these as they are" if rest else ""
        ),
    }


def kept_trash(history: ChangeHistory | None, trash: art.Trash) -> art.Trash:
    """`trash` (art.to_trash_at) keeping, while the library is paired (its history's journal logs),
    where the trash put each file it moves in trashed.json, as Move to trash does
    (sync.journal.kept_trash, A8.14); `trash` itself without a history."""
    if history is None:
        return trash
    return history.kept(trash)


def names_text(names: Sequence[str]) -> str:
    """Computers' names in a sentence: "Laptop", "Laptop and Studio-PC", "A, B and C"."""
    if len(names) < 2:
        return names[0] if names else "another computer"
    return f"{', '.join(names[:-1])} and {names[-1]}"


def added_question(plan: Plan, names: Mapping[str, str]) -> dict[str, object]:
    """R20.16's question (X12) before undoing a batch received from other copies that added songs:
    "Remove the 3 songs Laptop added?" over "Undoing this moves them to the trash on every
    computer.", a line per song with its folder, Undo and Cancel, the default (`cancelDefault`).
    `names`: the computers' display names by id."""
    added = plan.added
    who = names_text([names.get(c, "another computer") for c in plan.entry.from_])
    n = len(added)
    what = "the song" if n == 1 else f"the {n:,} songs"
    them = "it" if n == 1 else "them"
    lines = []
    for f in added:
        folder, _, name = (f.path or f.change.path).rpartition("/")
        lines.append({"file": name, "lost": folder or "The music folder"})
    return {
        "title": f"Remove {what} {who} added?",
        "detail": f"Undoing this moves {them} to the trash on every computer.",
        "lines": lines,
        "anyway": True,
        "anywayText": "Undo",
        "cancelDefault": True,
        "skip": False,
        "skipText": "",
        "skipTip": "",
    }


def saved_text(outcome: Outcome[Any]) -> str:
    """The message after a save (R6.7): how many files were saved, and those that weren't, or
    that a cancel left (R4.7); or why none was, when no Undo could be kept (R4.9)."""
    if outcome.refused:
        return outcome.refused
    done, failed = len(outcome.saved), len(outcome.failed)
    if outcome.canceled:
        whole = done + failed + len(outcome.left)
        return f"Saved {done:,} of {files_text(whole)}: canceled before the rest"
    if not failed:
        return f"Saved {files_text(done)}"
    first = outcome.failed[0]
    return (
        f"Saved {done:,} of {files_text(done + failed)}: "
        f"{os.path.basename(first.job.path)} {first.why}"
        + (f", and {failed - 1:,} more" if failed > 1 else "")
    )


def undone_text(
    outcome: Outcome[Written], what: str, skipped: int = 0, in_trash: int = 0, deleted: int = 0
) -> str:
    """The message after an undo: what was undone, and the files that couldn't be or were left
    (R4.9.1), that stay in the trash (R2.11), or that were deleted for good (R2.12)."""
    done, failed = len(outcome.saved), len(outcome.failed)
    text = f"Undone: {what}"
    if failed:
        first = outcome.failed[0]
        text = (
            f"Undid {done:,} of {files_text(done + failed)}: "
            f"{os.path.basename(first.job.path)} {first.why}"
            + (f", and {failed - 1:,} more" if failed > 1 else "")
        )
    if skipped:
        left = "it is" if skipped == 1 else "they are"
        text += f" ({files_text(skipped)} changed since left as {left})"
    if in_trash:
        stays = "stays" if in_trash == 1 else "stay"
        text += f"; {files_text(in_trash)} moved to the trash {stays} there"
    if deleted:
        text += f"; {files_text(deleted)} deleted can't come back"
    return text


def gone_text(in_trash: int, deleted: int) -> str:
    """Why an entry of files gone alone can't be undone: those in the trash (R2.11), those
    deleted for good (R2.12), or both."""
    if in_trash and deleted:
        return "Undo can't take files out of the trash or bring back files deleted for good"
    return DELETED if deleted else IN_TRASH


# ---------- the bridge ----------


class ChangeHistory(QObject):
    """The root's change history as the window sees it: the panel's rows, whether it is open, the
    question (R4.9.1) and the message (R6.7). `computer` gives this computer's id, made when it has
    none (app.Once), for the entries it writes; `own` and `own_name` are its id, None when it
    has none yet, and name. `tags_settings` are the root's (settings.root_tags): the history on or
    off and its days, the ID3 version and modification times an undo writes with. `saved` is told
    of the files an undo wrote (Library.saved), on this thread. The work runs on `executor`, one
    job at a time (its own thread when None); `watching` watches the history folder; `zone` is
    the local zone the days are in (None: the system's). `write` writes a file of an undo
    (ratings.Writing, so a rating goes back where it is kept; safe.save with the root's settings
    when None) and `look` reads a file as it is now for R4.9.1 (history.looking; history.current
    when None). `plays` gives back the plays an entry moved (R2.12; duplicates.plays_back; None:
    they aren't)."""

    changed = Signal()  # the rows, or whether the panel is open
    messageChanged = Signal()
    questionChanged = Signal()
    _read = Signal(object)  # from the thread: the computers' names, after a read
    _planned = Signal(object)  # a Plan, or why there is none
    # an undo's outcome, what it undid, the files skipped, this computer's id, made by then, the
    # files it left in the trash and those deleted for good, which it can't bring back
    _undone = Signal(object, str, int, object, int, int)

    def __init__(
        self,
        root: str,
        index: db.Index,
        clock: Clock,
        computer: Callable[[], str | None],
        own: str | None,
        own_name: str,
        tags_settings: settings.RootTags,
        saved: Callable[[Sequence[Written]], object] | None = None,
        executor: Executor | None = None,
        watching: bool = True,
        zone: tzinfo | None = None,
        message_ms: int = MESSAGE_MS,
        parent: QObject | None = None,
        write: Callable[[Job], Written] | None = None,
        look: Callable[[str, bool], history.Current] | None = None,
        available: Callable[[], bool] = lambda: True,
        plays: history.PlaysBack | None = None,
        trash: art.Trash = art.to_trash_at,
    ) -> None:
        """`available` says whether the root is there: while it isn't, undo changes no file and
        says why (R2.10). `trash` moves a file to the system's trash: a song a received batch
        added, undone (R20.16)."""
        super().__init__(parent)
        self._trash = trash
        self._writer, self._look, self._available = write, look, available
        self.plays = plays
        # told, on this thread, when a save was refused for want of its entry (R4.9): the root
        # is read-only from then on (R1.5.2; app.Library.set_read_only)
        self.refused: Callable[[], object] | None = None
        # whether the root is read-only (R1.5.2; app.Library.read_only): nothing is undone then,
        # an undo changing its files as a save does
        self.read_only: Callable[[], bool] = lambda: False
        # what follows files an undo moves back (R12.4: organize.Follower), and is told on this
        # thread once it has (the library read again)
        self.follow: Callable[[Sequence[tuple[str, str]]], object] | None = None
        self.moved: Callable[[], object] | None = None
        # where every save's recording logs what it wrote, in a paired library (sync.journal's
        # Journal, A8.10; None: nothing is logged)
        self.journal: sync_journal.Journal | None = None
        self._root, self._index, self._clock = root, index, clock
        self._computer, self._own, self._own_name = computer, own, own_name
        self._settings, self._saved, self._zone = tags_settings, saved, zone
        self._executor = executor
        self._watching = watching
        self._musikata = rootfiles.folder_of(root)
        self._folder = history.folder_of(root)
        self._watcher: watch.Watcher | None = None
        self._names: dict[str, str] = {}
        self._members: dict[str, str] = {}  # the cluster's names (sync's), over the play files'
        self._toured: Mapping[str, Any] | None = None  # a tour's rows (X11, X12), while shown
        self._senders: dict[str, str] = {}  # a received batch's computers' names, as planned
        self._expanded: set[str] = set()
        self._rows: list[dict[str, object]] = []
        self._open = False
        self._loading = False  # reading or undoing: the tour waits for it
        self._busy = False  # an undo is planned or written
        self._plan: Plan | None = None  # waiting on the question's answer
        self._adding = False  # the question is R20.16's (X12), not R4.9.1's
        self._taking: Recording | None = None  # the Undo of a choice, which logs it (R20.23)
        self._question: dict[str, object] = {}
        self._message: dict[str, object] = {}
        self._offered: Callable[[], object] | None = None  # the message's own Undo (`offer`)
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(message_ms)
        self._timer.timeout.connect(self.dismiss)
        self._read.connect(self._on_read)
        self._planned.connect(self._on_planned)
        self._undone.connect(self._on_undone)

    # ---------- reading the entries ----------

    def _submit(self, job: Callable[[], object]) -> None:
        if self._closed:
            return
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="history")
        self._executor.submit(self._run, job)

    @staticmethod
    def _run(job: Callable[[], object]) -> None:
        try:
            job()
        except Exception:  # noqa: BLE001  (a job that breaks is logged; MusiKata goes on)
            log.exception("the change history failed")

    def start(self) -> None:
        """At start (A3.5): the entries past their age removed, the folder read into the index,
        off this thread; then the history folder watched."""
        self._loading = True
        if self._watching and os.path.isdir(self._musikata):
            self._watcher = watch.Watcher(self._musikata, watch.Gatherer(self._clock), parent=self)
            self._watcher.ready.connect(self._on_ready)
        days = self._settings.history_days
        self._submit(lambda: self._after_read(
            history.start(self._index, self._folder, self._clock.now(), days)
        ))  # fmt: skip

    def refresh(self) -> None:
        """The folder read into the index again (the watcher saw it change, an undo wrote)."""
        self._submit(lambda: self._after_read(history.refresh(self._index, self._folder)))

    def _after_read(self, _done: object) -> None:
        """On the thread, after a read: the computers' names, for the panel."""
        c = self._index.read()
        computers = [n for (n,) in c.execute("SELECT DISTINCT computer FROM change")]
        computers += [n for (s,) in c.execute("SELECT DISTINCT senders FROM change WHERE senders"
                                              " IS NOT NULL") for n in str(s).split()]  # fmt: skip
        others = [n for n in dict.fromkeys(computers) if n != self._own]
        self._read.emit(history.computer_names(self._musikata, others))

    @Slot(object)
    def _on_read(self, names: dict[str, str]) -> None:
        self._names = names
        self._loading = self._busy
        if self._watcher is not None:
            self._watcher.watch({"": self._musikata, history.FOLDER: self._folder})
        self.reload()

    @Slot()
    def _on_ready(self) -> None:
        assert self._watcher is not None
        if self._watcher.take():
            self.refresh()

    def reload(self) -> None:
        """The panel's rows read again from the index (a tour's own, while it shows them)."""
        if self._toured is not None:
            t = self._toured
            self._rows = view_rows(t["rows"], t.get("undone", set()), self._clock.now(), self._own,
                                   self._own_name, t.get("names", {}), self._zone)  # fmt: skip
            self.changed.emit()
            return
        c = self._index.read()
        listed = history.rows(c, LISTED, FILES, self._expanded)
        self._rows = view_rows(
            listed, history.undone(c), self._clock.now(), self._own, self._own_name,
            {**self._names, **self._members}, self._zone,
        )  # fmt: skip
        self.changed.emit()

    def now(self) -> datetime:
        """The time on the history's clock, which the days are told from."""
        return self._clock.now()

    @Slot(object)
    def set_members(self, names: Mapping[str, str]) -> None:
        """The cluster's computers by id with their display names now (sync's, A8.19): the
        received batches' lines and R20.16's question name them so, before their own play files
        could (A2.8)."""
        names = dict(names)
        if names != self._members:
            self._members = names
            if self._open:
                self.reload()

    # ---------- the panel ----------

    @Slot()
    def show(self) -> None:
        """⋮ › Change history (R4.9, R6.6): the panel opens, its list read again."""
        self._open = True
        self.reload()

    @Slot()
    def hide(self) -> None:
        self._open = False
        self.changed.emit()

    def go(self, step: Mapping[str, object], toured: Mapping[str, Any] | None = None) -> None:
        """A tour's step (A1.6): the panel open when it says {"history": …}, else closed; with
        `toured`, the rows a mockup draws (X11, X12: `rows`, the history's Rows; `undone`, their
        names; `names`, the computers' by id) and the question open over them (`question`), in
        place of the index's, until the next step."""
        self._toured = toured
        if toured is not None:
            self._open = True
            self._question = dict(toured.get("question") or {})
            self.questionChanged.emit()
            self.reload()
        elif step.get("history"):
            if self._question:
                self._question = {}
                self.questionChanged.emit()
            self.show()
        elif self._open:
            self.hide()

    @Slot(str)
    def expand(self, name: str) -> None:
        """An entry's files listed whole."""
        self._expanded.add(name)
        self.reload()

    # ---------- undoing ----------

    def kept(self, trash: art.Trash) -> art.Trash:
        """`trash` keeping where the trash put each file in trashed.json while the library is
        paired (`journal` logs): sync.journal.kept_trash (A8.14)."""
        return sync_journal.kept_trash(
            self._root, trash, lambda: self.journal is not None and self.journal.logging
        )

    def recording(self, undoes: str | None = None, keep: bool = True) -> Recording:
        """What a save's batch is given (tags.Batch's `record`): its entry kept in the history,
        and, whatever the history, the save refused while the root is read-only (R1.5.2,
        `read_only`). It keeps nothing when the root's settings turn the history off (R13.3), or
        when the save isn't one the history lists (`keep` false: files brought in, R12.5). Whatever
        it keeps, what the save wrote is logged in the sync log (`journal`, A8.10)."""
        root, index, write_ratings = self._root, self._index, self._settings.write_ratings

        def kept(path: str) -> int | None:  # a rating ratings.json keeps (R10.3), as it is now
            return ratings.kept(root, index.read(), write_ratings, path)

        def read_only() -> bool:  # asked on the save's thread: Library.read_only, a plain bool
            return self.read_only()

        return Recording(root, self._computer, self._clock, undoes, kept=kept,
                         keeps=keep and self._settings.history, read_only=read_only,
                         journal=self.journal)  # fmt: skip

    def journal_on(self) -> bool:
        """Whether what a save wrote is logged for sync now: the library is paired and open."""
        return self.journal is not None and bool(self.journal.logging)

    @Slot()
    def undoLast(self) -> None:  # noqa: N802
        """Ctrl+Z / ⌘Z (R4.9, R6.9, R20.16): this computer's own most recent save still in effect
        undone, never another computer's nor a received batch (history.last); while the
        message of a change kept outside the history offers its own Undo (`offer`), that one,
        the change being the most recent."""
        if self._offered is not None:
            self.undoMessage()
            return
        self._own = self._own or self._computer()  # its id, made by its first save
        name = history.last(self._index.read(), self._own)
        if name is None:
            self.say("Nothing to undo")
            return
        self.undo(name)

    @Slot(str)
    def undo(self, name: str) -> None:
        """Undo on an entry (the panel, the message): all its files."""
        self._plan_undo(name, None)

    @Slot(str, int)
    def undoFile(self, name: str, position: int) -> None:  # noqa: N802
        """Undo on one file of an entry (R4.9: file by file)."""
        self._plan_undo(name, {position})

    def _plan_undo(self, name: str, which: Collection[int] | None) -> None:
        if not self._available():  # R2.10: no change to files while the root isn't there
            self.say(NOT_THERE)
            return
        if self.read_only():  # R1.5.2: its files aren't changed, by an undo either
            self.say(READ_ONLY)
            return
        if self._busy:
            log.info("an undo is still going on: %s waits for another try", name)
            return
        self._busy = self._loading = True
        self.changed.emit()
        root, folder, look = self._root, self._folder, self._look
        self._taking = None

        def job() -> None:
            entry = history.read(folder, name)
            if isinstance(entry, history.Broken):
                self._planned.emit(f"This change can't be undone: {entry.why}")
                return
            find = history.finder(self._index.read())
            if entry.from_:  # a received batch: its senders' names, for R20.16's question
                self._senders = history.computer_names(self._musikata, entry.from_)
            planned = history.plan(entry, root, find, which, look or history.current)
            if entry.settle is not None and len(planned.files) == len(entry.files):
                # a choice on one of sync's listings, undone whole: taken back with it (R20.23)
                record = self.recording(name)
                journal = self.journal if isinstance(self.journal, sync_journal.Journal) else None
                self._taking = record if choices.undoing(entry, journal, record) else None
                if self._taking is None and not entry.files:  # nothing else of it to undo
                    self._planned.emit(SETTLED)
                    return
            self._planned.emit(planned)

        self._submit(job)

    @Slot(object)
    def _on_planned(self, planned: Plan | str, added_ok: bool = False) -> None:
        if (
            not isinstance(planned, str)
            and planned.files
            and (len(planned.in_trash) + len(planned.deleted) == len(planned.files))
            and self._taking is None
        ):  # files moved to the trash (R2.11) or deleted (R2.12) alone: nothing to undo
            planned = gone_text(len(planned.in_trash), len(planned.deleted))
        if isinstance(planned, str):
            self._busy = self._loading = False
            self.say(planned)
            self.changed.emit()
            return
        if planned.added and not added_ok:  # R20.16: songs a received batch added, asked first
            self._plan, self._adding = planned, True
            self._question = added_question(planned, {**self._names, **self._senders,
                                                      **self._members})  # fmt: skip
            self._open = True
            self.questionChanged.emit()
            self.changed.emit()
            return
        if planned.changed or planned.taken:  # R4.9.1: asked first (R12.4: a place taken)
            self._plan = planned
            self._question = question_of(planned)
            self._open = True
            self.questionChanged.emit()
            self.changed.emit()
            return
        self._write(planned, overwrite=False)

    @Slot(str)
    def answer(self, choice: str) -> None:
        """R4.9.1's answer: "overwrite" undoes the files changed since too, "skip" only the
        others, "cancel" nothing. R20.16's (X12), asked before undoing a received batch that added
        songs: "overwrite" (Undo) goes on, R4.9.1's question coming next when files changed
        since; "cancel", the default, nothing."""
        planned, self._plan = self._plan, None
        adding, self._adding = self._adding, False
        self._question = {}
        self.questionChanged.emit()
        if planned is None:
            return
        if adding:
            if choice == "overwrite":
                self._on_planned(planned, added_ok=True)
            else:
                self._busy = self._loading = False
                self.changed.emit()
            return
        if choice == "cancel" or (choice == "skip" and not question_of(planned)["skip"]):
            self._busy = self._loading = False
            self.changed.emit()
            return
        self._write(planned, overwrite=choice == "overwrite")

    def _write(self, planned: Plan, overwrite: bool) -> None:
        root = self._root
        record, takes_back = self._taking or self.recording(planned.entry.name), bool(self._taking)
        tags_settings = self._settings
        skipped = 0 if overwrite else len(planned.changed)
        what = planned.entry.description or ACTIONS.get(planned.entry.action, "the change")

        def save_one(job: Job) -> Written:
            return save_tags(
                job.path, job.changes, audio_hash=scanner.audio_hash,
                id3_version=tags_settings.id3_version,
                keep_mtime=tags_settings.keep_modified_times,
                rating_scale=tags_settings.rating_scale,
            )  # fmt: skip

        write = self._writer or save_one

        plays, follow, trash = self.plays, self.follow, self.kept(self._trash)
        in_trash, deleted = len(planned.in_trash), len(planned.deleted)
        if takes_back:  # sync brings back the files the choice sent there (A8.14)
            in_trash = 0

        def job() -> None:
            out = history.undo(planned, root, overwrite, write, record, trash=trash, plays=plays)
            moves = organize.pairs_of(root, out.saved)
            if moves and follow is not None:  # R12.4: the index, the playlists, the folders
                follow(moves)
            history.refresh(self._index, self._folder)
            self._undone.emit(out, what, skipped, self._computer() if out.entry else None,
                              in_trash, deleted)  # fmt: skip

        self._submit(job)

    @Slot(object, str, int, object, int, int)
    def _on_undone(
        self,
        out: Outcome[Written],
        what: str,
        skipped: int,
        own: str | None,
        in_trash: int,
        deleted: int,
    ) -> None:
        self._busy = False
        self._own = self._own or own  # its entries named as this computer's from now on
        if out.saved and self._saved is not None:  # their rows, on this thread (Library.saved)
            self._saved(art.written_songs(out.saved))  # a cover.jpg's folder is rescanned
        if self.moved is not None and organize.pairs_of(self._root, out.saved):
            self.moved()  # files moved back (R12): the lists read again, the plays named anew
        self._offered = None
        text = out.refused or undone_text(out, what, skipped, in_trash, deleted)
        self._message = {"text": text, "undo": out.entry or ""}
        self._timer.start()
        self.messageChanged.emit()
        self._on_read(self._names)
        self.note_refused(out)

    # ---------- the message (R6.7) ----------

    def after_save(self, outcome: Outcome[Written], text: str = "") -> None:
        """A save finished (the panel's, R3's, …): its message (`text`, else `saved_text`), with
        Undo when it made an entry; why nothing was saved, when no Undo could be kept (R4.9)."""
        self._offered = None
        text = outcome.refused or text or saved_text(outcome)
        self._message = {"text": text, "undo": outcome.entry or ""}
        self._timer.start()
        self.messageChanged.emit()
        self.refresh()
        self.note_refused(outcome)

    def note_refused(self, outcome: Outcome[Any]) -> None:
        """A save refused for want of its entry (R4.9): the root read-only from now on
        (R1.5.2), told to `refused`."""
        if outcome.refused and self.refused is not None:
            self.refused()

    def say(self, text: str) -> None:
        """A short-lived message (R6.7) with no Undo: why something can't be done now."""
        self._offered = None
        self._message = {"text": text, "undo": ""}
        self._timer.start()
        self.messageChanged.emit()

    def offer(self, text: str, undo: Callable[[], object]) -> None:
        """A message (R6.7) whose Undo is `undo`: a change kept outside the history, a playlist's
        songs added (R8.5), whose Undo is another change of its own. Ctrl+Z does it too while the
        message shows."""
        self._message = {"text": text, "undo": OFFERED}
        self._offered = undo
        self._timer.start()
        self.messageChanged.emit()

    @Slot()
    def undoMessage(self) -> None:  # noqa: N802
        """Undo in the message: the entry the save, or the undo, it follows made; or the undo
        offered with it (`offer`)."""
        name = str(self._message.get("undo") or "")
        offered = self._offered
        self.dismiss()
        if offered is not None:
            offered()
        elif name:
            self.undo(name)

    @Slot()
    def dismiss(self) -> None:
        self._timer.stop()
        self._offered = None
        if self._message:
            self._message = {}
            self.messageChanged.emit()

    def set_settings(self, tags_settings: settings.RootTags) -> None:
        """The root's Tags settings changed in Settings (R13.3): whether saves are kept, for how
        many days (the next start removes what is older), and how an undo writes its files."""
        self._settings = tags_settings
        self.changed.emit()

    def close(self) -> None:
        """Stops watching and waits for the job running; nothing starts after. What the threads
        held is let go, so this object goes with its window (A1.3)."""
        self._closed = True
        self._timer.stop()
        if self._watcher is not None:
            self._watcher.close()
            self._watcher = None
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._plan = None
        self._saved = self._writer = self._look = self.plays = None
        self.refused = None
        self.read_only = _never
        self.follow = self.moved = None
        self._offered = None

    # ---------- what QML reads ----------

    def _get_rows(self) -> list[dict[str, object]]:
        return self._rows

    def _get_opened(self) -> bool:
        return self._open

    def _get_loading(self) -> bool:
        return self._loading

    def _get_busy(self) -> bool:
        return self._busy

    def _get_question(self) -> dict[str, object]:
        return self._question

    def _get_message(self) -> dict[str, object]:
        return self._message

    def _get_undo_note(self) -> str:
        """Why Undo is disabled (R1.5.2): the root is read-only; "" when it isn't."""
        return READ_ONLY if self.read_only() else ""

    def _get_message_note(self) -> str:
        """Why the message's Undo is disabled: an entry's, while the root is read-only (R1.5.2);
        a change's own (`offer`) says for itself."""
        undo = self._message.get("undo")
        return self._get_undo_note() if undo and undo != OFFERED else ""

    def _get_count_text(self) -> str:
        n = sum(1 for r in self._rows if r["kind"] == "entry")
        return f"{n:,} save" if n == 1 else f"{n:,} saves"

    def _get_empty_text(self) -> str:
        if self._rows or self._loading:
            return ""
        if not self._settings.history:
            return "The history of tag changes is off for this music folder"
        return f"No changes yet. Each save is kept here for {self._settings.history_days} days."

    rows = QtProperty(list, _get_rows, notify=changed)
    opened = QtProperty(bool, _get_opened, notify=changed)
    loading = QtProperty(bool, _get_loading, notify=changed)
    busy = QtProperty(bool, _get_busy, notify=changed)
    undoNote = QtProperty(str, _get_undo_note, notify=changed)  # why Undo waits; "" when it can
    countText = QtProperty(str, _get_count_text, notify=changed)
    emptyText = QtProperty(str, _get_empty_text, notify=changed)
    question = QtProperty(dict, _get_question, notify=questionChanged)  # {} when none
    message = QtProperty(dict, _get_message, notify=messageChanged)  # {} when none
    messageUndoNote = QtProperty(
        str, _get_message_note, notify=messageChanged
    )  # why its Undo waits


def _never() -> bool:
    """A closed window's root: never read-only, as nothing is undone in it any more."""
    return False
