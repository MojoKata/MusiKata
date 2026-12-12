"""The same song more than once in the running app (R2.12, L09-needs-attention,
L30-review-copies, L32-review-confirm): what a group of copies says in Needs attention, the
Review… dialog over one group, and Clean up.

- **A group** (`copy_rows`, `heading_text`, `badge_text`, `badge_tip`): its kept copy's title and
  artist, its lengths, "Exact" or "Likely" (why, in its tooltip), and a row per copy, best first by
  R2.12's rule: ▶ (a preview, R7.11), its folder (a link to it in Folders) and file, a pill (Keep
  on the copy that takes the others' plays, duplicates.keeper; Exact or Likely on each other copy,
  against it), its
  format and bit rate with its sample rate and length under them, its plays and rating, why it
  ranks where it does in a few words (`WHY`, from duplicates.reasons), and two toggles, Trash and
  Delete (duplicates.Choice: at most one on, neither keeping the copy; exact copies start on
  Trash). The choice of each group is the Needs attention list's (attention.AttentionModel),
  shared by its rows, its selection bar and the dialog.
- **Review…** (`Duplicates.open`, opened from Needs attention's group and from the Problems panel):
  the group in a dialog of its own (L30), its footer saying what will happen (`footer_text`), then
  Ignore (the group dismissed until a file changes), Cancel and a red Clean up.
- **Clean up** (`Duplicates.clean`; the selection bar's Move to trash, `moveChecked`, which always
  asks, R2.11) acts at once unless a copy is deleted or none is kept (duplicates.asks): then it
  asks first in the app's question box (L32, `question_of`: "Permanently delete 1 file?"). Then,
  on a thread of its own: each copy on Trash moved to the system's trash (art.to_trash_at,
  `trash`; while paired, where it went kept for sync, A8.14) and each on Delete deleted for good
  (organize.delete, `delete`), this computer's plays of those gone given to the copy kept
  (rootfiles.take_plays, through the play counts' keeping, `plays`),
  their rows taken out of the index, every playlist naming one pointed at the copy kept
  (playlists.Store.repoint, `repoint`, R8; with none kept its entries show missing, R8.7), and the
  kept copy given their highest rating when higher than its own (written as a rating is,
  ratings.Writing, `write`), all one entry in the change history (history.Recording: the rating
  as a file written, the plays and the files gone noted), whose message offers Undo and says that
  Undo can't take files out of the trash (R2.11) nor bring back those deleted. Once the files have
  gone, a step that fails is logged, the steps after it still run, and the message says what
  wasn't done: rows not taken out stay listed until the next scan, which takes out the songs whose
  file is gone. A playlist can't be put back by Undo.

What each says is decided here as plain data and text, tested without a window; what a group holds,
the choice and the plan are musikata_core.duplicates'."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import art, db, duplicates, history, organize, rootfiles, scanner
from musikata_core.attention import Entry
from musikata_core.duplicates import DELETE, KEEP, TRASH, Choice, Copy, Plan
from musikata_core.history import FileChange
from musikata_core.tags import Batch, Failed, Job, Outcome, WriteError, Written
from musikata_core.tags.batch import UNKEPT, Unkept

from .history import COPIES, IN_TRASH, ChangeHistory, kept_trash
from .models import plural, time_text

if TYPE_CHECKING:
    import sqlite3

    from .attention import AttentionModel

log = logging.getLogger(__name__)

KIND_NAMES = {"mp3": "MP3", "flac": "FLAC", "aac": "AAC", "alac": "ALAC", "vorbis": "Ogg Vorbis",
              "opus": "Opus", "wav": "WAV", "aiff": "AIFF"}  # fmt: skip
# why a copy ranks where it does (duplicates.reasons), by the rule: ahead on it, and behind
WHY = {
    duplicates.LOSSLESS_WINS: ("Lossless", "Lossy"),
    duplicates.BITRATE_WINS: ("Higher bit rate", "Lower bit rate"),
    duplicates.PATH_WINS: ("Path matches its tags", "Path doesn't match its tags"),
    duplicates.PLAYS_WINS: ("More plays", "Fewer plays"),
    duplicates.RATING_WINS: ("Higher rating", "Lower rating"),
    duplicates.FIRST: ("First by path", "Later by path"),
}
NOT_THERE = "Nothing can be moved to the trash while the music folder isn't available"  # R2.10
# the row's toggles and the footer's Ignore, icons alone, their words in their tooltips (R6.12)
TRASH_TIP = ("Move to the trash; Undo puts back its plays and rating, and the system's trash keeps"
             " the file")  # fmt: skip
DELETE_TIP = "Permanently delete the file. This action is not undoable"
IGNORE_TIP = "These aren't copies: ignore them until a file changes"
# the pills (L30): the copy that takes the others' plays, and the others against it
KEEP_TIP = "Kept: takes the plays and highest rating of the copies that go"
EXACT_TIP = "The same audio as the kept copy"
LIKELY_TIP = "The same artist and title as the kept copy, lengths within 2 seconds"
CLEAN = "Clean up"  # the dialog's button (L30), and the bar's while a copy is deleted
MOVE = "Move to trash"  # the bar's (L09), its count in its tooltip (R6.12)
DELETED = "deleted files can't come back"


# runs `fn` on this computer's plays (rootfiles.Keeping.change): its rows' key given
PlaysChange = Callable[[Callable[["sqlite3.Connection", str], object]], "Future[object]"]


# ---------- what a group and its copies say ----------


def format_text(c: Copy) -> str:
    """A copy's format as L09 shows it: FLAC · 44.1 kHz for a lossless one, MP3 · 320 kbps for
    the rest; what isn't known left out."""
    kind = KIND_NAMES.get(c.kind or "", (c.kind or "").upper())
    if duplicates.lossless(c.kind):
        rate = f"{c.sample_rate / 1000:g} kHz" if c.sample_rate else ""
    else:
        rate = f"{round(c.bitrate / 1000)} kbps" if c.bitrate else ""
    return " · ".join(p for p in (kind, rate) if p)


def rate_text(c: Copy) -> str:
    """A copy's format and bit rate as Review… shows them (L30): FLAC · 1,411 kbps."""
    kind = KIND_NAMES.get(c.kind or "", (c.kind or "").upper())
    rate = f"{round(c.bitrate / 1000):,} kbps" if c.bitrate else ""
    return " · ".join(p for p in (kind, rate) if p)


def details_text(c: Copy) -> str:
    """The line under a copy's format in Review… (L30): its sample rate and length."""
    parts = [f"{c.sample_rate / 1000:g} kHz" if c.sample_rate else "", time_text(c.length)]
    return " · ".join(p for p in parts if p)


def lengths_text(copies: Sequence[Copy]) -> str:
    """The copies' lengths, each once, shortest first: 4:18; 4:44 and 4:45."""
    shown = sorted({time_text(c.length) for c in copies if c.length is not None},
                   key=lambda t: [int(x) for x in t.split(":")])  # fmt: skip
    if len(shown) <= 1:
        return "".join(shown)
    return ", ".join(shown[:-1]) + " and " + shown[-1]


def heading_text(e: Entry) -> str:
    """A group's line under its title: Lumen Drift · 4:44 and 4:45."""
    return " · ".join(p for p in (e.artist or "Unknown artist", lengths_text(e.copies)) if p)


def badge_text(e: Entry) -> str:
    """A group's chip in Needs attention (R2.12): Exact (the same audio, A2.3), or Likely."""
    return "Likely" if e.likely else "Exact"


def badge_tip(e: Entry) -> str:
    """What a group's chip says in its tooltip (R2.12): why its copies are taken for one song."""
    if e.likely:
        return "Likely copies: the same artist and title, lengths within 2 seconds"
    return "Exact copies: the same audio"


def group_of(e: Entry) -> duplicates.Group:
    """The group of copies a Needs attention entry is about."""
    return duplicates.Group(e.copies, e.likely, e.why)


def copy_rows(e: Entry, choice: Choice) -> list[dict[str, Any]]:
    """A group's copies as its rows show them (L09, L30), best first by R2.12's rule: each its
    song, its state (KEEP, TRASH or DELETE) and whether it goes (`checked`), whether it is the
    copy kept that takes the others' plays (`kept`) and an exact copy of it, its pill (Keep,
    Exact or Likely; "" for the best when none is kept) with its tone and tooltip, its format as
    L09 says it and its format and bit rate (`rate`) with its sample rate and length (`details`),
    its path (folder and name), plays and rating, and why it ranks where it does (`why`, `whyKept`
    on the kept one's)."""
    group = group_of(e)
    kept = duplicates.keeper(group, choice)
    ref = kept or duplicates.ranked(e.copies)[0]
    why = duplicates.reasons(group, choice)
    out = []
    for c in duplicates.ranked(e.copies):
        state = choice.state(c.song)
        folder, _, name = c.path.rpartition("/")
        if c is kept:
            pill, tone, tip = "Keep", "accent", KEEP_TIP
        elif c is ref:
            pill, tone, tip = "", "", ""
        elif duplicates.exact(c, ref):
            pill, tone, tip = "Exact", "ok", EXACT_TIP
        else:
            pill, tone, tip = "Likely", "warn", LIKELY_TIP
        rule, ahead = why[c.song]
        out.append({
            "song": c.song, "state": state, "checked": state != KEEP, "kept": c is kept,
            "exact": duplicates.exact(c, ref), "pill": pill, "pillTone": tone, "pillTip": tip,
            "format": format_text(c), "rate": rate_text(c), "details": details_text(c),
            "path": c.path, "folder": folder, "name": name, "plays": plural(c.plays, "play"),
            "rating": c.rating, "why": WHY[rule][0 if ahead else 1] if rule else "",
            "whyKept": c is kept,
        })  # fmt: skip
    return out


def going_text(trashed: int, deleted: int) -> str:
    """What goes, each way: 1 to the trash · 1 deleted ("" for nothing)."""
    parts = [
        f"{trashed:,} to the trash" if trashed else "",
        f"{deleted:,} deleted" if deleted else "",
    ]
    return " · ".join(p for p in parts if p)


def has_text(p: Plan) -> str:
    """What the kept copy will have once Clean up gives it the others' plays and highest rating
    (R2.12; the result, not what moves, the owner's decision): its plays with theirs, and the
    highest rating of them all: 15 plays and 4 stars ("" for none kept, or nothing to have)."""
    if p.kept is None:
        return ""
    stars = p.stars if p.stars is not None else p.kept.rating
    parts = [plural(p.plays, "play") if p.plays else "", plural(stars, "star") if stars else ""]
    return " and ".join(x for x in parts if x)


def footer_text(p: Plan) -> str:
    """Review…'s footer (L30): what will happen, the parts that apply: 1 to the trash · 1 deleted
    · the kept copy will have 15 plays and 4 stars · Undo puts back plays and ratings; deleted
    files can't come back."""
    if not p.gone:
        return "Every copy is kept"
    parts = [going_text(len(p.trashed), len(p.deleted))]
    if p.kept is None:
        parts.append("no copy is kept")
    elif has_text(p):
        parts.append(f"the kept copy will have {has_text(p)}")
    after = ["Undo puts back plays and ratings" if p.kept is not None else "",
             DELETED if p.deleted else ""]  # fmt: skip
    parts.append("; ".join(a for a in after if a))
    return " · ".join(x for x in parts if x)


def bar_text(trashed: int, deleted: int = 0) -> str:
    """The selection bar (L09): 1 copy to the trash; 1 to the trash · 1 deleted."""
    if not deleted:
        return f"{plural(trashed, 'copy', 'copies')} to the trash"
    return going_text(trashed, deleted)


def move_tip(n: int, deleted: int = 0) -> str:
    """The bar's button's tooltip: what it acts on, Move the 2 copies checked to the trash, or with
    a copy deleted, Clean up the 2 copies checked ("" for none, when the button says why it
    waits)."""
    if not n:
        return ""
    if deleted:
        return f"Clean up the {plural(n, 'copy', 'copies')} checked"
    return f"Move the {plural(n, 'copy', 'copies')} checked to the trash"


def names_text(names: Sequence[str]) -> str:
    """Files named in a sentence: a.mp3; a.mp3 and b.m4a; a.mp3, b.m4a and 3 more."""
    if len(names) > 3:
        return ", ".join(names[:2]) + f" and {len(names) - 2:,} more"
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def question_of(plans: Sequence[Plan]) -> dict[str, Any]:
    """The question before Clean up (L32; R2.11, R6.8): "Permanently delete 1 file?", naming the
    files deleted (their paths under the root), what goes to the trash, and what the kept copy
    will have, or that the song leaves the library with its plays and rating when none is kept; its
    button Delete, or what it does when nothing is deleted: Move to trash. Red (`destructive`)."""
    trashed = [c.path for p in plans for c in p.trashed]
    deleted = [c.path for p in plans for c in p.deleted]
    kept = [p for p in plans if p.kept is not None and p.gone]
    none = [p for p in plans if p.kept is None and p.gone]
    said = []
    if deleted:
        said.append(f"{names_text(deleted)} {'is' if len(deleted) == 1 else 'are'} permanently"
                    " deleted.")  # fmt: skip
    trash = ""
    if trashed:
        goes = "goes" if len(trashed) == 1 else "go"
        if deleted:
            other = "copy" if len(trashed) == 1 else "copies"
            trash = f"The other {other}, {names_text(trashed)}, {goes} to the system's trash"
        else:
            trash = f"{names_text(trashed)} {goes} to the system's trash"
    have = has_text(kept[0]) if len(kept) == 1 else "its group's plays and highest rating"
    if kept and have:
        # what the copy kept will have, the result rather than what moves (the owner's decision)
        who = "the copy kept will have" if len(kept) == 1 else "each copy kept will have"
        said.append(
            f"{trash}, and {who} {have}." if trash else f"{who[0].upper()}{who[1:]} {have}."
        )
    elif trash:
        said.append(trash + ".")
    if none:
        said.append("No copy is kept: the song leaves the library with its plays and rating."
                    if len(none) == 1 else f"No copy of {plural(len(none), 'song')} is kept: they"
                    " leave the library with their plays and ratings.")  # fmt: skip
    if deleted:
        n = len(deleted)
        title = f"Permanently delete {plural(n, 'file')}?"
    else:
        title = f"Move {plural(len(trashed), 'song')} to the trash?"
    return {"title": title, "detail": " ".join(said), "yes": "Delete" if deleted else MOVE,
            "destructive": True}  # fmt: skip


def description_of(plans: Sequence[Plan], trashed: int, deleted: int = 0) -> str:
    """Clean up's entry in the change history (R4.9): Signal Fires: 1 to the trash · 1 deleted;
    Copies of 2 songs: 3 to the trash."""
    going = going_text(trashed, deleted)
    if len(plans) == 1:
        kept = plans[0].kept or (plans[0].gone[0] if plans[0].gone else None)
        return f"{kept.title or kept.path}: {going}" if kept is not None else going
    return f"Copies of {plural(len(plans), 'song')}: {going}"


def done_text(
    trashed: int,
    deleted: int,
    failed: Sequence[tuple[str, str]],
    listed: bool = False,
    plays: bool = True,
    rating: bool = True,
    kept: bool = True,
) -> str:
    """The message after Clean up (R6.7, R2.11): what went each way, the first that didn't with
    why, and what Undo can't do; whether those gone stay `listed` until the next scan, and, when
    a copy was `kept`, whether it was given their `plays` and `rating`."""
    if not (trashed or deleted or failed):
        return "Nothing was cleaned up"
    did = [f"moved {plural(trashed, 'song')} to the trash" if trashed else "",
           f"deleted {plural(deleted, 'song')}" if deleted else ""]  # fmt: skip
    what = " and ".join(d for d in did if d)
    what = what[0].upper() + what[1:] if what else "Nothing was cleaned up"
    if failed:
        name, why = failed[0]
        more = f", and {len(failed) - 1:,} more" if len(failed) > 1 else ""
        what += f"{'; ' if trashed or deleted else ': '}{name} {why}{more}"
    if not (trashed or deleted):
        return what
    gone = trashed + deleted
    stays = ""
    if listed:
        stays = (
            "It stays" if gone == 1 else "They stay"
        ) + " listed until the library's next scan. "
    if not kept:
        given = ""
    elif plays and rating:
        given = "The copies kept have their plays and rating"
    elif rating:
        given = "The copies kept have their rating, but moving their plays to them failed"
    elif plays:
        given = "The copies kept have their plays, but writing their rating failed"
    else:
        given = "Moving their plays to the copies kept and writing their rating failed"
    notes = "; ".join(n for n in (IN_TRASH if trashed else "", DELETED if deleted else "") if n)
    tail = f"{given}; {notes}" if given else notes[0].upper() + notes[1:]
    return f"{what}. {stays}{tail}"


# ---------- Clean up (R2.12, R2.11) ----------


@dataclass
class Moved:
    """How a clean-up went: the copies moved to the trash and those deleted, those that weren't
    (name and why), the rating's save and the number of plays moved; whether the rows of those
    gone are still `listed` (taking them out failed: the next scan does), whether giving their
    plays failed (`plays_left`) and whether any copy was kept to take them (`kept`)."""

    trashed: list[Copy] = field(default_factory=list)
    deleted: list[Copy] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    outcome: Outcome[Written] = field(default_factory=Outcome)
    plays: int = 0
    listed: bool = False
    plays_left: bool = False
    kept: bool = True

    @property
    def gone(self) -> list[Copy]:
        return self.trashed + self.deleted


Going = tuple[Plan, list[Copy], list[Copy]]  # a plan, its copies to the trash and to delete


def move(
    root: str,
    plans: Sequence[Plan],
    trash: art.Trash,
    remove: Callable[[Sequence[str]], object],
    write: Callable[[Job], Written],
    record: history.Recording | None,
    plays: PlaysChange | None = None,
    repoint: Callable[[Mapping[str, str]], object] | None = None,
    delete: Callable[[str], object] = organize.delete,
) -> Moved:
    """R2.12's Clean up, on the calling thread (never the GUI's), all one entry (`record`; None:
    the history is off) written before anything changes (A3.5): the copies that go and how, the
    plays the copies kept will take from them, foreseen (db.dry), and the kept copy's highest
    rating, read as it is now; an entry that can't be written changes nothing (R4.9, R1.5.2: the
    root read-only). Then each copy on Trash is moved to the trash (`trash`) and each on Delete
    deleted for good (`delete`, organize.delete, which raises WriteError with why); this
    computer's plays of those gone are given to the copy kept (`plays`, rootfiles.Keeping.change;
    None: none are counted); their rows are taken out of the index (`remove`, scanner.remove); the
    playlists naming them are pointed at the copy kept (`repoint`, playlists.Store.repoint, R8;
    none kept: they show the entries missing, R8.7); and the kept copy is given their highest
    rating (`write`, ratings.Writing). Once a file has gone, a step that fails is logged and noted
    in what it gives (`Moved`), and the steps after it still run. A copy that doesn't go keeps its
    plays and rating: the entry names it, as a save that stops partway names files it never
    reached, and Undo passes it by (history.plays_back)."""
    out = Moved(kept=any(p.kept is not None for p in plans if p.gone))
    why: dict[str, str] = {}  # the copies that didn't go, by path
    going: list[Going] = []
    for p in plans:
        there = [c for c in p.gone if os.path.exists(scanner.full_path(root, c.path))]
        for c in p.gone:
            if c not in there:
                why[c.path] = "isn't there any more"
        if there:
            going.append((p, [c for c in p.trashed if c in there],
                          [c for c in p.deleted if c in there]))  # fmt: skip
    if not going:
        out.failed = _failed(plans, why)
        return out
    entry = None
    if record is not None:
        try:
            entry = _kept(root, going, record, plays)
        except Unkept as e:
            jobs = [Job(scanner.full_path(root, c.path), {}) for _, t, d in going for c in t + d]
            out.outcome = Outcome(failed=[Failed(j, UNKEPT) for j in jobs], refused=e.why)
            out.failed = _failed(plans, why)
            return out
    done: list[tuple[Plan, list[Copy]]] = []
    for p, to_trash, to_delete in going:
        went = []
        for c in to_trash:
            if trash(scanner.full_path(root, c.path)):
                log.info("moved %s, a copy of %s, to the trash", c.path, _of(p))
                went.append(c)
                out.trashed.append(c)
            else:
                why[c.path] = "couldn't be moved to the trash"
        for c in to_delete:
            try:
                delete(scanner.full_path(root, c.path))
            except WriteError as e:
                log.warning("%s, a copy of %s, wasn't deleted: %s", c.path, _of(p), e.why)
                why[c.path] = f"wasn't deleted: {e.why}"
                continue
            log.info("deleted %s, a copy of %s, for good", c.path, _of(p))
            went.append(c)
            out.deleted.append(c)
        if went:
            done.append((p, went))
    out.failed = _failed(plans, why)
    taking = [(p, went) for p, went in done if p.kept is not None]
    taken = _plays(plays, _taking(taking)) if taking else None
    if taken is not None:
        out.plays = sum(e.count for moved in taken.values() for e in moved)
    elif taking and plays is not None:
        out.plays_left = True
        log.warning("the plays of the copies gone weren't given to those kept")
    if out.gone:
        try:
            remove([c.path for c in out.gone])
        except Exception:  # noqa: BLE001  (logged; the message says they stay listed)
            log.exception(
                "the copies gone couldn't be taken out of the library; its next scan takes them out"
            )
            out.listed = True
    if taking and repoint is not None:
        try:
            repoint({c.path: _kept_path(p) for p, went in taking for c in went})
        except Exception:  # noqa: BLE001  (logged; the playlists show the entries missing)
            log.exception("the playlists naming the copies gone weren't changed")
    batch: Batch[Written] = Batch(_rating_jobs(root, taking), write, action=COPIES)
    out.outcome = batch.run()
    for f in out.outcome.failed:
        log.warning("the rating of %s, the copy kept, wasn't written: %s", f.job.path, f.why)
    if entry is not None and record is not None and not (out.gone or out.outcome.saved):
        record.drop(entry)  # nothing went and nothing was written: no change to list (A3.5)
        entry = None
    out.outcome.entry = entry
    if record is not None:  # what went and the rating written, logged as one save (A8.10)
        gone = [organize.Trashed(scanner.full_path(root, c.path), c.hash) for c in out.gone]
        record.finished([*gone, *out.outcome.saved])
    return out


def _of(p: Plan) -> str:
    """What a plan's copies are copies of, for the log: the kept one's path, or its song's."""
    return p.kept.path if p.kept is not None else (p.gone[0].title if p.gone else "")


def _kept_path(p: Plan) -> str:
    assert p.kept is not None
    return p.kept.path


def _failed(plans: Sequence[Plan], why: Mapping[str, str]) -> list[tuple[str, str]]:
    """The copies of `plans` that didn't go, in their order: each one's name and why."""
    return [(c.path.rpartition("/")[2], why[c.path]) for p in plans for c in p.gone
            if c.path in why]  # fmt: skip


def _taking(
    going: Sequence[tuple[Plan, Sequence[Copy]]],
) -> Callable[[sqlite3.Connection, str], dict[int, list[rootfiles.Entry]]]:
    """This computer's plays (its rows' key `me`) of the copies of `going` given to the copy
    kept, in the writer's transaction (rootfiles.take_plays): what each kept copy took."""

    def take(c: sqlite3.Connection, me: str) -> dict[int, list[rootfiles.Entry]]:
        out = {}
        for p, copies in going:
            if p.kept is not None:
                out[p.kept.song] = rootfiles.take_plays(
                    c, me, p.kept.song, [g.song for g in copies], [g.path for g in copies]
                )
        return out

    return take


def _rating_jobs(root: str, going: Sequence[tuple[Plan, Sequence[Copy]]]) -> list[Job]:
    """The kept copies' ratings to write: each the highest of its copies gone, when higher than
    its own (duplicates.plan)."""
    jobs = []
    for p, copies in going:
        best = max((c.rating for c in copies), default=0)
        if p.kept is not None and best > p.kept.rating:
            jobs.append(Job(scanner.full_path(root, p.kept.path), {"rating": best}))
    return jobs


def _kept(
    root: str,
    going: Sequence[Going],
    record: history.Recording,
    plays: PlaysChange | None,
) -> str | None:
    """The entry of a clean-up, written before anything changes (A3.5): the kept copies' ratings,
    the plays they will take, foreseen (db.dry), and the copies going to the trash or deleted;
    its name. Raises Unkept when it can't be written."""
    taking = [(p, t + d) for p, t, d in going if p.kept is not None]
    take = _taking(taking)
    foreseen = {}
    if record.keeps and taking:  # nothing to foresee for a Recording that keeps nothing
        foreseen = _plays(plays, lambda c, me: db.dry(c, lambda: take(c, me))) or {}
    for p, to_trash, to_delete in going:
        if p.kept is not None:
            for job in _rating_jobs(root, [(p, to_trash + to_delete)]):
                try:
                    record.ahead(job)
                except WriteError as e:  # its write fails too, and says why
                    log.warning("the rating of %s can't be read for the change history: %s",
                                job.path, e.why)  # fmt: skip
            if foreseen.get(p.kept.song):
                record.note(FileChange(p.kept.path, p.kept.hash, {},
                                       plays_from=tuple(foreseen[p.kept.song])))  # fmt: skip
        for c in to_trash:
            record.note(FileChange(c.path, c.hash, {}, trashed=True))
        for c in to_delete:
            record.note(FileChange(c.path, c.hash, {}, deleted=True))
    trashed = sum(len(t) for _, t, _d in going)
    deleted = sum(len(d) for _, _t, d in going)
    return record.keep(COPIES, description_of([p for p, _, _d in going], trashed, deleted))


def _plays(
    plays: PlaysChange | None, fn: Callable[[sqlite3.Connection, str], object]
) -> dict[int, list[rootfiles.Entry]] | None:
    """`fn` run on this computer's plays (`plays`), its answer; None when none are counted or it
    failed (logged)."""
    if plays is None:
        return None
    try:
        found = plays(fn).result()
    except Exception:  # noqa: BLE001  (logged; the message says the plays weren't given)
        log.exception("giving the copies kept the plays of those gone failed")
        return None
    return found if isinstance(found, dict) else None  # Keeping gives None for a job that broke


def remover(root: str, index: db.Index) -> Callable[[Sequence[str]], object]:
    """The copies gone taken out of the index (scanner.remove: those whose file is gone)."""
    return lambda paths: scanner.remove(root, index, paths)


def plays_back(change: PlaysChange | None, own: Callable[[], str | None]) -> history.PlaysBack:
    """Undo's way to give back the plays a clean-up took (history.PlaysBack): on this computer's
    rows through `change` (rootfiles.Keeping.change), when the entry is this computer's (`own`,
    its id); another computer's plays are its own file's, so its entry's are left as they are."""

    def back(computer: str, files: Sequence[history.FileUndo], ahead: bool) -> list[FileChange]:
        if change is None or computer != own():
            if not ahead:
                log.info("the plays moved on %s aren't this computer's to give back", computer)
            return []

        def give(c: sqlite3.Connection, me: str) -> list[FileChange]:
            if ahead:  # what it will give back, for the undo's entry kept first (A3.5)
                return db.dry(c, lambda: history.plays_back(c, me, files))
            return history.plays_back(c, me, files)

        found = change(give).result()
        return found if isinstance(found, list) else []

    return back


# ---------- the bridge ----------


class Duplicates(QObject):
    """Review… and Clean up (R2.12) over the groups of `model` (Needs attention's list, which
    keeps each group's choice): the dialog over one group (`open`, from Needs attention and the
    Problems panel), the question first when Clean up deletes or keeps no copy (R2.11), then the
    clean-up on `executor` (its own thread when None), written by `write` (ratings.Writing), kept
    in `changes` (None: no entry, no message), the files moved to the trash by `trash` and deleted
    by `delete`, the plays given through `plays` (rootfiles.Keeping.change; None: none), the rows
    taken out by `remove`, the playlists naming them pointed at the copy kept by `repoint`
    (playlists.Store.repoint); then `done` is told (Library.reload) on this thread. `available`
    says whether the root is there (R2.10). What the window gives it after: `show` shows a
    file in Folders (its folder's link, Library.showFile) and `dismiss`
    ignores a group (Attention.ignore)."""

    changed = Signal()
    _moved = Signal(object)

    def __init__(
        self,
        root: str,
        model: AttentionModel,
        write: Callable[[Job], Written] | None,
        remove: Callable[[Sequence[str]], object],
        changes: ChangeHistory | None = None,
        plays: PlaysChange | None = None,
        trash: art.Trash = art.to_trash_at,
        done: Callable[[], object] | None = None,
        saved: Callable[[Sequence[Written]], object] | None = None,
        available: Callable[[], bool] = lambda: True,
        executor: Executor | None = None,
        parent: QObject | None = None,
        repoint: Callable[[Mapping[str, str]], object] | None = None,
        delete: Callable[[str], object] = organize.delete,
    ) -> None:
        super().__init__(parent)
        self._root, self._model, self._write, self._remove = root, model, write, remove
        self._repoint, self._delete = repoint, delete
        self._changes, self._plays, self._trash = changes, plays, trash
        self._done, self._saved, self._available = done, saved, available
        self._executor = executor
        self.show: Callable[[str], object] | None = None
        self.dismiss: Callable[[Entry], object] | None = None
        self._about: str | None = None  # the group the dialog shows
        self._toured: tuple[str, Choice] | None = None  # a group's choice the tour changed
        self._asked: list[str] | None = None  # the groups the question is about
        self._moving = False
        self._closed = False
        self._moved.connect(self._on_moved)
        model.choicesChanged.connect(self.changed)

    # ---------- the dialog ----------

    def entry(self) -> Entry | None:
        return self._model.entry_of(self._about) if self._about is not None else None

    def open(self, e: Entry) -> None:
        """Review… (R2.8, R2.12): the group of copies `e` in its dialog."""
        self._about = e.about
        self.changed.emit()

    @Slot()
    def close(self) -> None:
        """Cancel, ×, or Esc: the dialog closes, the choice kept; while the question is open it
        closes first."""
        if self._asked is not None:
            self._asked = None
        else:
            self._about = None
        self.changed.emit()

    @Slot(int, str)
    def toggle(self, song: int, state: str) -> None:
        """A row's Trash or Delete (`state`) clicked: on, the other off; or off when it was on
        (duplicates.Choice.toggled)."""
        if self._about is not None and state in (TRASH, DELETE):
            self._model.toggle_copy(self._about, song, state)

    @Slot(str)
    def showFile(self, path: str) -> None:  # noqa: N802
        """A row's folder, a link: the dialog closes and Folders shows the file, Back returning
        (Library.showFile, R6.11)."""
        self._about = self._asked = None
        self.changed.emit()
        if self.show is not None:
            self.show(path)

    @Slot()
    def ignore(self) -> None:
        """Ignore (R2.8): the group dismissed until a file changes, the dialog closed."""
        e = self.entry()
        if e is None or self._moving:
            return
        self._about = self._asked = None
        self.changed.emit()
        if self.dismiss is not None:
            self.dismiss(e)

    # ---------- asking, then cleaning up ----------

    @Slot()
    def clean(self) -> None:
        """Clean up (L30): at once, unless a copy is deleted or none is kept (duplicates.asks);
        then asked first (L32)."""
        if self._about is not None:
            self._clean([self._about], always=False)

    @Slot()
    def moveChecked(self) -> None:  # noqa: N802
        """The selection bar's Move to trash (L09): every group's copies going, asked first."""
        self._clean([about for about, _ in self._model.checked_plans()], always=True)

    def _clean(self, groups: list[str], always: bool) -> None:
        plans = self._plans(groups)
        if self._moving or not plans:
            return
        if not self._available():
            if self._changes is not None:
                self._changes.say(NOT_THERE)
            return
        if always or any(duplicates.asks(p) for p in plans):
            self._asked = groups
            self.changed.emit()
            return
        self._go(groups)

    def _plans(self, groups: Sequence[str]) -> list[Plan]:
        plans = dict(self._model.checked_plans())
        return [plans[g] for g in groups if g in plans and plans[g].gone]

    @Slot(bool)
    def answer(self, yes: bool) -> None:
        """The question's answer: Delete (or Move to trash), or Cancel (nothing goes)."""
        groups, self._asked = self._asked, None
        if not yes or not groups:
            self.changed.emit()
            return
        self._go(groups)

    def _go(self, groups: Sequence[str]) -> None:
        plans = self._plans(groups)
        if not plans or self._write is None:
            self.changed.emit()
            return
        self._moving = True
        self.changed.emit()
        record = self._changes.recording() if self._changes is not None else None
        root, trash, remove, write, plays = (self._root, kept_trash(self._changes, self._trash),
                                             self._remove, self._write,
                                             self._plays)  # fmt: skip
        repoint, delete = self._repoint, self._delete

        def job() -> None:
            try:
                out = move(root, plans, trash, remove, write, record, plays, repoint, delete)
            except Exception as e:  # noqa: BLE001  (logged; the message says it failed)
                log.exception("cleaning up copies failed")
                out = Moved(failed=[("the copies", f"weren't cleaned up: {e}")])
            self._moved.emit(out)

        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="copies")
        self._executor.submit(job)

    @Slot(object)
    def _on_moved(self, out: Moved) -> None:
        self._moving = False
        if self._closed:
            return
        if out.gone:
            self._about = None
        self.changed.emit()
        if out.outcome.saved and self._saved is not None:
            self._saved(out.outcome.saved)  # the kept copies' ratings, their rows read again
        elif self._done is not None:
            self._done()
        if self._changes is not None:
            text = done_text(len(out.trashed), len(out.deleted), out.failed, out.listed,
                             not out.plays_left, not out.outcome.failed, out.kept)  # fmt: skip
            self._changes.after_save(out.outcome, text)

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"review": "<title>"} opens the group of copies of that title in
        Review…; with "confirm", its worst copy set to Delete and Clean up's question asked. The
        next step puts the choice back as it was."""
        if self._toured is not None:
            self._model.set_choice(*self._toured)
            self._toured = None
        title = step.get("review")
        if not title:
            if self._about is not None or self._asked is not None:
                self._about = self._asked = None
                self.changed.emit()
            return
        found = self._model.entry_titled(str(title))
        if found is not None:
            self.open(found)
            if step.get("confirm"):
                self._toured = (found.about, self._model.choice_of(found))
                worst = duplicates.ranked(found.copies)[-1]
                if self._toured[1].state(worst.song) != DELETE:
                    self._model.toggle_copy(found.about, worst.song, DELETE)
                self.clean()

    def shut(self) -> None:
        """For closing the window: a clean-up going on is waited for; nothing starts after. What
        the threads held is let go (A1.3)."""
        self._closed = True
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._changes = self._saved = self._done = self._write = self._plays = None
        self._repoint = self.show = self.dismiss = None
        self._available = _gone

    # ---------- what QML reads ----------

    def _plan(self) -> Plan | None:
        e = self.entry()
        if e is None:
            return None
        return duplicates.plan(group_of(e), self._model.choice_of(e))

    def _get_rows(self) -> list[dict[str, Any]]:
        e = self.entry()
        return copy_rows(e, self._model.choice_of(e)) if e is not None else []

    def _get_title(self) -> str:
        e = self.entry()
        return f"Copies of {e.title}" if e is not None else ""

    def _get_footer(self) -> str:
        if self._moving:
            return "Cleaning up…"
        p = self._plan()
        return footer_text(p) if p is not None else ""

    def _get_clean_later(self) -> str:
        if self._moving:
            return "A clean-up is going on"
        p = self._plan()
        return "" if p is not None and p.gone else "Turn on Trash or Delete on a copy first"

    def _get_question(self) -> dict[str, Any]:
        return question_of(self._plans(self._asked)) if self._asked else {}

    opened = QtProperty(bool, lambda self: self.entry() is not None, notify=changed)
    rows = QtProperty(list, _get_rows, notify=changed)
    title = QtProperty(str, _get_title, notify=changed)
    about = QtProperty(str, lambda self: heading_text(e) if (e := self.entry()) else "",
                       notify=changed)  # fmt: skip
    footer = QtProperty(str, _get_footer, notify=changed)
    cleanLabel = QtProperty(str, lambda self: CLEAN, constant=True)
    cleanLater = QtProperty(str, _get_clean_later, notify=changed)
    question = QtProperty(dict, _get_question, notify=changed)  # {} when none
    moving = QtProperty(bool, lambda self: self._moving, notify=changed)
    trashTip = QtProperty(str, lambda self: TRASH_TIP, constant=True)
    deleteTip = QtProperty(str, lambda self: DELETE_TIP, constant=True)
    ignoreTip = QtProperty(str, lambda self: IGNORE_TIP, constant=True)


def _gone() -> bool:
    return False
