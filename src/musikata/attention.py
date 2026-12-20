"""Needs attention in the running app (R2.8, L09-needs-attention): the page of problems, each a
heading with its fix and its songs under it, and the actions that fix them, Ignore and Restore.

- **The page** (`AttentionModel`): the chips across the top, each a word and its count, "All (14)"
  (a chip at 0 its word alone), what it lists in its tooltip (`chips_of`, #155): All, Copies, Names,
  Paths, Encoding, Unreadable, Extensions, Unnamed and Albums; then Suggestions (no cover, a small
  one, an album in one file), shown under their own chip only, and Ignored; at their right end, the
  songs the chosen chip covers ("212 songs", `covered_text`). Each problem is a heading
  (musikata_core.headings): its glyph, a short line, and its fixes as icons at its right edge,
  Ignore last, as the Problems panel's cards have them (problems.fixes_of, L35), an album whose
  songs differ naming its album apart, a link to its page; under it the songs it is about, a row
  each with its checkbox, title, artist, and album, folder or values: a folder a link to the file in
  Folders (#155 item 1); under an album whose songs differ, each song's own values for the fields it
  differs in, those most of the album doesn't share off (`album_parts`, L36); under tags that differ
  from the path, the tag's value and the path's (`path_parts`). Its first few, then "…and N more",
  which lists the rest in place; a name's one song a spelling first. A double click on a song's row
  opens the Problems panel on it; its ▶ plays it alone (`queue_from`). A song with two problems is
  listed under both. Every file that couldn't be read, every file with the wrong extension, every
  song in the wrong encoding and every file whose tags and path say nothing is one heading of its
  kind (headings.SINGLES): "Couldn't be read · 50 files", its Retry reading every file again, its
  Rename renaming every file whose new name is free, its Fix encoding… opening over all its songs,
  its Identify… on all its files, and its Ignore ignoring every one ("Ignore all 50 files until they
  change", `kind_actions`). A file with the wrong extension's row says what it is and is named ("An
  M4A file named .mp3"), or, in amber, that its new name is taken ("Signal Fires.m4a already
  exists"). The Ignored chip lists what was dismissed the same way, each with Restore. The headings
  are found off the GUI thread (the search thread, models.Searcher, A1.3) with the survey the
  library views' marks come from (problems.survey), after every scan or save, so the count in the
  sidebar is always current; a row is made only as the list shows it, and a song's title, artist and
  album are read as its row is, a page of them at a time, so a heading over thousands of songs costs
  the page what it shows. The header's search (R2.7) keeps the headings whose words it finds.
- **The selection** (`selection.Repeated`): rows are selected as Songs' are, with a click,
  Ctrl-click (Cmd), Shift-click, their checkboxes and the keys (Ctrl+A every song of the headings
  shown, the rest of a long one's too); a song selected under one heading is selected wherever it
  is listed. The Problems panel, once open, follows it as it follows the library views'
  (problems.ProblemsPanel).
  The compact selection bar counts the songs, then the actions that fit them (`bar_actions`): Play,
  Infer…, Edit tags, Album art… (one album's songs, it lacking a good cover), Find covers… (their
  albums lacking one), Retry (files that couldn't be read), Rename (files with the wrong
  extension), Identify… (files whose tags and path say nothing) and Fix encoding… (songs in the
  wrong encoding), then ×; each saying what it does over
  those it acts on ("Read 3 files again"), never its name (#155 item 5). A fix in bulk is a chip,
  Ctrl+A and the action: Suggestions, Ctrl+A, Find covers….
- **The count** (`count_text`): the sidebar's badge counts the problems (suggestions and those
  ignored left out); its tooltip says "14 problems across 427 songs"; the page's header is its
  title alone (#155 item 4).
- **The actions** (`Attention`): Edit tags (the Edit tags panel on the album's songs, R4.2), Album
  art (its dialog, R5.2), Review… (musikata.duplicates' dialog, R2.12), Fix encoding…
  (musikata.encodings' dialog, R4.10), Infer… (musikata.infer's, R3), an album's Look up…
  (musikata.tagsonline's dialog, R16.5), Find covers… (musikata.coversonline's, R16.4.1), Identify…
  (musikata.identify's, R16.6), Merge (a genre's merge of R9.4; for an artist's or an album's names,
  `NameMerge`: the same preview, saved through the batch as one entry in the change history that
  Undo reverses), Rename (musikata.renaming's, a file with the wrong extension), Retry, Show in
  folder (the system's file manager, the file selected where the platform can, `reveal_command`),
  and Ignore: the entry kept in the root's
  `.musikata/ignored.json` (rootfiles.save_ignored, read again and merged first) and in the index,
  until its file changes; Restore keeps a newer dismissal that dismisses nothing
  (attention.restoral_of), so the problem and its marks come back on every computer. Another
  computer's dismissals are read again whenever the watcher sees `.musikata` change.

What a chip, a heading and a song's row say, and which actions fit a selection, are decided here as
plain data and text (`chips_of`, `heading_row`, `song_row`, `bar_actions`, …), tested without a
window; what needs attention and which songs each heading lists is musikata_core's."""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import (
    QAbstractListModel,
    QByteArray,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QDesktopServices, QGuiApplication

from musikata_core import (
    attention,
    db,
    duplicates,
    folders,
    headings,
    misnamed,
    problems,
    ratings,
    rootfiles,
    scanner,
    watch,
)
from musikata_core.attention import Entry
from musikata_core.clock import Clock
from musikata_core.duplicates import KEEP, TRASH, Choice, Plan
from musikata_core.headings import Heading
from musikata_core.online import identify as online_identify
from musikata_core.sync import dismissals
from musikata_core.sync import journal as sync_journal
from musikata_core.sync.listings import Listing
from musikata_core.tags import Batch, Failed, Job, Outcome, Tags, Written
from musikata_core.tags.tools import Planned, Song

from . import problems as panel
from . import syncrows
from .covers import song_cover
from .duplicates import CLEAN, MOVE, Duplicates, bar_text, group_of, move_tip
from .encodings import FixEncoding
from .history import NAMES, ChangeHistory
from .infer import InferFromPath
from .models import SHORT, Searcher, key_name, plural
from .preview import Preview, failed_text, footer_text, progress_text, save_text
from .selection import NOT_MINE, Repeated, selection_text

log = logging.getLogger(__name__)

ROLES = ("type", "title", "line", "icon", "tone", "actions", "about", "first", "last", "song",
         "artist", "where", "selected", "current", "ignored", "link", "parts", "playable",
         "playNote", "albumId", "albumTitle", "problem", "pills")  # fmt: skip
PAGE = 100  # the songs' rows read at a time, as the list shows them
SOURCE = "Needs attention"  # where the queue says it plays from (R7.2)
COVERS = (attention.COVER_NONE, attention.COVER_SMALL)
SYNC = "sync"  # the Sync chip, and its section under All (R20.23)
SETTLED_MS = 60_000  # how long a problem settled here is kept from the grid, still listed
SYNC_KEY = (SYNC, "")  # that section, as a heading listed whole


# ---------- the chips (L09) ----------

LABELS = {
    headings.ALL: "All", "copies": "Copies", "names": "Names", "paths": "Paths",
    "encoding": "Encoding", "unreadable": "Unreadable", "extensions": "Extensions",
    "unnamed": "Unnamed", "albums": "Albums", SYNC: "Sync",
    headings.SUGGESTIONS: "Suggestions", headings.IGNORED: "Ignored",
}  # fmt: skip
# what each chip lists, its tooltip (decision 7: the chip a word and its count, the rest here)
WHAT = {
    headings.ALL: "Every problem",
    "copies": "The same song more than once",
    "names": "Names spelled more than one way",
    "paths": "Tags that differ from the path",
    "encoding": "Tags in the wrong encoding",
    "unreadable": "Files that couldn't be read",
    "extensions": "Files whose extension isn't their format's",
    "unnamed": "Files whose tags and path say nothing",
    "albums": "Albums whose songs differ",
    SYNC: "What your computers disagree on, or couldn't sync",
    headings.SUGGESTIONS: "No cover, a small cover, an album in one file",
    headings.IGNORED: "Problems you ignored, each with Restore",
}
CHIP_NAMES = (headings.ALL, *headings.CHIPS, SYNC, headings.SUGGESTIONS, headings.IGNORED)


def chip_label(name: str, n: int) -> str:
    """A chip's word and how many problems it lists (#155 item 4), the page's own exception to a
    pill's one word: All (57); a chip at 0 its word alone."""
    return f"{LABELS[name]} ({n:,})" if n else LABELS[name]


def chips_of(
    counts: Mapping[str, int], chosen: str, sync: bool = False, kind: str = syncrows.ALL
) -> list[dict[str, Any]]:
    """The chips (L09): a word each and its count (`chip_label`), its tooltip what it lists,
    without the count; Suggestions after a gap (`gap`), and the one chosen. One a chip each of
    CHIP_NAMES, so a kind's chip added there (and to LABELS and WHAT) is listed with the rest.
    Sync is there only while the library is paired or has listings left (`sync`), opens a menu
    (`menu`), and names the kind chosen in it with that kind's count (R20.23)."""
    out = [
        {"name": name, "label": chip_label(name, counts.get(name, 0)), "chosen": name == chosen,
         "tip": WHAT[name], "gap": name == headings.SUGGESTIONS, "menu": name == SYNC}
        for name in CHIP_NAMES if name != SYNC or sync
    ]  # fmt: skip
    if kind != syncrows.ALL:
        n = counts.get(kind_count(kind), 0)
        for c in out:
            if c["name"] == SYNC:
                c["label"] = f"{syncrows.KINDS[kind]} ({n:,})"
    return out


def kind_count(kind: str) -> str:
    """Where `chip_counts` keeps the count of one of Sync's kinds, apart from the chips' own."""
    return f"{SYNC}:{kind}"


def count_text(problems_: int, songs: int) -> str:
    """The sidebar badge's tooltip: 14 problems across 427 songs; No problems."""
    if not problems_:
        return "No problems"
    return f"{plural(problems_, 'problem')} across {plural(songs, 'song')}"


def covered_text(songs: int) -> str:
    """The songs the chosen chip's problems are about, at the chips' right end (#155 item 4):
    212 songs; 1 song; "" for none (the page says why it lists nothing)."""
    return plural(songs, "song") if songs else ""


def empty_text(chip: str, searching: str = "") -> str:
    """What the page says when a chip lists nothing: a search that found nothing; Nothing needs
    attention under All; No suggestions; Nothing ignored; none of a kind."""
    if searching:
        return f"No problems match “{searching}”"
    return {
        headings.ALL: "Nothing needs attention",
        headings.SUGGESTIONS: "No suggestions",
        headings.IGNORED: "Nothing ignored",
    }.get(chip, f"No problems under {LABELS.get(chip, chip)}")


# ---------- a heading and its songs (L09) ----------


def _button(name: str, label: str, tip: str, icon: str) -> dict[str, Any]:
    """A heading's button that changes no file: an icon alone, its tooltip `tip`, its name what a
    screen reader says (as problems.fix's)."""
    return {"name": name, "label": label, "tip": tip, "writes": False, "later": "", "icon": icon}


def restore_action(n: int = 1) -> dict[str, Any]:
    """Restore, the undo arrow, its tooltip what it does (#155 item 5): Show this problem again;
    Show these 5 problems again."""
    tip = "Show this problem again" if n == 1 else f"Show these {n:,} problems again"
    return _button("restore", "Restore", tip, "undo")


RESTORE = restore_action()
IGNORE = "ignore"
FOLDER_KINDS = (
    attention.COPIES,
    attention.UNREADABLE,
    attention.MISNAMED,
    attention.UNNAMED,
    attention.ONE_FILE,
)  # their songs' rows say the folder: what tells them apart
FILE_KINDS = (attention.COPIES, attention.UNREADABLE, attention.MISNAMED, attention.UNNAMED,
              attention.ONE_FILE)  # fmt: skip
# what every row has, a heading's, a song's or "…and N more" (ROLES)
BLANK: dict[str, Any] = {
    "type": "", "title": "", "line": "", "icon": "", "tone": "", "actions": [], "about": "",
    "ignored": False, "song": -1, "artist": "", "where": "", "link": "", "parts": [],
    "playable": False, "playNote": "", "albumId": -1, "albumTitle": "", "problem": "", "pills": [],
}  # fmt: skip


def heading_line(h: Heading) -> str:
    """The short line after a heading's name (L09): Signal Fires · 3 files; Tide Tables · 9 songs;
    415 songs; 1 file."""
    e, n = h.entry, len(h.songs)
    files = e.kind in FILE_KINDS
    count = plural(n, "file" if files else "song")
    named = e.title if e.kind in (attention.COPIES, attention.ALBUM_DIFFERS, attention.ONE_FILE,
                                  *COVERS) else ""  # fmt: skip
    size = ""
    if e.kind == attention.COVER_SMALL and e.width is not None and e.height is not None:
        size = f"{e.width:,} × {e.height:,}"
    return " · ".join(p for p in (named, size, count) if p)


def ignore_action(e: Entry, spreads: Sequence[problems.Spread]) -> dict[str, Any]:
    """Ignore, an ear with a slash, its tooltip saying what it covers (panel.ignore_tip)."""
    return _button(IGNORE, "Ignore", panel.ignore_tip(e, spreads), panel.IGNORE_ICON)


KIND_FIX = {attention.UNREADABLE: "retry", attention.UNNAMED: "identify", attention.ENCODING: "fix"}


def kind_actions(h: Heading) -> list[dict[str, Any]]:
    """A kind's heading's buttons (headings.SINGLES): its fix over every entry under it, then
    Ignore for all of them: Retry ("Read 50 files again"), Rename ("Rename 12 files to the correct
    extension for their format", every file under it whose new name is free, `rename_all`), Fix
    encoding… or Identify…; one dismissed, Restore for all of them. Show in folder and Move to
    trash are each file's own, in its row's menu and the Problems panel."""
    e, n = h.entry, len(h.every)
    noun = "song" if e.kind == attention.ENCODING else "file"
    if h.ignored:
        return [restore_action(n)]
    tip = panel.ignore_tip(e, ()) if n == 1 else f"Ignore all {plural(n, noun)} until they change"
    fix = rename_all(h.every) if e.kind == attention.MISNAMED else panel.fix(KIND_FIX[e.kind], n)
    return [fix, _button(IGNORE, "Ignore", tip, panel.IGNORE_ICON)]


def rename_all(entries: Sequence[Entry]) -> dict[str, Any]:
    """A kind's heading's Rename (#155): every file under it whose new name is free, in fix_tip's
    words, "Rename 12 files to the correct extension for their format"; one alone names the file
    it makes ("Rename to Signal Fires.m4a"); faded, saying why, when none's name is free."""
    free = [e for e in entries if not e.taken]
    if len(free) == 1 or len(entries) == 1:
        return panel.rename_action(free[0] if free else entries[0])
    if not free:
        return {**panel.fix("rename", len(entries)), "later": "Their new names are taken already"}
    return panel.fix("rename", len(free))


def heading_row(h: Heading, spreads: Sequence[problems.Spread] = ()) -> dict[str, Any]:
    """A heading as the page shows it (L09): its glyph (amber, red for a file that couldn't be
    read, quieter for a suggestion), its name and line, and its buttons at its right edge, the
    card's (L35): its fixes and Ignore last; one dismissed, Restore alone; a kind's heading,
    `kind_actions`. An album whose songs differ (L36) names its album apart from the line, a link
    to its page (`albumId`, `albumTitle`)."""
    e = h.entry
    level = problems.level_of(e.kind)
    if e.kind in headings.SINGLES:
        actions = kind_actions(h)
    elif h.ignored:
        actions = [RESTORE]
    else:
        actions = panel.fixes_of(e, spreads)
        if level == problems.PROBLEM:
            actions.append(ignore_action(e, spreads))
    tone = "err" if e.kind == attention.UNREADABLE else "warn" if level == problems.PROBLEM else ""
    line = heading_line(h)
    album = {}
    if e.kind == attention.ALBUM_DIFFERS and e.album is not None and e.title:
        album = {"albumId": e.album, "albumTitle": e.title}
        line = plural(len(h.songs), "song")
    return {
        **BLANK, "type": "head", "title": panel.heading_of(e), "line": line,
        "icon": "attention" if level == problems.PROBLEM else "image", "tone": tone,
        "actions": actions, "about": e.about, "ignored": h.ignored, **album,
    }  # fmt: skip


def where_of(kind: str, path: str, album: str | None) -> str:
    """A song's third column (L09): its album, else its folder; its folder where that tells the
    songs of a heading apart (copies, files): Lumen Drift/Tide Tables; Your music folder."""
    if album and kind not in FOLDER_KINDS:
        return album
    return folder_text(path)


def folder_text(path: str) -> str:
    """A file's folder as a row shows it: Lumen Drift/Tide Tables; Your music folder."""
    return path.rpartition("/")[0] or "Your music folder"


def song_row(
    kind: str,
    path: str,
    title: str | None,
    artist: str | None,
    album: str | None,
    parts: Sequence[dict[str, Any]] = (),
    entry: Entry | None = None,
) -> dict[str, Any]:
    """A song under a heading (L09): its title (else its file's name), artist (— for none), and
    album or folder, a folder a link to the file in Folders (`link`, its path under the root, #155
    item 1); or, given its `parts` (`album_parts`, `path_parts`), those in the album's place. A
    file with the wrong extension (its `entry`) says in the artist's place what it is and is
    named ("An M4A file named .mp3"), or, amber, that its new name is taken ("Signal Fires.m4a
    already exists")."""
    where = "" if parts else where_of(kind, path, album)
    shows_folder = not parts and (kind in FOLDER_KINDS or not album)
    said, tone = artist or "—", ""
    if entry is not None and entry.kind == attention.MISNAMED:
        if entry.taken:
            said, tone = misnamed.taken_text(entry.taken), "warn"
        else:
            said = panel.misnamed_line(entry) or said
    return {
        **BLANK, "type": "song", "title": title or path.rpartition("/")[2], "about": path,
        "artist": said, "tone": tone, "where": where, "link": path if shows_folder else "",
        "parts": list(parts),
    }  # fmt: skip


def _part(text: str, off: bool = False, tip: str = "", cover: str = "",
          pictured: bool = False) -> dict[str, Any]:  # fmt: skip
    return {"text": text, "off": off, "tip": tip, "cover": cover, "pictured": pictured,
            "joined": False}  # fmt: skip


def _joined(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parts as a row draws them: each value after another one with " · " before it (`joined`), a
    cover's thumbnail with none."""
    out, said = [], False
    for p in parts:
        out.append({**p, "joined": said and not p["pictured"]})
        said = said or not p["pictured"]
    return out


def album_parts(
    has: Sequence[tuple[str, str]], spreads: Sequence[problems.Spread], cover: str = ""
) -> list[dict[str, Any]]:
    """A song's own values for the fields its album's songs differ in (#155 item 8, L36), in
    FIELDS' order, in the album's place: Various Artists · 2019 · Rock. When the cover differs, its
    thumbnail first (`cover`, its address; "" for none: an empty frame). A value most of the album
    doesn't share is drawn off (amber), its tooltip what most of the album says: Most of the album
    says 2021."""
    tops = {s.field: s.top for s in spreads}
    mine = dict(has)
    out: list[dict[str, Any]] = []
    for field in attention.FIELDS:
        if field not in tops:
            continue
        value, top = mine.get(field, ""), tops[field]
        off = value != top
        if field == "cover":
            tip = ("Most of the album has another cover" if top else
                   "Most of the album has no cover") if off else ""  # fmt: skip
            out.insert(0, _part("", off, tip, cover, True))
            continue
        tip = ""
        if off:
            tip = (f"Most of the album says {top}" if top else
                   f"Most of the album has no {panel.field_name(field)}")  # fmt: skip
        out.append(_part(panel.value_text(field, value), off, tip))
    return _joined(out)


PATH_NOUNS = {"genres": "genre", "albumartist": "album artist", "track": "track number",
              "disc": "disc number"}  # fmt: skip


def path_parts(diffs: Sequence[Any]) -> list[dict[str, Any]]:
    """How a song's tags differ from its path (#155 item 8), a part a field, in the album's
    place: the tag's value, then the path's: 2012 → 2021; — for a tag with none."""
    return _joined([
        _part(f"{d.old or '—'} → {d.value}",
              tip=f"The tag's {PATH_NOUNS.get(d.field, d.field)}, then the path's")
        for d in diffs
    ])  # fmt: skip


def more_text(n: int) -> str:
    """The row after a heading's first few songs (decision 7): …and 413 more."""
    return f"…and {n:,} more"


def heading_words(h: Heading) -> str:
    """What a search (R2.7) looks through for a heading: its name and line, what it is about, its
    title, artist and spellings, case and accents aside."""
    return plain(" ".join([panel.heading_of(h.entry), heading_line(h)] + [
        " ".join((e.about, e.title, e.artist, " ".join(e.names))) for e in h.every]))  # fmt: skip


def plain(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    ).casefold()


def words_of(text: str) -> list[str]:
    return [plain(w) for w in text.split()]


# "head", "song" or "more"; its heading; its song, or the songs more. The Sync group's: "synchead",
# "sync" (the row's place in the grid, second) and "syncmore" (the rows more, third)
Row = tuple[str, int, int]
HEADS = ("head", "synchead")
SYNC_ROWS = ("synchead", "sync", "syncmore")


def sync_rows(n: int, section: bool, whole: bool) -> list[Row]:
    """The Sync group's rows (R20.23), `n` of them listed: each a row under its chip; under All
    (`section`) its heading, the first 3, then "…and N more", or all when `whole`."""
    if not n:
        return []
    shown = n if whole or not section else headings.cut(n)
    out: list[Row] = [("synchead", -1, -1)] if section else []
    out += [("sync", i, -1) for i in range(shown)]
    if shown < n:
        out.append(("syncmore", -1, n - shown))
    return out


def rows_of(shown: Sequence[Heading], expanded: Collection[tuple[str, str]]) -> list[Row]:
    """The page's rows: each heading, then its first few songs (all of them when `expanded`), then
    "…and N more" for the rest."""
    out: list[Row] = []
    for i, h in enumerate(shown):
        out.append(("head", i, -1))
        n = len(h.songs) if h.key in expanded else headings.cut(len(h.songs), h.examples)
        out += [("song", i, song) for song in h.songs[:n]]
        if n < len(h.songs):
            out.append(("more", i, len(h.songs) - n))
    return out


# ---------- the selection bar (L09) ----------


@dataclass(frozen=True)
class SongFacts:
    """What the selection bar asks of a song selected: the kinds of its problems and suggestions,
    its album (None for none), and whether its file couldn't be read."""

    kinds: frozenset[str] = frozenset()
    album: int | None = None
    unreadable: bool = False


def _bar(action: str, label: str, icon: str, tip: str, writes: bool, later: str = "",
         key: str = "") -> dict[str, object]:  # fmt: skip
    return {"label": label, "icon": icon, "tip": tip, "key": key, "later": later,
            "action": action, "writes": writes}  # fmt: skip


def bar_action(action: str, fix: str, n: int) -> dict[str, object]:
    """A selection bar's action as the fix it is (panel.fix), saying what it does over the `n`
    songs, files or albums selected it acts on (#155 item 5): Read 3 files again."""
    f = panel.fix(fix, n)
    return _bar(action, f["label"], f["icon"], f["tip"], f["writes"], f["later"],
                "edit" if fix == "edit" else "")  # fmt: skip


def bar_actions(facts: Sequence[SongFacts]) -> list[dict[str, object]]:
    """The selection bar's actions after Play that fit the songs selected (L09), in its order,
    each saying what it does over those it acts on: Infer… and Edit tags for the songs that can be
    read; Album art… when those are one album's, it lacking a good cover; Find covers… for their
    albums lacking one; Retry for the files that couldn't be read; Rename for those with the wrong
    extension; Identify… (on every song that can be read) when one's tags and path say nothing;
    Fix encoding… for those in the wrong encoding."""
    readable = [f for f in facts if not f.unreadable]
    kinds = {k for f in readable for k in f.kinds}
    out: list[dict[str, object]] = []
    if readable:
        out += [bar_action("infer", "infer", len(readable)),
                bar_action("edit", "edit", len(readable))]  # fmt: skip
    albums = {f.album for f in readable}
    lacking = {f.album for f in readable if any(k in COVERS for k in f.kinds)}
    if len(albums) == 1 and None not in albums and lacking:
        out.append(bar_action("art", "art", 1))
    if lacking:
        out.append(bar_action("covers", "online", len(lacking)))
    broken = sum(1 for f in facts if f.unreadable and attention.MISNAMED not in f.kinds)
    if broken:
        out.append(bar_action("retry", "retry", broken))
    wrong = sum(1 for f in facts if attention.MISNAMED in f.kinds)
    if wrong:
        out.append(bar_action("rename", "rename", wrong))
    if attention.UNNAMED in kinds:
        out.append(bar_action(IDENTIFY, "identify", len(readable)))
    if attention.ENCODING in kinds:
        wrong = sum(1 for f in readable if attention.ENCODING in f.kinds)
        out.append(bar_action("fix", "fix", wrong))
    return out


def play_note(facts: Sequence[SongFacts]) -> str:
    """Why the selection bar's Play waits: every song selected is a file that couldn't be read,
    or one with the wrong extension, which plays once renamed; "" when one can play."""
    if facts and all(f.unreadable for f in facts):
        if all(attention.MISNAMED in f.kinds for f in facts):
            return "Files with the wrong extension don't play until renamed"
        return "Files that couldn't be read don't play"
    return ""


# ---------- Show in folder ----------


def reveal_command(path: str, platform: str, have: Callable[[str], object]) -> list[str] | None:
    """How the system's file manager shows the file at `path` selected (R2.8's Show in folder):
    Explorer's /select on Windows, Finder's reveal on macOS, the desktop's file manager over D-Bus
    elsewhere when `dbus-send` is there (`have`); None when there is no way: its folder is opened
    instead."""
    if platform == "win32":
        return ["explorer", f"/select,{path}"]
    if platform == "darwin":
        return ["open", "-R", path]
    if have("dbus-send"):
        return [
            "dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
            "--type=method_call", "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1.ShowItems",
            f"array:string:{QUrl.fromLocalFile(path).toString()}", "string:",
        ]  # fmt: skip
    return None


def run_file_manager(command: list[str]) -> bool:
    """`command` run to its end (a few seconds at most); whether it did what it was asked."""
    try:
        done = subprocess.run(command, capture_output=True, timeout=10, check=False)  # noqa: S603
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("couldn't show the file in its folder: %s", e)
        return False
    if done.returncode and sys.platform not in (
        "win32",
        "darwin",
    ):  # Explorer says 1 when it worked
        log.info("the file manager didn't show the file: %s", done.stderr.decode(errors="replace"))
        return False
    return True


IDENTIFY = "identify"  # Identify…: faded, and doing nothing, in a build with no AcoustID key
# the actions a heading or a card has; one whose tool wasn't given does nothing
ACTIONS = ("edit", "art", "merge", "review", "fix", "infer", "lookup", "online", IDENTIFY,
           "retry", "rename", "folder", "ignore", "restore")  # fmt: skip


# ---------- the page's list ----------


Found = tuple[problems.Survey, headings.Page]


@dataclass(frozen=True)
class SongRead:
    """What a song's row reads of it, as it is shown: its path, title, artist and album, how its
    tags differ from its path (`song.path_diff`), and what its embedded cover's address is made
    from (its file's size and modification time, whether it has one)."""

    path: str
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    path_diff: object = None
    size: int = 0
    mtime_ns: int = 0
    has_cover: bool = False


class AttentionModel(QAbstractListModel):
    """Needs attention's page (L09): its headings and their songs' rows, found off the GUI thread
    (`refresh`) after a scan, a save, a dismissal or a restoral; the chips, the headings listed
    whole, the selection, and the header's search (R2.7). It answers what Library asks of a list
    (models.PagedModel): its count and total, its search, whether its rows are still to come; and
    what the Problems panel and the selection bar ask of a list of songs (`last_song`,
    `selected_count`, `selectionChanged`, `queue_from_selection`). It keeps each group of copies'
    choice for Review… (R2.12, musikata.duplicates). `same`: the genres the user has said are the
    same (R9.5); `min_side`: R5.6's."""

    countChanged = Signal()
    chipsChanged = Signal()
    choicesChanged = Signal()  # a group of copies' choice changed (R2.12)
    selectionChanged = Signal()
    grouped = Signal(object)  # the Sync group's rows made anew (syncrows.Page): the marks'
    syncOpened = Signal(str)  # a row of the Sync group clicked, or Enter on it: its panel
    revealRow = Signal(int)  # a row to bring into view: a selection the tour made
    surveyed = Signal(object)  # the entries found again, by song (problems.Survey): the marks'

    def __init__(
        self,
        read: Callable[[], sqlite3.Connection],
        parent: QObject | None = None,
        searcher: Searcher | None = None,
    ) -> None:
        super().__init__(parent)
        self._read = read
        self._searcher = searcher if searcher is not None else Searcher(self)
        self.same: list[tuple[str, ...]] = []
        self.min_side = attention.MIN_SIDE
        self._survey = problems.Survey()
        self._page = headings.Page()
        self._spreads: dict[int, tuple[problems.Spread, ...]] = {}  # by id of its entry
        self._at: dict[int, int] = {}  # each entry's place in the survey, by its id
        self._shown: list[Heading] = []  # the headings the chip and the search keep
        self._rows: list[Row] = []
        self._keys: list[tuple[tuple[str, str], int]] = []  # every song row's, in order
        self._all_keys: list[tuple[tuple[str, str], int]] = []  # those listed whole, too
        self._made: dict[int, dict[str, Any]] = {}
        self._by_song: dict[int, dict[int, Entry]] = {}  # a kind's heading's entries, by song
        self._songs: dict[int, SongRead] = {}
        self._selection: Repeated[tuple[str, str]] = Repeated()
        self._selected: set[int] = set()
        self._expanded: set[tuple[str, str]] = set()
        self._chip = headings.ALL
        self._search = ""
        self._showing = ""
        self._pending = False
        self._generation = 0
        self._found_once = False
        self._choices: dict[str, Choice] = {}  # each group of copies'
        # the Sync group (R20.23): what it is made from, its rows, those the kind and the search
        # keep, whether the library is paired, the kind chosen, and the row selected, by its id
        self._listed: tuple[tuple[Listing, ...], Mapping[str, syncrows.Who]] = ((), {})
        self._sync = syncrows.Page()
        self._sync_shown: list[syncrows.Row] = []
        self._sync_n: dict[str, int] = syncrows.counts(())
        self._paired = False
        self._kind = syncrows.ALL
        self._sync_at = ""
        self._sync_generation = 0
        self._settled: set[str] = set()  # those chosen here, gone from the grid at once

    # ---------- the Sync group (R20.23) ----------

    def set_sync(
        self, found: Sequence[Listing], who: Mapping[str, syncrows.Who], paired: bool
    ) -> None:
        """Sync's listings as they are now, the cluster's computers by id, and whether the library
        is paired: the grid made again when any of them changed."""
        listed = (tuple(found), dict(who))
        if listed == self._listed and paired == self._paired:
            return
        again = listed != self._listed
        self._settled &= {x.id for x in listed[0]}
        self._listed, self._paired = listed, paired
        if again:
            self._read_sync()
        else:
            self.chipsChanged.emit()

    def _read_sync(self) -> None:
        """The grid's rows made from the listings, with their songs' names read from the index:
        at once while they are few, else on the search thread (A1.3)."""
        self._sync_generation += 1
        generation, read, (listed, who) = self._sync_generation, self._read, self._listed
        found = [x for x in listed if x.id not in self._settled]

        def work() -> syncrows.Page:
            return syncrows.page(read(), found, who)

        def then(made: syncrows.Page | None) -> None:
            if generation == self._sync_generation and made is not None:
                self._sync_found(made)

        if not found:
            then(syncrows.Page())
        elif sum(len(x.songs) + 1 for x in found) <= SHORT:
            then(work())
        else:
            self._searcher.submit(("attention-sync", id(self)), work, then)

    def listing_of(self, listing: str) -> Listing | None:
        """The listing of an id, while it waits for a choice."""
        if listing in self._settled:
            return None
        return next((x for x in self._listed[0] if x.id == listing), None)

    def computers(self) -> Mapping[str, syncrows.Who]:
        return self._listed[1]

    def also_about(self, song: tuple[str, str | None], but: str) -> list[tuple[str, str]]:
        """The other problems of a song (its path and hash): each listing's id and its words."""
        path, hash_ = song

        def same(x: Listing) -> bool:
            (p, h), *more = x.songs or [("", None)]
            return not more and bool(p) and (p == path or (h is not None and h == hash_))

        ids = {x.id for x in self._listed[0] if x.id != but and same(x)}
        return [(r.id, r.problem) for r in self._sync.rows if r.id in ids]

    def next_sync(self, listing: str) -> str:
        """The row after that of `listing` in the grid, the one before it at its end; "" for none
        left."""
        ids = [r.id for r in self._sync_shown]
        if listing not in ids:
            return ids[0] if ids else ""
        at = ids.index(listing)
        return next(iter(ids[at + 1 :] or ids[:at][-1:]), "")

    def next_sync_but(self, gone: Collection[str]) -> str:
        """The grid's first row that is none of `gone`; "" for none."""
        return next((r.id for r in self._sync_shown if r.id not in gone), "")

    def settled(self, *listings: str) -> None:
        """Listings chosen on here: gone from the grid at once, sync taking them off its own list
        with its next batch. One still listed a minute later shows again."""
        self._settled |= set(listings)
        self._read_sync()
        QTimer.singleShot(SETTLED_MS, self, lambda: self._still(listings))

    def _still(self, listings: Sequence[str]) -> None:
        if self._settled & set(listings):
            self._settled -= set(listings)
            self._read_sync()

    def listed(self) -> list[Listing]:
        """Every listing still waiting for a choice."""
        return [x for x in self._listed[0] if x.id not in self._settled]

    def select_sync(self, listing: str) -> None:
        """The row of `listing` selected and brought into view; "" for none."""
        if listing and all(r.id != listing for r in self._sync_shown):
            self.choose(SYNC)
        self._select_sync(listing if self.listing_of(listing) is not None else "")
        for n in self._sync_places():
            if self._sync_shown[self._rows[n][1]].id == self._sync_at:
                self.revealRow.emit(n)

    @Slot(result=bool)
    def openSelected(self) -> bool:  # noqa: N802
        """Enter: the panel of the grid's row selected; False when none is."""
        if self._sync_at:
            self.syncOpened.emit(self._sync_at)
        return bool(self._sync_at)

    def _sync_found(self, made: syncrows.Page) -> None:
        if made == self._sync:
            return
        self._sync, self._sync_n = made, syncrows.counts(made.rows)
        self.grouped.emit(made)
        if not self._sync_n[self._kind]:
            self._kind = syncrows.ALL  # the last of its kind settled
        self._shape()

    def _sync_kept(self, words: Sequence[str]) -> list[syncrows.Row]:
        """The grid's rows the chip, the kind and the search's `words` keep."""
        if self._chip not in (headings.ALL, SYNC):
            return []
        kind = self._kind if self._chip == SYNC else syncrows.ALL
        rows = [r for r in self._sync.rows if kind in (syncrows.ALL, r.kind)]
        if words:
            rows = [r for r in rows if any(all(w in plain(t) for w in words) for t in r.words)]
        return rows

    @Slot(str)
    def chooseKind(self, kind: str) -> None:  # noqa: N802
        """A kind in the Sync chip's menu: Sync chosen, its rows those of that kind."""
        if kind not in syncrows.KINDS:
            raise ValueError(f"no such kind: {kind}")
        self._chip, self._kind = SYNC, kind
        self._shape()

    def sync_at(self, row: int) -> syncrows.Row | None:
        """The grid's row at row `row` of the page; None for any other row."""
        if not 0 <= row < len(self._rows) or self._rows[row][0] != "sync":
            return None
        return self._sync_shown[self._rows[row][1]]

    def sync_selected(self) -> str:
        """The id of the listing whose row is selected; "" for none."""
        return self._sync_at

    def show_sync(self, words: str, panel_: bool = False) -> None:
        """The tour's: the grid's last row whose words hold `words` selected, its panel open
        when `panel_`, and the group's last row brought into view."""
        named = [r.id for r in self._sync_shown if words and words in r.text]
        if named:
            self._select_sync(named[-1])
            if panel_:
                self.syncOpened.emit(named[-1])
        self.revealRow.emit(len(self._rows) - 1)

    def _sync_places(self) -> list[int]:
        """The page's rows that are the grid's."""
        return [n for n, (kind, _, _) in enumerate(self._rows) if kind == "sync"]

    def _press_sync(self, name: str, page: int) -> int | None:
        """A key that moves among the grid's rows: the row selected, or None for a key that
        isn't the grid's now (a song is current, or no row is listed)."""
        places = self._sync_places()
        if not places or not (self._chip == SYNC or self._sync_at):
            return None
        at = next((i for i, n in enumerate(places)
                   if self._sync_shown[self._rows[n][1]].id == self._sync_at), None)  # fmt: skip
        last = len(places) - 1
        to = {"up": -1, "down": 1, "pageup": -page, "pagedown": page}.get(name)
        if name == "home" or (at is None and to is not None):
            i = 0
        elif name == "end":
            i = last
        elif to is not None and at is not None:
            i = min(last, max(0, at + to))
        else:
            return None
        self._select_sync(self._sync_shown[self._rows[places[i]][1]].id)
        return places[i]

    def _select_sync(self, listing: str) -> None:
        """The grid's row of `listing` selected ("": none), the songs' selection let go: one panel
        shows at a time (R2.8.1)."""
        if listing:
            self._selection.clear()
        self._sync_at = listing
        self._selection_changed()

    # ---------- what Library asks of a list ----------

    def set_search(self, text: str) -> None:
        """Only the headings whose words the search finds (R2.7)."""
        self.search_next(text)
        self._shape()

    def search_next(self, text: str) -> None:
        self._search = text

    def reload(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        """Finds every heading again, with the survey, on the search thread: after a scan, a save,
        a dismissal or a restoral; a small library's, a matter of a millisecond or two, at once,
        as a short list's rows are (models.PagedModel)."""
        self._generation += 1
        generation, read = self._generation, self._read
        same, min_side = list(self.same), self.min_side

        def work() -> Found:
            c = read()
            survey = problems.survey(c, rootfiles.dismissals(c), same, min_side)
            return survey, headings.page(c, survey)

        if int(read().execute("SELECT COUNT(*) FROM song").fetchone()[0]) <= SHORT:
            self._found(generation, work())
            return
        self._pending = True
        self._searcher.submit(("attention", id(self)), work,
                              lambda found: self._found(generation, found))  # fmt: skip

    def _found(self, generation: int, found: Found | None) -> None:
        if generation != self._generation:
            return  # a newer refresh has been asked for since
        self._pending = False
        self._found_once = True
        if found is not None:
            self._survey, self._page = found
            self._spreads = {id(e): self._survey.spreads.get(i, ())
                             for i, e in enumerate(self._survey.entries)}  # fmt: skip
            self._at = {id(e): i for i, e in enumerate(self._survey.entries)}
            self._songs = {}
            self._keep_choices()
        self._shape()
        if found is not None and self._listed[0]:
            self._read_sync()  # its songs' names, and which the index holds
        if found is not None:
            self.surveyed.emit(self._survey)  # the library views' marks (R2.8.2)

    def _shape(self) -> None:
        """The rows again from the headings found, the chip, the search and those listed whole;
        the selection kept where its songs still are."""
        words = words_of(self._search)
        shown = headings.shown(self._page.headings, self._chip)
        if words:
            shown = [h for h in shown if all(w in heading_words(h) for w in words)]
        self.beginResetModel()
        self._shown, self._made, self._by_song = shown, {}, {}
        self._rows = rows_of(shown, self._expanded)
        self._sync_shown = self._sync_kept(words)
        self._rows += sync_rows(len(self._sync_shown), self._chip == headings.ALL,
                                SYNC_KEY in self._expanded)  # fmt: skip
        self._showing = self._search if words else ""
        self._keyed()
        self.endResetModel()
        gone = bool(self._sync_at) and all(r.id != self._sync_at for r in self._sync_shown)
        if gone:
            self._sync_at = ""
        if self._selection.keep(self._all_keys) or gone:
            self._selection_changed()
        self.countChanged.emit()
        self.chipsChanged.emit()

    def _keyed(self) -> None:
        self._keys = [(self._shown[i].key, song) for kind, i, song in self._rows if kind == "song"]
        self._all_keys = [(h.key, song) for h in self._shown for song in h.songs]

    def searching(self) -> bool:
        return bool(words_of(self._search))

    def search_text(self) -> str:
        """The search the list is filtered by, as typed ("" for none)."""
        return self._search

    def filtered(self) -> bool:
        return bool(self._showing)

    def shown_search(self) -> str:
        return self._showing

    def pending(self) -> bool:
        return self._pending

    def chip_counts(self) -> dict[str, int]:
        """How many headings each chip lists, the search aside (headings.counts); Sync's rows a
        problem each, in All too, and each of its kinds' (`kind_count`)."""
        out = headings.counts(self._page.headings)
        n = self._sync_n
        out[headings.ALL] += n[syncrows.ALL]
        return {**out, SYNC: n[syncrows.ALL], **{kind_count(k): v for k, v in n.items()}}

    def counted(self) -> tuple[int, int]:
        """The problems and the songs they are about, each song once (headings.problem_count),
        Sync's rows among them."""
        n, songs = headings.problem_count(self._page.headings)
        if self._sync.songs:
            about = {s for h in self._page.headings if h.problem for s in h.songs}
            songs = len(about | self._sync.songs)
        return n + len(self._sync.rows), songs

    def total(self) -> int:
        """The problems (the sidebar's badge), the search and the chip aside."""
        return self.counted()[0]

    def shown(self) -> int:
        return len(self._shown) + len(self._sync_shown)

    def wait(self) -> None:
        self._searcher.wait()

    def show_ratings(self, ratings: object) -> None:
        """A song's row shows no rating."""

    def covered(self) -> int:
        """The songs the headings listed are about (the chip's, and the search's), each once, with
        those of Sync's rows listed."""
        return len({song for h in self._shown for song in h.songs}
                   | {song for r in self._sync_shown for song in r.songs})  # fmt: skip

    def covered_line(self) -> str:
        """What the chips' right end says: the songs covered; under Sync narrowed by the search
        or a kind, how many rows are left of all (R20.23)."""
        left, of = len(self._sync_shown), len(self._sync.rows)
        if self._chip == SYNC and left < of:
            return syncrows.left_text(left, of)
        return covered_text(self.covered())

    def empty_text(self) -> str:
        """What the page says with nothing listed; "" while something is, or still to come."""
        if self._rows or self._pending or not self._found_once:
            return ""
        return empty_text(self._chip, self._showing)

    # ---------- the groups of copies' choices (R2.12, Review…) ----------

    def _copies(self) -> list[Entry]:
        return [e for e in self._survey.entries if e.kind == attention.COPIES]

    def _keep_choices(self) -> None:
        """The choices of the groups found again: each kept while its copies are, a group new or
        changed starting from duplicates.start."""
        kept: dict[str, Choice] = {}
        for e in self._copies():
            had = self._choices.get(e.about)
            if had is not None and had.going <= {c.song for c in e.copies}:
                kept[e.about] = had
        self._choices = kept
        self.choicesChanged.emit()

    def entry_of(self, about: str) -> Entry | None:
        """The group of copies about `about` (its first copy), as last found."""
        return next((e for e in self._copies() if e.about == about), None)

    def entry_titled(self, title: str) -> Entry | None:
        """The first group of copies of the title `title` (the tour's)."""
        return next((e for e in self._copies() if e.title == title), None)

    def choice_of(self, e: Entry) -> Choice:
        """A group's choice: each copy kept, to the trash or deleted (duplicates.Choice)."""
        found = self._choices.get(e.about)
        return found if found is not None else duplicates.start(group_of(e))

    def set_choice(self, about: str, choice: Choice) -> None:
        """A group's choice set whole (the tour's, putting back what it changed)."""
        if self.entry_of(about) is not None:
            self._choose(about, choice)

    def _choose(self, about: str, choice: Choice) -> None:
        self._choices[about] = choice
        self.choicesChanged.emit()

    def toggle_copy(self, about: str, song: int, state: str) -> None:
        """Review…'s Trash or Delete (`state`) on the copy `song` of the group about `about`
        (duplicates.Choice.toggled): on, the other off; off when it was on."""
        e = self.entry_of(about)
        if e is None or song not in {c.song for c in e.copies}:
            return
        self._choose(about, self.choice_of(e).toggled(song, state))

    def check_copy(self, about: str, song: int) -> None:
        """A copy checked or not: one going (to the trash or deleted) kept, one kept sent to the
        trash."""
        e = self.entry_of(about)
        if e is None or song not in {c.song for c in e.copies}:
            return
        choice = self.choice_of(e)
        state = choice.state(song)
        self._choose(about, choice.toggled(song, state if state != KEEP else TRASH))

    @Slot(int, int)
    def toggleCopy(self, row: int, song: int) -> None:  # noqa: N802
        """A copy checked or not, by the group of copies at row `row`."""
        e = self.entry_at(row)
        if e is not None:
            self.check_copy(e.about, song)

    @Slot()
    def clearChecked(self) -> None:  # noqa: N802
        """Every group's copies kept."""
        for e in self._copies():
            if self.choice_of(e).going:
                self._choose(e.about, Choice())

    def checked_plans(self) -> list[tuple[str, Plan]]:
        """The plans of the groups with copies going (duplicates.plan), by what each is about."""
        out = []
        for e in self._copies():
            p = duplicates.plan(group_of(e), self.choice_of(e))
            if p.gone:
                out.append((e.about, p))
        return out

    def checked(self) -> int:
        """The copies going, in every group."""
        return sum(len(p.gone) for _, p in self.checked_plans())

    def _deleted(self) -> int:
        return sum(len(p.deleted) for _, p in self.checked_plans())

    # ---------- the chips and the headings ----------

    @Slot(str)
    def choose(self, chip: str) -> None:
        """A chip: the headings it lists (headings.shown)."""
        if chip not in CHIP_NAMES:
            raise ValueError(f"no such chip: {chip}")
        self._chip, self._kind = chip, syncrows.ALL
        self._shape()

    @Slot(int)
    def expand(self, row: int) -> None:
        """ "…and N more" at row `row`: the rest of its heading's songs listed in its place."""
        if 0 <= row < len(self._rows) and self._rows[row][0] == "syncmore":
            self._expanded.add(SYNC_KEY)
            first = len(self._sync_shown) - self._rows[row][2]
            self._list_rest(row, [("sync", i, -1) for i in range(first, len(self._sync_shown))])
            return
        if not 0 <= row < len(self._rows) or self._rows[row][0] != "more":
            return
        i = self._rows[row][1]
        h = self._shown[i]
        self._expanded.add(h.key)
        self._list_rest(
            row, [("song", i, song) for song in h.songs[len(h.songs) - self._rows[row][2] :]]
        )

    def _list_rest(self, row: int, rest: list[Row]) -> None:
        """The rows `rest` in the place of "…and N more" at row `row`."""
        self.beginRemoveRows(QModelIndex(), row, row)
        del self._rows[row]
        self._made = {}
        self.endRemoveRows()
        self.beginInsertRows(QModelIndex(), row, row + len(rest) - 1)
        self._rows[row:row] = rest
        self._keyed()
        self.endInsertRows()
        if row > 0:  # the heading's last row before it is no longer its last
            self.dataChanged.emit(self.index(row - 1), self.index(row - 1))
        self.countChanged.emit()

    def heading_at(self, row: int) -> Heading | None:
        """The heading row `row` belongs to: its own, a song's under it, or its "…and N more";
        None for the Sync group's rows."""
        if (
            not 0 <= row < len(self._rows)
            or self._rows[row][1] < 0
            or (self._rows[row][0] == "sync")
        ):
            return None
        return self._shown[self._rows[row][1]]

    def entry_at(self, row: int) -> Entry | None:
        h = self.heading_at(row)
        return h.entry if h is not None else None

    def every_entry(self) -> tuple[tuple[Entry, ...], tuple[Entry, ...]]:
        """The entries as last found, and those dismissed."""
        return tuple(self._survey.entries), tuple(self._survey.dismissed)

    def entries_of(self, *kinds: str) -> list[Entry]:
        """The entries of `kinds` not dismissed, as last found: the tour's."""
        return [e for e in self._survey.entries if e.kind in kinds]

    def entry_of_kind(self, kind: str, title: str) -> Entry | None:
        """The first entry of `kind` titled `title`, as last found (the tour's)."""
        return next((e for e in self._survey.entries if e.kind == kind and e.title == title),
                    None)  # fmt: skip

    def suggestions_for(self, songs: Iterable[int]) -> list[Entry]:
        """The albums of `songs` lacking a good cover, as their entries: what Find covers… looks
        up for a selection."""
        albums = {self._page.albums.get(s) for s in songs}
        return [e for e in self.entries_of(*COVERS) if e.album in albums]

    # ---------- a row ----------

    def row(self, n: int) -> dict[str, Any] | None:
        """Row n as the page shows it, made when first asked for; a song's title, artist and
        album read then, a page of the rows after it at once."""
        if not 0 <= n < len(self._rows):
            return None
        made = self._made.get(n)
        if made is None:
            kind, i, value = self._rows[n]
            if kind in SYNC_ROWS:
                made = self._made[n] = {**self._sync_row(kind, i, value), **self._edges(n)}
                return made
            h = self._shown[i]
            if kind == "head":
                made = heading_row(h, self._spreads.get(id(h.entry), ()))
            elif kind == "song":
                read = self._song(n, value)
                own = self._entry_of(h, value) if h.entry.kind == attention.MISNAMED else None
                broken = value in self._page.unreadable  # its ▶ faded, saying why (#156)
                made = {**song_row(h.entry.kind, read.path, read.title, read.artist, read.album,
                                   self._parts(h, value, read), own),
                        "song": value, "playable": not broken,
                        "playNote": play_note(self.facts([value])) if broken else ""}  # fmt: skip
            else:
                made = {**BLANK, "type": "more", "title": more_text(value)}
            made = {**made, **self._edges(n)}
            self._made[n] = made
        return made

    def _edges(self, n: int) -> dict[str, bool]:
        """Whether row n is its card's first and its last: a heading starts one, and the grid
        under the Sync chip is one of its own."""
        kind = self._rows[n][0]
        return {"first": kind in HEADS or (kind == "sync" and n == 0),
                "last": n + 1 == len(self._rows) or self._rows[n + 1][0] in HEADS}  # fmt: skip

    def _sync_row(self, kind: str, i: int, value: int) -> dict[str, Any]:
        if kind == "synchead":
            n, of = len(self._sync_shown), len(self._sync.rows)
            line = f"{n:,}" if n == of else syncrows.left_text(n, of)
            return {**BLANK, "type": "head", "title": LABELS[SYNC], "line": line, "icon": SYNC,
                    "tone": SYNC}  # fmt: skip
        if kind == "syncmore":
            return {**BLANK, "type": "more", "title": more_text(value), "about": SYNC}
        r = self._sync_shown[i]
        pills = [{"name": name, "color": color} for name, color in r.pills]
        return {**BLANK, "type": SYNC, "title": r.title, "artist": r.artist, "about": r.id,
                "problem": r.problem, "pills": pills, "line": r.text}  # fmt: skip

    def _entry_of(self, h: Heading, song: int) -> Entry | None:
        """The entry of a kind's heading (headings.SINGLES) about `song`, its own."""
        found = self._by_song.get(id(h))
        if found is None:
            found = self._by_song[id(h)] = {e.song: e for e in h.every if e.song is not None}
        return found.get(song)

    def entries_for(self, kind: str, songs: Iterable[int]) -> list[Entry]:
        """The entries of `kind` not dismissed about `songs`, as last found, in their order."""
        wanted = set(songs)
        return [e for e in self._survey.entries if e.kind == kind and e.song in wanted]

    def _parts(self, h: Heading, song: int, read: SongRead) -> list[dict[str, Any]]:
        """What a song's row shows in the album's place under an album whose songs differ (its
        values, `album_parts`) or tags that differ from the path (`path_parts`); none
        elsewhere."""
        e = h.entry
        if e.kind == attention.PATH:
            return path_parts(folders.diffs_of(read.path_diff))
        at = self._at.get(id(e), -1)  # a dismissed album's (under Ignored): none, its album
        shown = self._survey.shown(song) if e.kind == attention.ALBUM_DIFFERS else ()
        hit = next((x for x in shown if x.entry == at), None)
        if hit is None:
            return []
        cover = song_cover(song, read.path, read.size, read.mtime_ns, read.has_cover, None)
        return album_parts(hit.has, self._survey.spreads.get(at, ()), cover)

    def _song(self, n: int, song: int) -> SongRead:
        found = self._songs.get(song)
        if found is None:
            wanted = [s for kind, _, s in self._rows[n : n + PAGE]
                      if kind == "song" and s not in self._songs]  # fmt: skip
            marks = ", ".join("?" * len(wanted))
            for i, *read in self._read().execute(
                "SELECT id, path, title, artist, album, path_diff, size, mtime_ns, has_cover"
                f" FROM song WHERE id IN ({marks})",
                wanted,
            ):
                self._songs[int(i)] = SongRead(str(read[0]), read[1], read[2], read[3], read[4],
                                               int(read[5] or 0), int(read[6] or 0),
                                               bool(read[7]))  # fmt: skip
            found = self._songs.get(song, SongRead(""))  # gone since it was found
        return found

    def song_at(self, n: int) -> int | None:
        """The song row n stands for; None for a heading or "…and N more"."""
        if 0 <= n < len(self._rows) and self._rows[n][0] == "song":
            return self._rows[n][2]
        return None

    def _key_at(self, n: int) -> int:
        """Row n's place among the songs' rows; -1 for another row."""
        if self.song_at(n) is None:
            return -1
        return sum(1 for kind, _, _ in self._rows[:n] if kind == "song")

    def _row_of(self, key: tuple[tuple[str, str], int] | None) -> int:
        if key is None:
            return -1
        for n, (kind, i, song) in enumerate(self._rows):
            if kind == "song" and (self._shown[i].key, song) == key:
                return n
        return -1

    # ---------- the selection ----------

    def _selection_changed(self) -> None:
        self._selected = self._selection.songs()
        if self._rows:
            last = self.index(len(self._rows) - 1)
            self.dataChanged.emit(self.index(0), last, [self._role("selected"),
                                                       self._role("current")])  # fmt: skip
        self.selectionChanged.emit()

    @Slot(int, bool, bool)
    def click(self, row: int, ctrl: bool, shift: bool) -> None:
        """A click on a song's row: it alone selected; with Ctrl (Cmd) it added or taken away,
        wherever it is listed; with Shift the rows from the anchor to it. On a row of the Sync
        group's grid, that row alone."""
        listing = self.sync_at(row)
        if listing is not None:
            self._select_sync(listing.id)
            self.syncOpened.emit(listing.id)
            return
        at = self._key_at(row)
        if at >= 0 and self._selection.click(self._keys, at, ctrl, shift):
            self._sync_at = ""
            self._selection_changed()

    @Slot(int)
    def toggle(self, row: int) -> None:
        """A song's checkbox: it added to the selection or taken away."""
        self.click(row, True, False)

    @Slot(int, int, int, result=int)
    def press(self, key: int, modifiers: int, page: int) -> int:
        """A key on the list (R6.9), as Songs' are: ↑ and ↓, Page Up and Page Down, Home and End
        move the current song's row; Ctrl+A (Cmd+A) selects every song of the headings listed,
        the rest of a long one's too; Esc clears. The row to bring into view, -1 for none, or
        NOT_MINE."""
        name, shift = key_name(key, modifiers)
        if name == "clear" and self._sync_at:
            self._select_sync("")
            return -1
        to = self._press_sync(name, page)
        if to is not None:
            return to
        if name == "all":
            self._sync_at = ""
            self._selection.select_all(self._all_keys)
            self._selection_changed()
            return -1
        at = self._selection.press(self._keys, name, shift, page)
        if at == NOT_MINE:
            return NOT_MINE
        self._selection_changed()
        return self._row_of(self._keys[at]) if 0 <= at < len(self._keys) else -1

    @Slot()
    def selectAll(self) -> None:  # noqa: N802
        self._selection.select_all(self._all_keys)
        self._selection_changed()

    @Slot()
    def clearSelection(self) -> None:  # noqa: N802
        self._selection.clear()
        self._selection_changed()

    def select_songs(self, songs: Sequence[int]) -> None:
        """Exactly those of `songs` listed selected, as the tour shows a selection, the first of
        them the current row (the row clicked last, its ▶, L09) and brought into view."""
        wanted = set(songs)
        chosen = [k for k in self._all_keys if k[1] in wanted]
        self._selection.select(self._all_keys, chosen)
        self._selection.current = chosen[0] if chosen else None
        self._selection_changed()
        rows = [n for n, (kind, _, song) in enumerate(self._rows)
                if kind == "song" and song in wanted]  # fmt: skip
        self.revealRow.emit(rows[0] if rows else -1)

    def selected_songs(self) -> list[int]:
        """The songs selected, in the page's order, each once."""
        return self._selection.chosen_songs(self._all_keys)

    def selected_count(self) -> int:
        return len(self._selected)

    def last_song(self) -> int | None:
        """The song the Problems panel shows of the selection (R2.8.1): the one clicked last when
        it is selected, else the first selected; None for none."""
        current = self._selection.current
        if current is not None and current[1] in self._selected:
            return current[1]
        chosen = self.selected_songs()
        return chosen[0] if chosen else None

    def facts(self, songs: Iterable[int]) -> list[SongFacts]:
        """What the selection bar asks of `songs` (SongFacts)."""
        s, page = self._survey, self._page
        return [
            SongFacts(frozenset(s.entries[h.entry].kind for h in s.hits(song)),
                      page.albums.get(song), song in page.unreadable)
            for song in songs
        ]  # fmt: skip

    def readable(self) -> list[int]:
        """The songs selected whose files can be read, in the page's order."""
        return [s for s in self.selected_songs() if s not in self._page.unreadable]

    # ---------- a song's right-click menu (SongMenu.qml) ----------

    def is_selected(self, row: int) -> bool:
        """Whether row `row`'s song is selected (wherever it is listed)."""
        song = self.song_at(row)
        return song is not None and song in self._selected

    def songs_at(self, row: int) -> list[int]:
        """The songs a right click on row `row` stands for, as a list of songs' (R7.2): the
        selection, in the page's order, when the row's song is in it; else the row's song alone;
        none for a heading's row."""
        song = self.song_at(row)
        if song is None:
            return []
        return self.selected_songs() if song in self._selected else [song]

    def path_at(self, row: int) -> str | None:
        """Row `row`'s song's path under the root (Show in folder); None for another row."""
        song = self.song_at(row)
        return self._song(row, song).path or None if song is not None else None

    @Slot(int, result=bool)
    def problemsAt(self, row: int) -> bool:  # noqa: N802
        """Whether the Problems panel has something to show of row `row`'s song (the menu's
        Problems, R2.8.1)."""
        song = self.song_at(row)
        return song is not None and (bool(self._survey.shown(song)) or song in self._sync.songs)

    @Slot(int, result=int)
    def albumAt(self, row: int) -> int:  # noqa: N802
        """The album the songs a right click on row `row` stands for are on (the menu's Album
        art…); -1 when they aren't one album's."""
        albums = {self._page.albums.get(s) for s in self.songs_at(row)}
        found = albums.pop() if len(albums) == 1 else None
        return -1 if found is None else found

    @Slot(result=int)
    def currentRow(self) -> int:  # noqa: N802
        """The current song's row, which the Menu key opens the menu on (R18.2); -1 for none."""
        return self._row_of(self._selection.current)

    def queue_from(self, row: int) -> tuple[list[int], str]:
        """A song's ▶ (Player.playFrom, #155 item 7): that song alone, now; none for another row
        or a file that couldn't be read."""
        song = self.song_at(row)
        if song is None or song in self._page.unreadable:
            return [], SOURCE
        return [song], SOURCE

    def queue_from_selection(self) -> tuple[list[int], str]:
        """The selection bar's Play (Player.playSelection): the songs selected that can be read,
        in the page's order."""
        return self.readable(), SOURCE

    # ---------- QAbstractListModel ----------

    def _role(self, name: str) -> int:
        return int(Qt.ItemDataRole.UserRole) + ROLES.index(name)

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008, N802
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict[int, QByteArray]:  # noqa: N802
        base = int(Qt.ItemDataRole.UserRole)
        return {base + i: QByteArray(n.encode()) for i, n in enumerate(ROLES)}

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = 0) -> Any:
        i = role - int(Qt.ItemDataRole.UserRole)
        if not 0 <= i < len(ROLES):
            return None
        n = index.row()
        if ROLES[i] in ("selected", "current"):
            listing = self.sync_at(n)
            if listing is not None:
                return listing.id == self._sync_at
            song = self.song_at(n)
            if song is None:
                return False
            if ROLES[i] == "selected":
                return song in self._selected
            return self._selection.current == (self._shown[self._rows[n][1]].key, song)
        made = self.row(n)
        return None if made is None else made[ROLES[i]]

    def _get_bar(self) -> list[dict[str, object]]:
        return bar_actions(self.facts(self.selected_songs()))

    count = QtProperty(int, lambda self: len(self._rows), notify=countChanged)
    chips = QtProperty(list, lambda self: chips_of(
        self.chip_counts(), self._chip, self._paired or bool(self._sync.rows), self._kind
    ), notify=chipsChanged)  # fmt: skip
    syncKinds = QtProperty(list, lambda self: list(syncrows.KINDS), constant=True)
    syncMenu = QtProperty(dict, lambda self: syncrows.menu_of(self._sync_n, self._kind),
                          notify=chipsChanged)  # fmt: skip
    chip = QtProperty(str, lambda self: self._chip, notify=chipsChanged)
    coveredText = QtProperty(str, covered_line, notify=chipsChanged)
    loading = QtProperty(bool, lambda self: self._pending or not self._found_once,
                         notify=countChanged)  # fmt: skip
    emptyText = QtProperty(str, empty_text, notify=countChanged)
    selectionCount = QtProperty(int, selected_count, notify=selectionChanged)
    selectionText = QtProperty(str, lambda self: selection_text(len(self._selected)),
                               notify=selectionChanged)  # fmt: skip
    barActions = QtProperty(list, _get_bar, notify=selectionChanged)
    playNote = QtProperty(str, lambda self: play_note(self.facts(self.selected_songs())),
                          notify=selectionChanged)  # fmt: skip
    checkedCount = QtProperty(int, checked, notify=choicesChanged)
    barText = QtProperty(str, lambda self: bar_text(self.checked() - (d := self._deleted()), d),
                         notify=choicesChanged)  # fmt: skip
    moveLabel = QtProperty(str, lambda self: CLEAN if self._deleted() else MOVE,
                           notify=choicesChanged)  # fmt: skip
    moveTip = QtProperty(str, lambda self: move_tip(self.checked(), self._deleted()),
                         notify=choicesChanged)  # fmt: skip


# ---------- Merge for an artist's or an album's names ----------


class NameMerge(QObject):
    """Merge for an artist's or an album's names (R2.8): the dialog of the Edit tags panel's bulk
    tools (ToolDialog.qml) over the songs with any of the names, the name to keep chosen among
    them (the most used at first), the preview of the files that change (preview.Preview), and its
    save: a batch on a thread of its own with its progress in the footer, Cancel, the files that
    failed named with Retry, one entry in the change history and the message with Undo (R4.7,
    R4.9). As musikata.genres' Genres does for a genre; `write`, `history`, `saved`, `undoable`,
    `executor` and `available` as there."""

    changed = Signal()
    _progressed = Signal(int, int, str)
    _done = Signal(object)

    def __init__(
        self,
        root: str,
        read: Callable[[], sqlite3.Connection],
        write: Callable[[Job], Written] | None,
        history: ChangeHistory | None = None,
        saved: Callable[[Sequence[Written]], object] | None = None,
        undoable: bool = True,
        executor: Executor | None = None,
        available: Callable[[], bool] = lambda: True,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._read, self._write = root, read, write
        self._history, self._saved, self._available = history, saved, available
        self._undoable = undoable and history is not None
        self._executor = executor
        self._searcher = Searcher(self)
        self._preview = Preview(root, parent=self)
        self._entry: Entry | None = None
        self._into = ""
        self._songs: list[Song] = []
        self._loading = False
        self._ticket = 0
        self._batch: Batch[Written] | None = None
        self._progress = (0, 0)
        self._failed: list[Failed] = []
        self._problem = ""
        self._description = ""
        self._closed = False
        self._progressed.connect(self._on_progress)
        self._done.connect(self._on_done)
        self._preview.changed.connect(self.changed)

    def open(self, entry: Entry) -> None:
        """The merge of a names entry's spellings (NAMES_ARTIST or NAMES_ALBUM), the most used
        chosen; its songs read off the GUI thread."""
        if self._batch is not None or entry.kind not in (attention.NAMES_ARTIST,
                                                         attention.NAMES_ALBUM):  # fmt: skip
            return
        self._entry, self._into, self._songs = entry, entry.names[0], []
        self._failed, self._problem = [], ""
        self._ticket += 1
        ticket, read, root = self._ticket, self._read, self._root
        self._loading = True
        self._plan()

        def work() -> list[Song]:
            found = attention.songs_of(read(), entry.kind, entry.key)
            return [Song(scanner.full_path(root, p), t) for p, t in found]

        def then(songs: list[Song] | None) -> None:
            if ticket == self._ticket and not self._closed:
                self._loading, self._songs = False, songs or []
                self._plan()

        self._searcher.submit("songs", work, then)

    def _plan(self) -> None:
        e = self._entry
        if e is None:
            planned = Planned((), (), ())
        else:
            planned = attention.merge_names(self._songs, e.kind, e.names, self._into)
        self._preview.show(planned, self._undoable)
        self.changed.emit()

    @Slot(str, "QVariant")
    def setOption(self, name: str, value: Any) -> None:  # noqa: N802
        """The spelling to keep ("into"), one of the entry's."""
        if self._entry is None or self._batch is not None:
            return
        if name != "into":
            raise ValueError(f"no such option: {name}")
        if str(value) in self._entry.names:
            self._into = str(value)
            self._plan()

    @Slot(str)
    def toggleField(self, name: str) -> None:  # noqa: N802
        self.setOption("into", name)

    @Slot()
    def close(self) -> None:
        """Cancel, ×, or Esc: nothing saved; while a save goes on, it stops before its next
        file."""
        if self._batch is not None:
            self._batch.cancel()
            return
        if self._entry is not None:
            self._entry, self._songs, self._failed = None, [], []
            self._ticket += 1
            self._preview.show(Planned((), (), ()))
            self.changed.emit()

    def description_of(self, songs: int) -> str:
        """The save's entry in the change history (R4.9): Artist lumen drift merged into Lumen
        Drift on 3 songs."""
        e = self._entry
        if e is None:
            return ""
        what = "Artist" if e.kind == attention.NAMES_ARTIST else "Album"
        gone = panel.and_text([n for n in e.names if n != self._into])
        return f"{what} {gone} merged into {self._into} on {plural(songs, 'song')}"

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
            self._description = self.description_of(len(jobs))
        record = self._history.recording() if self._history is not None else None
        batch: Batch[Written] = Batch(jobs, self._write, self._progressed.emit, record=record,
                                      action=NAMES, description=self._description)  # fmt: skip
        self._batch, self._progress, self._failed = batch, (0, len(jobs)), []
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="names")
        self.changed.emit()
        self._executor.submit(self._run, batch, jobs)

    def _run(self, batch: Batch[Written], jobs: list[Job]) -> None:
        try:
            out = batch.run()
        except Exception as e:  # noqa: BLE001  (the batch fails its files, never itself; logged)
            log.exception("merging names failed")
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
        self._entry = None
        self._preview.show(Planned((), (), ()))
        self.changed.emit()

    def set_undoable(self, on: bool) -> None:
        """Keep a history of tag changes (R4.9), changed in Settings (R13.3): whether the next
        save is kept for Undo, and what its preview says."""
        self._undoable = on and self._history is not None

    def shut(self) -> None:
        """For closing the window: a save going on stops before its next file and is waited for;
        nothing starts after. What the threads held is let go (A1.3)."""
        self._closed = True
        if self._batch is not None:
            self._batch.cancel()
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._batch = None
        self._searcher.wait()
        self._saved = self._history = self._write = None
        self._available = _gone

    def _get_options(self) -> dict[str, Any]:
        e = self._entry
        if e is None:
            return {}
        fields = [{"name": n, "label": f"{n} ({c:,})", "chosen": n == self._into}
                  for n, c in zip(e.names, e.counts, strict=True)]  # fmt: skip
        return {"fields": fields, "single": True, "choose": "into"}

    def _get_title(self) -> str:
        e = self._entry
        if e is None:
            return ""
        return (
            "Merge into one artist"
            if e.kind == attention.NAMES_ARTIST
            else ("Merge into one album")
        )

    def _get_about(self) -> str:
        e = self._entry
        if e is None:
            return ""
        fields = "artist and album artist" if e.kind == attention.NAMES_ARTIST else "album"
        names = panel.and_text(list(e.names)).replace(" and ", " or ")
        return f"Every song whose {fields} is {names} gets the name chosen; the most used at first."

    def _get_footer(self) -> str:
        if self._batch is not None:
            return progress_text(*self._progress)
        if self._loading:
            return "Reading the songs…"
        return footer_text(*self._preview.counts(), undoable=self._undoable)

    def _get_save_label(self) -> str:
        if self._failed:
            return f"Retry {plural(len(self._failed), 'file')}"
        return save_text(self._preview.counts()[0])

    def _get_save_later(self) -> str:
        if self._batch is not None:
            return "A save is going on"
        if self._failed:
            return ""
        return "" if self._preview.chosen() else "Nothing to save"

    opened = QtProperty(bool, lambda self: self._entry is not None, notify=changed)
    tool = QtProperty(str, lambda self: "merge" if self._entry is not None else "", notify=changed)
    title = QtProperty(str, _get_title, notify=changed)
    about = QtProperty(str, _get_about, notify=changed)
    count = QtProperty(int, lambda self: len(self._songs), notify=changed)
    options = QtProperty(dict, _get_options, notify=changed)
    problem = QtProperty(str, lambda self: self._problem, notify=changed)
    preview = QtProperty(QObject, lambda self: self._preview, constant=True)
    footer = QtProperty(str, _get_footer, notify=changed)
    saveLabel = QtProperty(str, _get_save_label, notify=changed)
    saveLater = QtProperty(str, _get_save_later, notify=changed)
    saving = QtProperty(bool, lambda self: self._batch is not None, notify=changed)


def _gone() -> bool:
    return False


# ---------- the actions and Ignore ----------


def _tags_of(index: db.Index) -> Callable[[str], Tags | None]:
    """A song's tags as the index holds them, by its path: what a dismissal's key is made of."""

    def tags_of(path: str) -> Tags | None:
        song = ratings.song_of(index.read(), path)
        return song.tags if song is not None else None

    return tags_of


def logged(
    root: str,
    index: db.Index,
    kept: Sequence[rootfiles.Dismissal],
    journal: sync_journal.Journal | None,
) -> None:
    """Dismissals and restorals kept in ignored.json, logged in the sync log as `dismiss` and
    `restore` entries by their key (R20.24, A8.11: ignored.json travels as entries, never as a
    file), while the library is paired; a fault there is logged and passed by."""
    if journal is None or not journal.logging or not kept:
        return

    tags_of = _tags_of(index)
    try:
        journal.log([
            (sync_journal.restored if d.modified == attention.RESTORED else sync_journal.dismissed)(
                sync_journal.key_of(root, d.kind, d.about, d.hash, tags_of)
            ) for d in kept
        ])  # fmt: skip
    except Exception:  # noqa: BLE001  (kept in ignored.json all the same)
        log.exception("a dismissal couldn't be logged for sync")


class Attention(QObject):
    """Needs attention's actions (R2.8) on the headings of `model`, the Problems panel's cards
    (musikata.problems) and the page's selection: Edit tags on `edit` (the Edit tags panel,
    musikata.edittags), Album art on `art` (musikata.albumart), Merge on `genres`
    (musikata.genres) or `names` (`NameMerge`), Review… on `copies` (musikata.duplicates' dialog,
    R2.12), Fix encoding… on `encoding` (musikata.encodings' dialog, R4.10), Infer… on `infer`
    (musikata.infer's, R3), Find covers… on `online` (musikata.coversonline's, R16.4.1), an
    album's Look up… on `lookup` (musikata.tagsonline's, R16.5), Identify… on `identify`
    (musikata.identify's, R16.6), Rename through `rename` (musikata.renaming's Renamer, a file
    with the wrong extension), Retry through `retry` (Library.read_again), Show in folder
    through `reveal` (a command, or the folder opened by `open_folder`), Ignore and Restore. A
    dismissal or a restoral is written into the root's ignored.json (read again and merged first)
    and the index on `executor` (its own thread when None) at `clock`'s time, or the index only
    when `.musikata` can't be written (R1.5.2); the page is found again then. With `watching`,
    `.musikata` is watched for another computer's dismissals. `history` says why one couldn't be
    kept. A playlist's missing entry (R8.7) is its page's, Find there (decision 1)."""

    took = Signal(object)  # other copies' dismissals taken here (R20.24), by key: sync's
    _took = Signal(object, bool)  # from the worker: those, and whether any was written
    _kept = Signal(str)  # a dismissal or a restoral kept (""), or why not
    _reread = Signal()
    _fallback = Signal(str)  # Show in folder had no way to select the file: its folder opened

    def __init__(
        self,
        root: str,
        index: db.Index,
        model: AttentionModel,
        clock: Clock,
        edit: QObject | None = None,
        art: QObject | None = None,
        genres: QObject | None = None,
        names: NameMerge | None = None,
        history: ChangeHistory | None = None,
        copies: Duplicates | None = None,
        encoding: FixEncoding | None = None,
        infer: InferFromPath | None = None,
        watching: bool = True,
        online: QObject | None = None,
        lookup: QObject | None = None,
        identify: QObject | None = None,
        executor: Executor | None = None,
        reveal: Callable[[str], list[str] | None] | None = None,
        run: Callable[[list[str]], bool] = run_file_manager,
        open_folder: Callable[[str], object] | None = None,
        retry: Callable[[str], object] | None = None,
        rename: Callable[[Sequence[Entry]], object] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._root, self._index, self._model, self._clock = root, index, model, clock
        self._retry = retry
        self.rename = rename
        self._edit, self._art, self._genres, self._names = edit, art, genres, names
        self._history, self._copies, self._encoding = history, copies, encoding
        self._infer, self._online = infer, online
        self._lookup, self._identify = lookup, identify
        self._watching = watching
        self._executor = executor
        self._reveal = reveal or (lambda p: reveal_command(p, sys.platform, shutil.which))
        self._run_command, self._open_folder = run, open_folder or open_in_file_manager
        self._musikata = rootfiles.folder_of(root)
        # where a dismissal and a restoral are logged in a paired library (R20.24, A8.10)
        self.journal: sync_journal.Journal | None = None
        self._watcher: watch.Watcher | None = None
        self._closed = False
        self._dismissing: dict[str, bool] = {}  # those still to take
        self._kept.connect(self._on_kept)
        self._took.connect(self._on_took)
        model.surveyed.connect(self._take)  # what is found again may be what one waits for
        self._reread.connect(self._on_reread)
        self._fallback.connect(self._on_fallback)

    def _submit(self, job: Callable[[], object]) -> None:
        if self._closed:
            return
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="attention")
        self._executor.submit(self._guarded, job)

    @staticmethod
    def _guarded(job: Callable[[], object]) -> None:
        try:
            job()
        except Exception:  # noqa: BLE001  (a job that breaks is logged; MusiKata goes on)
            log.exception("a Needs attention job failed")

    # ---------- ignored.json read and watched (A2.8) ----------

    def start(self) -> None:
        """Reads the root's ignored.json into the index, off this thread; then watches
        `.musikata` for another computer's dismissals."""
        if self._watching and os.path.isdir(self._musikata):
            self._watcher = watch.Watcher(self._musikata, watch.Gatherer(self._clock), parent=self)
            self._watcher.ready.connect(self._on_ready)
        self.reread()

    def reread(self) -> None:
        """ignored.json read into the index again, off this thread; the list found again."""
        index, root = self._index, self._root

        def job() -> None:
            found = rootfiles.read_ignored(rootfiles.ignored_of(root))
            if found is not None and not found.broken:
                entries = found.entries
                index.write(lambda c: rootfiles.load_ignored(c, entries)).result()
            self._reread.emit()

        self._submit(job)

    @Slot()
    def _on_reread(self) -> None:
        if self._closed:
            return
        if self._watcher is not None:
            self._watcher.watch({"": self._musikata})
        self._model.refresh()

    @Slot()
    def _on_ready(self) -> None:
        assert self._watcher is not None
        if "" in self._watcher.take():
            self.reread()

    # ---------- the actions ----------

    @Slot(int, str)
    def act(self, row: int, action: str) -> None:
        """A heading's button (row `row` of the page, or a song's under it): "edit", "art",
        "merge", "review", "fix", "infer", "lookup", "online", "identify", "folder", "retry",
        "rename", "ignore" or "restore"; "trash" is the page's own (Move to trash, R2.11). A
        kind's heading (headings.SINGLES) acts on every entry under it (`act_on_all`)."""
        h = self._model.heading_at(row)
        if h is not None:
            self.act_on_all(h.every, action)

    def act_on_all(self, entries: Sequence[Entry], action: str) -> None:
        """An action on a kind's heading's entries (headings.SINGLES): Retry reads every file
        again, Rename renames every file whose new name is free, Fix encoding… opens over all
        their songs, Identify… on all their files, Ignore and Restore keep a dismissal or a
        restoral of each at once; one entry, or any other action, as `act_on` on the first."""
        if len(entries) <= 1 or action not in ("retry", "rename", "fix", IDENTIFY, "ignore",
                                                 "restore"):  # fmt: skip
            if entries:
                self.act_on(entries[0], action)
            return
        if action == IDENTIFY and online_identify.unavailable():
            return
        now = rootfiles.time_text(self._clock.now())
        if action == "ignore":
            self._keep([attention.dismissal_of(e, now) for e in entries], "ignored")
        elif action == "restore":
            self._keep([attention.restoral_of(e, now) for e in entries], "restored")
        elif action == "retry" and self._retry is not None:
            for e in entries:
                self._retry(e.about)
        elif action == "rename" and self.rename is not None:
            self.rename([e for e in entries if not e.taken])
        elif action == "fix" and self._encoding is not None:
            self._encoding.open_songs([e.song for e in entries if e.song is not None])
        elif action == IDENTIFY and self._identify is not None:
            self._identify.open_entries(list(entries))  # type: ignore[attr-defined]

    def act_on(self, e: Entry, action: str) -> None:
        """An action on the entry `e`, from Needs attention's heading or the Problems panel's card
        (musikata.problems, R2.8.1): as `act` says. Identify… does nothing while it is faded (a
        build with no AcoustID key: nothing is sent)."""
        if action == IDENTIFY and online_identify.unavailable():
            return
        if action == "ignore":
            self.ignore(e)
        elif action == "restore":
            self.restore(e)
        elif action == "edit" and self._edit is not None and e.album is not None:
            self._edit.editAlbum(e.album, None)  # type: ignore[attr-defined]
        elif action == "art" and self._art is not None and e.album is not None:
            self._art.openAlbum(e.album)  # type: ignore[attr-defined]
        elif action == "merge" and e.kind == attention.NAMES_GENRE and self._genres is not None:
            self._genres.merge_names(list(e.names))  # type: ignore[attr-defined]
        elif action == "merge" and self._names is not None:
            self._names.open(e)
        elif action == "review" and self._copies is not None:
            self._copies.open(e)
        elif action == "fix" and self._encoding is not None:
            self._encoding.open(e)
        elif action == "infer" and self._infer is not None:
            self._infer.open(e)
        elif action == "lookup" and self._lookup is not None:
            self._lookup.open(e)  # type: ignore[attr-defined]
        elif action == IDENTIFY and self._identify is not None:
            self._identify.open_entries([e])  # type: ignore[attr-defined]
        elif action == "online" and self._online is not None:
            self._online.open([e])  # type: ignore[attr-defined]
        elif action == "folder":
            self.show_in_folder(scanner.full_path(self._root, e.about))
        elif action == "retry" and self._retry is not None:
            self._retry(e.about)  # read again; the list is found again after (Library.read_again)
        elif action == "rename" and self.rename is not None and not e.taken:
            self.rename([e])  # renamed, read again, and the list found again after (Renamer)
        elif action not in ACTIONS:
            raise ValueError(f"no such action: {action}")

    @Slot(str)
    def actSelection(self, action: str) -> None:  # noqa: N802
        """The page's selection bar (L09): "infer", "edit", "art", "covers", "retry", "rename",
        "identify" or "fix" on the songs selected (bar_actions): Infer…, Edit tags, Album art…,
        Identify… on those that can be read; Find covers… on their albums lacking a good cover;
        Retry on the files that couldn't be read; Rename on those with the wrong extension whose
        new name is free; Fix encoding… on those in the wrong encoding."""
        if action == IDENTIFY and online_identify.unavailable():
            return
        model = self._model
        songs = model.selected_songs()
        readable = model.readable()
        facts = dict(zip(songs, model.facts(songs), strict=True))
        if action == "infer" and self._infer is not None and readable:
            self._infer.open_songs(readable)
        elif action == "edit" and self._edit is not None and readable:
            self._edit.edit_songs(readable)  # type: ignore[attr-defined]
        elif action == "art" and self._art is not None and readable:
            self._art.openSongs(readable, "")  # type: ignore[attr-defined]
        elif action == "covers" and self._online is not None:
            self._online.open(model.suggestions_for(readable))  # type: ignore[attr-defined]
        elif action == "retry" and self._retry is not None:
            broken = [s for s in songs if facts[s].unreadable
                      and attention.MISNAMED not in facts[s].kinds]  # fmt: skip
            for path in self.paths_of(broken):
                self._retry(path)
        elif action == "rename" and self.rename is not None:
            free = [e for e in model.entries_for(attention.MISNAMED, songs) if not e.taken]
            if free:
                self.rename(free)
        elif action == IDENTIFY and self._identify is not None:
            self._identify.open_songs(readable)  # type: ignore[attr-defined]
        elif action == "fix" and self._encoding is not None:
            wrong = [s for s in readable if attention.ENCODING in facts[s].kinds]
            self._encoding.open_songs(wrong)
        elif action not in ("infer", "edit", "art", "covers", "retry", "rename", IDENTIFY, "fix"):
            raise ValueError(f"no such action: {action}")

    def paths_of(self, songs: Sequence[int]) -> list[str]:
        """The paths of `songs` under the root, in that order."""
        if not songs:
            return []
        marks = ", ".join("?" * len(songs))
        found = dict(self._index.read().execute(
            f"SELECT id, path FROM song WHERE id IN ({marks})", list(songs)))  # fmt: skip
        return [str(found[s]) for s in songs if s in found]

    @Slot(int)
    def copyError(self, row: int) -> None:  # noqa: N802
        """Copy (R2.8): the exact error of the file that couldn't be read at row `row`, onto the
        clipboard, as a bug report or a search wants it."""
        e = self._model.entry_at(row)
        if e is not None and e.error:
            QGuiApplication.clipboard().setText(e.error)

    def show_in_folder(self, path: str) -> None:
        """Show in folder (R2.8): the system's file manager, the file selected where it can be,
        else its folder opened; off this thread, as a file manager may take a moment."""
        command = self._reveal(path)
        folder = os.path.dirname(path)
        run = self._run_command

        def job() -> None:
            if command is None or not run(command):
                self._fallback.emit(folder)

        self._submit(job)

    @Slot(QObject, int)
    def showRow(self, model: QObject, row: int) -> None:  # noqa: N802
        """Show in folder on a row of Folders (R2.9.6): its folder or file shown there, as
        Show in folder shows an entry's."""
        path = model.path_at(row)  # type: ignore[attr-defined]
        if path is not None:
            self.show_in_folder(scanner.full_path(self._root, path))

    @Slot(str)
    def _on_fallback(self, folder: str) -> None:
        self._open_folder(folder)

    def ignore(self, e: Entry) -> None:
        """Ignore (R2.8): the entry dismissed until its file changes, kept in ignored.json and
        the index; the list found again."""
        self._keep([attention.dismissal_of(e, rootfiles.time_text(self._clock.now()))], "ignored")

    def _keep(self, kept: Sequence[rootfiles.Dismissal], what: str) -> None:
        """Dismissals (or restorals) kept in ignored.json and the index, off this thread, at
        once; the page found again then, or why they couldn't be kept said."""
        kept = list(kept)
        index, musikata, root, journal = self._index, self._musikata, self._root, self.journal

        def job() -> None:
            why = ""
            if rootfiles.writable(musikata):
                try:
                    rootfiles.save_ignored(rootfiles.ignored_of(root), kept)
                except rootfiles.IgnoredError as err:
                    why = err.why
                else:
                    logged(root, index, kept, journal)
            else:
                # its kind, not what it is about, which may be an artist's or an album's name
                # (R14.2)
                log.warning("%s can't be written: %d dismissals (%s) are kept in this computer's"
                            " index only", musikata, len(kept), kept[0].kind)  # fmt: skip
            if not why:
                index.write(lambda c: rootfiles.load_ignored(c, kept)).result()
            self._kept.emit(f"It wasn't {what}: {why}" if why else "")

        self._submit(job)

    # ---------- other copies' dismissals (R20.24) ----------

    @Slot(object)
    def take_dismissals(self, waiting: Mapping[str, bool]) -> None:
        """Dismissals (True) and restorals made on other computers, by key, not taken here yet."""
        self._dismissing = dict(waiting)
        self._take()

    def _take(self, _survey: object = None) -> None:
        """Those waiting matched to what is found here (`sync.dismissals`), off this thread, and
        kept as this computer's own are, but for the log, which has them."""
        if not self._dismissing or self._closed:
            return
        pending, (entries, gone) = dict(self._dismissing), self._model.every_entry()
        index, root = self._index, self._root
        changed = rootfiles.time_text(self._clock.now())

        def job() -> None:
            made = dismissals.take(
                pending, entries, gone,
                lambda e: sync_journal.key_of(root, e.kind, e.about, e.hash, _tags_of(index)),
                changed,
            )  # fmt: skip
            if made.kept:
                try:
                    rootfiles.save_ignored(rootfiles.ignored_of(root), made.kept)
                except rootfiles.IgnoredError as err:  # tried again when the page is found again
                    log.warning("other computers' dismissals wait: %s", err.why)
                    return
                index.write(lambda c: rootfiles.load_ignored(c, made.kept)).result()
            if made.taken:
                self._took.emit(dict(made.taken), bool(made.kept))

        self._submit(job)

    @Slot(object, bool)
    def _on_took(self, taken: Mapping[str, bool], wrote: bool) -> None:
        self._dismissing = {k: v for k, v in self._dismissing.items() if taken.get(k) is not v}
        self.took.emit(taken)
        if wrote and not self._closed:
            self._model.refresh()

    def restore(self, e: Entry) -> None:
        """Restore (R2.8, the Ignored chip): the problem shown again, and its marks, on every
        computer sharing the root: a newer dismissal that dismisses nothing
        (attention.restoral_of), kept as Ignore keeps one."""
        self._keep([attention.restoral_of(e, rootfiles.time_text(self._clock.now()))], "restored")

    @Slot(str)
    def _on_kept(self, why: str) -> None:
        if self._closed:
            return
        if why and self._history is not None:
            self._history.say(why)
        self._model.refresh()

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"attention": "names"} chooses that chip in Needs attention;
        with "pick", the songs at those paths are selected there."""
        if step.get("view") != "attention":
            return
        self._model.choose(str(step.get("attention", headings.ALL)))
        paths = list(step.get("pick", []))
        if paths:
            marks = ", ".join("?" * len(paths))
            found = dict(self._index.read().execute(
                f"SELECT path, id FROM song WHERE path IN ({marks})", paths))  # fmt: skip
            self._model.select_songs([int(found[p]) for p in paths if p in found])

    def close(self) -> None:
        """Stops watching and waits for a job going on; nothing starts after. What the threads
        held is let go (A1.3)."""
        self._closed = True
        if self._watcher is not None:
            self._watcher.close()
            self._watcher = None
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        self._edit = self._art = self._genres = self._names = self._history = None
        self._copies = self._encoding = self._infer = self._online = self._lookup = None
        close = getattr(self.rename, "close", None)
        if callable(close):
            close()  # a rename going on finished first (renaming.Renamer)
        self._identify = self.rename = None


def open_in_file_manager(folder: str) -> None:
    """The folder opened in the system's file manager: what Show in folder falls back on."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
