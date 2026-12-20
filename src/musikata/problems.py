"""A song's problems in the library views (R2.8.1, R2.8.2, L29, L31, L33, L34): the marks on songs
and the dots on folders, and the Problems panel.

- **Marks** (`Marks`): what Needs attention's survey (musikata_core.problems.survey, found with the
  page's list on the search thread, attention.AttentionModel) says of each song and folder, looked
  up by id or path as a view's rows are read: a song's mark, amber, red for a file that couldn't
  be read, its tooltip naming its problems in words ("2 copies · tags differ from the path",
  `mark_tip`); a folder's dot, of every song beneath it, its tooltip counting them by kind ("3
  songs with copies · 2 whose tags differ from the path · 1 file couldn't be read", `dot_tip`); a
  file that couldn't be read and was ignored, dimmed (`IGNORED_TIP`); an album tile's dot, of its
  songs, as a folder's ("2 songs with copies · the album's songs differ in year", `album_tip`).
- **The Problems panel** (`ProblemsPanel`): docked on the right where Edit tags opens, one of the
  two at a time (opening one closes the other, Edit tags asking first when its changes aren't saved,
  R4.2); it follows the selection of the view open (Folders, Songs, an album's, an artist's or a
  genre's page), showing the song clicked last and how many are selected. The song (its cover,
  title, artist and file), then each problem as a card (`cards_of`): its glyph, a heading, a line or
  two, its fix and **Ignore**, whose tooltip says what it covers; then the suggestions, quieter. A
  fix opens the dialog Needs attention opens (attention.Attention.act_on); only Ignore acts at once.
  The copies of a song (L29) a row each: Keep, Exact or Likely, the folder a link to the file
  (Folders opens it with the file selected, a step Back returns from, R6.11), and ▶ to hear that
  copy; a group problem's values (L31) a row each with its songs, each other than the song's own a
  link to its songs in Songs (`search_of`: a spelling exactly, a value whole); every song of the
  group has the card, the songs on its most used value too, which bear no mark. A file that couldn't
  be read (L34): what is wrong in a sentence (musikata_core.unreadable), its exact error to select
  or copy (the copy icon in its box), Retry (Library.read_again, through Needs attention's actions),
  Show in folder, Move to trash and Ignore. A file with the wrong extension (#155): what it is and
  what it is named ("An M4A file named .mp3"), and Rename ("Rename to Signal Fires.m4a",
  `rename_action`), faded and saying why when that name is taken. Every button is an icon alone (the
  owner's decisions, Dec 4), its tooltip what it does without its name, with the problem's numbers
  ("Choose the spelling you want for all 415 songs", `fix_tip`, #155), its name what a screen reader
  says; Ignore, an ear with a slash through it, comes last.

What each says is decided here as plain data and text (`mark_tip`, `dot_tip`, `cards_of`, …),
tested without a window; what needs attention, and which songs each entry is about, is
musikata_core.problems'."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core import attention, duplicates, encodings, folders, misnamed, problems, unreadable
from musikata_core.attention import Entry
from musikata_core.online import identify as online_identify
from musikata_core.problems import Hit, Spread, Survey

from . import syncrows
from .folders import FolderModel
from .history import LABELS
from .models import SongsModel, cover_url, plural, time_text

log = logging.getLogger(__name__)

IGNORED_TIP = "File cannot be read; its problem is ignored"  # L34, decision 4
NO_SONG = "Select a song to see what needs attention in it"
NOTHING = "Nothing needs attention in this song"
MINE = "The song you selected"  # its own row of copies or of a group's values (L29, L31)
ARTICLES = {"genre": "genre", "albumartist": "album artist"}


# ---------- marks (R2.8.2, L33) ----------


def kind_words(kind: str, e: Entry | None = None) -> str:
    """A problem in a few words, as a mark's tooltip lists it: 2 copies; tags differ from the
    path; artist spelled 2 ways; album's songs differ in year."""
    if kind == attention.COPIES:
        return f"{len(e.copies) if e is not None and e.copies else 2} copies"
    if kind in attention.NAMES:
        what = {attention.NAMES_ARTIST: "artist", attention.NAMES_ALBUM: "album"}.get(kind, "genre")
        return f"{what} spelled {len(e.names) if e is not None and e.names else 2} ways"
    if kind == attention.ALBUM_DIFFERS:
        fields = and_text([field_name(f) for f in e.fields]) if e is not None else ""
        return f"album's songs differ in {fields}" if fields else "album's songs differ"
    return {
        attention.PATH: "tags differ from the path",
        attention.ENCODING: "tags in the wrong encoding",
        attention.UNNAMED: "tags and path say nothing",
        attention.UNREADABLE: "file couldn't be read",
        attention.MISNAMED: "wrong extension",
    }.get(kind, kind)


def field_name(field: str) -> str:
    """A field as a sentence names it: year, album artist, cover."""
    return ARTICLES.get(field, LABELS.get(field, field).lower())


def and_text(parts: Sequence[str]) -> str:
    """Parts in a sentence: A; A and B; A, B and C."""
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def mark_tip(s: Survey, song: int) -> str:
    """A song's mark's tooltip (L33): its problems in words, in PROBLEMS' order; "" for none."""
    words: list[str] = []
    for h in s.hits(song):
        e = s.entries[h.entry]
        if problems.level_of(e.kind) == problems.PROBLEM:
            text = kind_words(e.kind, e)
            if text not in words:
                words.append(text)
    return capital(" · ".join(words))


# how a folder's dot's tooltip counts the songs beneath it of each kind (L33): the first named
# with its noun ("3 songs with copies"), the rest by their number ("2 whose tags differ")
DOT_WORDS = {
    attention.COPIES: "with copies",
    attention.PATH: "whose tags differ from the path",
    attention.NAMES_ARTIST: "whose artist is spelled another way",
    attention.NAMES_ALBUM: "whose album is spelled another way",
    attention.NAMES_GENRE: "whose genre is spelled another way",
    attention.ALBUM_DIFFERS: "that differ from their album",
    attention.ENCODING: "in the wrong encoding",
    attention.UNNAMED: "whose tags and path say nothing",
    attention.MISNAMED: "with the wrong extension",
    "sync": "to settle in Sync",
}


SYNC = "sync"  # a sync problem's kind, beside the survey's (R20.23)


def dot_tip(counts: Mapping[str, int]) -> str:
    """A folder's dot's tooltip (L33): the songs beneath it of each kind, counted: 3 songs with
    copies · 2 whose tags differ from the path · 1 file couldn't be read; "" for none."""
    parts: list[str] = []
    for kind in (*problems.PROBLEMS[:-1], SYNC, problems.PROBLEMS[-1]):
        n = counts.get(kind, 0)
        if not n:
            continue
        if kind == attention.UNREADABLE:
            parts.append(f"{plural(n, 'file')} couldn't be read")
        else:
            parts.append(f"{plural(n, 'song') if not parts else f'{n:,}'} {DOT_WORDS[kind]}")
    return " · ".join(parts)


def album_tip(counts: Mapping[str, int], fields: Sequence[str] = ()) -> str:
    """An album tile's dot's tooltip: its songs of each kind, counted, as a folder's are, the
    album's own spread said of the album: 2 songs with copies · the album's songs differ in year."""
    rest = {k: n for k, n in counts.items() if k != attention.ALBUM_DIFFERS}
    parts = [dot_tip(rest)] if rest else []
    if counts.get(attention.ALBUM_DIFFERS):
        named = and_text([field_name(f) for f in fields])
        parts.append(
            f"the album's songs differ in {named}" if named else "the album's songs differ"
        )
    return " · ".join(p for p in parts if p)


class Marks:
    """The survey as the views look it up (R2.8.2): a song's mark and its tooltip by its id, a
    folder's dot and its tooltip by its path, and whether a file that couldn't be read was
    ignored (dimmed). Empty until the first survey comes."""

    def __init__(self) -> None:
        self.survey = Survey()
        self._folders: dict[str, Any] = {}
        self._albums: dict[int, Any] = {}
        self._album_fields: dict[int, tuple[str, ...]] = {}
        self._sync: dict[int, list[syncrows.Row]] = {}  # each song's sync problems (R20.23)
        self._sync_folders: dict[str, int] = {}  # and how many songs with one, by folder, album
        self._sync_albums: dict[int, int] = {}
        self.revision = 0

    def take_sync(self, page: syncrows.Page) -> None:
        """Sync's problems as the grid has them now."""
        self._sync, self._sync_folders, self._sync_albums = page.about(), {}, {}
        for song in self._sync:
            path, album = page.places.get(song, ("", None))
            if album is not None:
                self._sync_albums[album] = self._sync_albums.get(album, 0) + 1
            folder = path.rpartition("/")[0]
            while True:
                self._sync_folders[folder] = self._sync_folders.get(folder, 0) + 1
                if not folder:
                    break
                folder = folder.rpartition("/")[0]
        self.revision += 1

    def sync_of(self, song: int | None) -> list[syncrows.Row]:
        """The song's sync problems: their cards (R2.8.1)."""
        return self._sync.get(song, []) if song is not None else []

    def take(self, survey: Survey) -> None:
        """A new survey: from now on the marks are its."""
        self.survey = survey
        self._folders = problems.rollup(survey)
        self._albums = problems.album_rollup(survey)
        self._album_fields = {
            int(e.album): e.fields
            for e in survey.entries
            if e.kind == attention.ALBUM_DIFFERS and e.album is not None
        }
        self.revision += 1

    def mark(self, song: int | None) -> str:
        if song is None:
            return ""
        return self.survey.mark(song) or (problems.WARN if song in self._sync else "")

    def tip(self, song: int | None) -> str:
        """A song's mark's tooltip; a file that couldn't be read whose problem was ignored, what
        its dimmed row says under the pointer (IGNORED_TIP)."""
        if self.dimmed(song):
            return IGNORED_TIP
        if song is None:
            return ""
        parts = [mark_tip(self.survey, song), *(sync_words(r) for r in self.sync_of(song))]
        return capital(" · ".join(p for p in parts if p))

    def dimmed(self, song: int | None) -> bool:
        return song is not None and song in self.survey.ignored

    def has(self, song: int | None) -> bool:
        """Whether the Problems panel has something to show of the song (the right-click menu's
        Problems): a problem, a suggestion, or a group problem it is on the most used value of."""
        return song is not None and (bool(self.survey.shown(song)) or song in self._sync)

    def _folder(self, folder: str) -> dict[str, int]:
        return {**self._folders.get(folder, {}), SYNC: self._sync_folders.get(folder, 0)}

    def _album(self, album: int) -> dict[str, int]:
        return {**self._albums.get(album, {}), SYNC: self._sync_albums.get(album, 0)}

    def dot(self, folder: str) -> str:
        return folder_dot(self._folder(folder))

    def dot_tip(self, folder: str) -> str:
        return dot_tip(self._folder(folder))

    def album_dot(self, album: int) -> str:
        """An album tile's dot (R2.8.2): its songs' problems rolled up, as a folder's are."""
        return folder_dot(self._album(album))

    def album_tip(self, album: int) -> str:
        return album_tip(self._album(album), self._album_fields.get(album, ()))


def folder_dot(counts: Mapping[str, int]) -> str:
    """A dot for the problems beneath it: red for a file that couldn't be read, amber for any
    other, a sync problem among them."""
    return problems.folder_mark(counts) or (problems.WARN if counts.get(SYNC) else "")


def sync_words(r: syncrows.Row) -> str:
    """A sync problem in a mark's tooltip: year changed on two computers; one over many songs as
    it is, a computer's name first: Laptop removed 1,204 songs."""
    return r.problem if r.whole else r.problem[:1].lower() + r.problem[1:]


def sync_card(r: syncrows.Row, i: int) -> dict[str, Any]:
    """A sync problem's card (R2.8.1): its words, and Settle…, which opens its panel; no Ignore,
    as the grid's rows have none."""
    many = r.whole and len(r.words) > 1
    return {
        "index": i, "entry": -1, "listing": r.id, "kind": SYNC, "level": problems.PROBLEM,
        "tone": "warn", "icon": "attention",
        "heading": f"{r.problem}, this one among them" if many else r.problem, "line": "",
        "error": "", "rows": [], "ignorable": False, "ignoreTip": "", "ignoreIcon": IGNORE_ICON,
        "actions": [_action("settle", "Settle…", "Choose what stands on every computer", False,
                            icon="sync")],
    }  # fmt: skip


# ---------- the panel's cards (R2.8.1, L29, L31, L34) ----------


def _action(
    name: str, label: str, tip: str, writes: bool = True, later: str = "", icon: str = ""
) -> dict[str, Any]:
    """A card's button: its words (or, `icon` given, an icon alone whose tooltip is `tip` and
    whose label is what a screen reader says), why it can't act now, and whether it changes the
    root's files (disabled while the root is read-only, R1.5.2)."""
    return {"name": name, "label": label, "tip": tip, "writes": writes, "later": later,
            "icon": icon}  # fmt: skip


# each fix (L35): what a screen reader says, its icon, and whether it changes the root's files
FIXES: dict[str, tuple[str, str, bool]] = {
    "infer": ("Infer…", "wand", True),
    "art": ("Album art…", "image", True),
    "lookup": ("Look up…", "globe", False),
    "merge": ("Merge…", "merge", True),
    "review": ("Review…", "wrench", True),
    "fix": ("Fix encoding…", "hammer", True),
    "online": ("Find covers…", "findCovers", False),
    "edit": ("Edit tags", "tag", True),
    "identify": ("Identify…", "fingerprint", False),
    "retry": ("Retry", "refresh", False),
    "rename": ("Rename", "wand", True),  # Infer…'s wand (#156); no "…": it asks nothing
}
# what a fix does (#155 item 5), for several of what it acts on (their noun) and for one
FIX_WORDS: dict[str, tuple[str, str, str]] = {
    "infer": ("Choose the tags to take from the path for {}", "song",
              "Choose the tags to take from the file's path"),
    "fix": ("Choose the encoding of the tag's text for {}", "song",
            "Choose the encoding of the tag's text"),
    "identify": ("Choose the tags found by sound for {}", "file",
                 "Choose the tags found by the file's sound"),
    "online": ("Choose covers found online for {}", "album",
               "Choose the album's cover from those found online"),
    "edit": ("Edit the tags of {}", "song", "Edit the song's tags"),
    "retry": ("Read {} again", "file", "Read the file again"),
    "rename": ("Rename {} to the correct extension for their format", "file",
               "Rename the file to the correct extension for its format"),
}  # fmt: skip


def fix_tip(name: str, n: int = 1, to: str = "") -> str:
    """What a fix does, as its tooltip says it (#155 item 5): never its name, the number of what
    it acts on from the problem (`n`), one's own words for one: Choose the spelling you want for
    all 415 songs; Read 50 files again; Read the file again. Rename names the file it makes for
    one (`to`): Rename to Signal Fires.m4a."""
    if name == "rename" and n == 1 and to:
        return f"Rename to {to}"
    if name == "merge":
        return f"Choose the spelling you want for all {plural(n, 'song')}"
    if name == "review":
        return f"Choose which of the {n:,} copies to keep"
    if name == "lookup":
        return "Choose the album's tags from those found online"
    if name == "art":
        return "Choose the album's cover"
    several, noun, one = FIX_WORDS[name]
    return one if n == 1 else several.format(plural(n, noun))


def fix(name: str, n: int = 1, to: str = "") -> dict[str, Any]:
    """A fix's button, an icon alone (the owner's decision, Dec 4): its tooltip what it does
    (`fix_tip`, over `n` of what it acts on), its name what a screen reader says; Identify…
    faded, saying why, in a build with no AcoustID key (A7.3)."""
    label, icon, writes = FIXES[name]
    later = online_identify.unavailable() if name == "identify" else ""
    return _action(name, label, fix_tip(name, n, to), writes, later, icon)


FOLDER = _action("folder", "Show in folder", "Show the file in its folder", writes=False,
                 icon="folder")  # fmt: skip
TRASH = _action("trash", "Move to trash", "Move the file to the trash", icon="trash")
IGNORE_ICON = "earOff"  # Ignore: an ear with a slash through it


def rename_action(e: Entry) -> dict[str, Any]:
    """Rename for a file with the wrong extension (#155), an icon alone with no "…" (it asks
    nothing): its tooltip the name it gets (`fix_tip`), "Rename to Signal Fires.m4a"; faded,
    saying why, when a file has that name already. It changes the root's files (`writes`)."""
    new = misnamed.renamed(e.about, e.key).rpartition("/")[2] if e.key in misnamed.RIGHT else ""
    later = misnamed.taken_text(e.taken) if e.taken else ""
    return {**fix("rename", 1, new), "later": later}


def misnamed_line(e: Entry) -> str:
    """A file with the wrong extension in a few words, and why it isn't renamed when its new
    name is taken: An M4A file named .mp3; Signal Fires.m4a already exists."""
    said = misnamed.line(e.about, e.key) if e.key in misnamed.RIGHT else ""
    taken = misnamed.taken_text(e.taken) if e.taken else ""
    return "; ".join(p for p in (said, taken) if p)


def about_count(e: Entry, spreads: Sequence[Spread] = ()) -> int:
    """How many of what a problem's fix acts on there are: a group of copies' copies, a name's or
    an album's songs (its spread's), a folder's songs that differ from their paths; one for a
    song's own."""
    if e.kind == attention.COPIES:
        return len(e.copies)
    if e.kind in attention.NAMES or e.kind == attention.ALBUM_DIFFERS:
        return sum(n for _, n in spreads[0].values) if spreads else sum(e.counts) or 1
    if e.kind == attention.PATH and e.counts:
        return e.counts[0]
    return 1


def ignore_tip(e: Entry, spreads: Sequence[Spread]) -> str:
    """What Ignore covers (decision 2): this problem until the file changes; for a group, every
    song of it: Ignore for all 415 songs with these spellings."""
    songs = sum(n for _, n in spreads[0].values) if spreads else 0
    if e.kind in attention.NAMES:
        return f"Ignore for all {plural(songs, 'song')} with these spellings"
    if e.kind == attention.ALBUM_DIFFERS:
        return f"Ignore for all {plural(songs, 'song')} of this album until one changes"
    if e.kind == attention.COPIES:
        return f"Ignore for these {len(e.copies)} copies until one of them changes"
    if e.kind == attention.PATH:
        return "Ignore for this folder until one of its files changes"
    if e.kind in (attention.COVER_NONE, attention.COVER_SMALL):
        return "Ignore for this album until one of its files changes"
    return "Ignore this problem until the file changes"


def path_text(diffs: Sequence[Any]) -> str:
    """How a song's tags differ from its path (L29), a sentence a field: The path says the year
    is 2021; the tag says 2012."""
    out = []
    for d in diffs:
        noun = {"genres": "genre", "albumartist": "album artist", "track": "track number",
                "disc": "disc number"}.get(d.field, d.field)  # fmt: skip
        if d.how == "missing":
            out.append(f"The path says the {noun} is {d.value}; the tag has none.")
        elif d.how == "case":
            old = f" {d.old}" if d.old else " another way"
            out.append(f"The path spells the {noun} {d.value}; the tag spells it{old}.")
        else:
            old = d.old or "something else"
            out.append(f"The path says the {noun} is {d.value}; the tag says {old}.")
    return " ".join(out)


def quoted(text: str) -> str:
    """A value as a search's phrase (R2.7): in double quotes, any of its own taken out."""
    return '"' + " ".join(text.replace('"', " ").split()) + '"'


def whole(field: str, value: str, how: str) -> str:
    """A search's field taking a value whole (R2.7): `field="value"` (`how` "=", case and accents
    aside) or `field=="value"` ("==", exactly as written). A value holding a quote can't be said
    whole; it is searched as a phrase the field contains (`field:"value"`)."""
    if '"' in value:
        return f"{field}:{quoted(value)}"
    return f'{field}{how}"{value}"'


def search_of(e: Entry, field: str, value: str) -> str:
    """The search (R2.7) that lists the songs of a group's value in Songs (L31): a spelling's
    exactly as written, artist=="Lumen drift", so it lists only its own songs; an album's value
    whole beside its title, album="Tide Tables" year=2021, its genre or album artist the same way;
    "" for what a search can't say (no value, a cover)."""
    if not value or field == "cover":
        return ""
    if e.kind in attention.NAMES:
        return whole(field, value, "==")
    album = whole("album", e.title, "=") + " " if e.title and field != "album" else ""
    if field == "year":
        return f"{album}year={value}" if value.isdigit() else ""
    if field not in ("albumartist", "genre", "album"):
        return ""
    first = value.split("; ")[0] if field == "genre" else value
    return album + whole(field, first, "=")


def value_text(field: str, value: str, covers: Sequence[str] = ()) -> str:
    """A group's value as its row shows it: No year, No album artist; a cover as Cover 1, 2 in
    the order of its spread, No cover for none."""
    if field == "cover":
        if not value:
            return "No cover"
        return f"Cover {covers.index(value) + 1}" if value in covers else "Cover"
    return value or f"No {field_name(field)}"


def group_rows(e: Entry, hit: Hit, spreads: Sequence[Spread]) -> list[dict[str, Any]]:
    """A group problem's values (L31), a row each with its songs: the song's own first,
    highlighted, then the rest by their songs, each a link to its songs in Songs; with a caption a
    field when it spreads over more than one."""
    has = dict(hit.has)
    rows: list[dict[str, Any]] = []
    for s in spreads:
        if len(spreads) > 1:
            rows.append({"type": "caption", "text": LABELS.get(s.field, s.field), "count": "",
                         "mine": False, "search": "", "tip": "", "path": "", "song": -1,
                         "pill": "", "tone": ""})  # fmt: skip
        covers = [v for v, _ in s.values if v]
        # the song's own value first, then the rest by their songs (the owner's order, Dec 4)
        for value, n in sorted(s.values, key=lambda vn: vn[0] != has.get(s.field)):
            mine = has.get(s.field) == value
            search = "" if mine else search_of(e, s.field, value)
            rows.append({
                "type": "value", "text": value_text(s.field, value, covers),
                "count": plural(n, "song"), "mine": mine, "search": search,
                "tip": MINE if mine else ("Show these songs in Songs" if search else ""),
                "path": "", "song": -1, "pill": "", "tone": "",
            })  # fmt: skip
    return rows


def copy_rows(e: Entry, song: int) -> list[dict[str, Any]]:
    """A song's copies (L29), a row each: the song's own first, highlighted only, then the copy
    kept, then the rest in R2.12's ranking; each Keep, Exact or Likely, its folder a link to the
    file (its whole path in the tooltip)."""
    group = duplicates.Group(e.copies, e.likely, e.why)
    kept = duplicates.initial(group)[0]
    keeper = next(c for c in e.copies if c.song == kept)
    rows = []
    # the song's own copy first, then the copy kept, then the rest in R2.12's ranking (the owner's
    # order, Dec 4)
    ranked = sorted(e.copies, key=lambda c: c.song != kept)
    for c in sorted(ranked, key=lambda c: c.song != song):
        if c.song == kept:
            pill, tone = "Keep", "accent"
        else:
            pill, tone = ("Exact", "ok") if duplicates.exact(c, keeper) else ("Likely", "warn")
        mine = c.song == song
        folder = c.path.rpartition("/")[0] or "Your music folder"
        rows.append({
            "type": "copy", "text": folder, "count": "", "mine": mine, "search": "",
            "tip": MINE if mine else f"Go to this file · {c.path}", "path": c.path,
            "song": c.song, "pill": pill, "tone": tone,
        })  # fmt: skip
    return rows


def copies_line(e: Entry) -> str:
    """A group of copies under its heading (L29): 3 files · 1 exact, 1 likely."""
    group = duplicates.Group(e.copies, e.likely, e.why)
    kept = duplicates.initial(group)[0]
    keeper = next(c for c in e.copies if c.song == kept)
    exact = sum(1 for c in e.copies if c.song != kept and duplicates.exact(c, keeper))
    likely = len(e.copies) - 1 - exact
    parts = [f"{exact:,} exact" if exact else "", f"{likely:,} likely" if likely else ""]
    return plural(len(e.copies), "file") + " · " + ", ".join(p for p in parts if p)


HEADINGS = {
    attention.COPIES: "Same song more than once",
    attention.PATH: "Tags differ from the path",
    attention.ENCODING: "Wrong encoding",
    attention.UNNAMED: "Tags and path say nothing",
    attention.UNREADABLE: "Couldn't be read",
    attention.MISNAMED: "Wrong extension",
    attention.COVER_NONE: "No cover",
    attention.ONE_FILE: "Album in one file",
}


def heading_of(e: Entry) -> str:
    """A problem's or a suggestion's heading, as its card and Needs attention's page say it
    (L35, L09): Same song more than once; Artist spelled 2 ways; Cover under 500 × 500."""
    if e.kind in attention.NAMES or e.kind == attention.ALBUM_DIFFERS:
        return capital(kind_words(e.kind, e))
    if e.kind == attention.COVER_SMALL:
        return f"Cover under {attention.MIN_SIDE} × {attention.MIN_SIDE}"
    return HEADINGS.get(e.kind, "")


def fixes_of(e: Entry, spreads: Sequence[Spread] = ()) -> list[dict[str, Any]]:
    """A problem's or a suggestion's fixes, as its card and its heading on Needs attention's page
    offer them (L35, L09), Ignore aside, each saying what it does over the problem's own
    (`about_count`): a file that couldn't be read's Retry, Show in folder and Move to trash; a
    file with the wrong extension's Rename (`rename_action`); an album in one file's none."""
    fixes: dict[str, tuple[str, ...]] = {
        attention.COPIES: ("review",),
        attention.PATH: ("infer",),
        attention.NAMES_ARTIST: ("merge",),
        attention.NAMES_ALBUM: ("merge",),
        attention.NAMES_GENRE: ("merge",),
        attention.ALBUM_DIFFERS: ("edit", "lookup"),
        attention.ENCODING: ("fix",),
        attention.UNNAMED: ("identify",),
        attention.UNREADABLE: ("retry",),
        attention.COVER_SMALL: ("art", "online"),
        attention.COVER_NONE: ("art", "online"),
    }
    if e.kind == attention.MISNAMED:
        return [rename_action(e)]
    n = about_count(e, spreads)
    out = [fix(name, n) for name in fixes.get(e.kind, ())]
    return [*out, FOLDER, TRASH] if e.kind == attention.UNREADABLE else out


def card_of(
    s: Survey, i: int, hit: Hit, song: int, path_diff: object = None, raw: str = ""
) -> dict[str, Any]:
    """One problem or suggestion of a song as its card shows it (L29, L31, L34, L35): its kind,
    level and tone, heading, line, the rows of copies or of a group's values, the error of a file
    that couldn't be read, its fixes, and Ignore (a problem's only) and what it covers. `raw`: the
    song's title as its tags hold it (in the wrong encoding, R4.10)."""
    e = s.entries[hit.entry]
    spreads = s.spreads.get(hit.entry, ())
    level = problems.level_of(e.kind)
    heading, line, error = heading_of(e), "", ""
    rows: list[dict[str, Any]] = []
    actions = fixes_of(e, spreads)
    icon = "attention" if level == problems.PROBLEM else "image"
    if e.kind == attention.COPIES:
        line, rows = copies_line(e), copy_rows(e, song)
    elif e.kind == attention.PATH:
        line = path_text(folders.diffs_of(path_diff))
    elif e.kind in attention.NAMES or e.kind == attention.ALBUM_DIFFERS:
        rows = group_rows(e, hit, spreads)
    elif e.kind == attention.ENCODING:
        line = encoding_text(raw, e.title, encodings.label_of(e.key))
    elif e.kind == attention.UNNAMED:
        line = "No artist, album or title in the tags, and the path gives none."
    elif e.kind == attention.UNREADABLE:  # what is wrong in a sentence, the exact error under it
        line, error = unreadable.sentence(e.cause, e.about), e.error
    elif e.kind == attention.MISNAMED:
        line = misnamed_line(e)
    elif e.kind == attention.COVER_SMALL:
        if e.width is not None and e.height is not None:
            line = f"{e.width:,} × {e.height:,}"
    elif e.kind == attention.COVER_NONE:
        line = "None embedded or in the folder"
    elif e.kind == attention.ONE_FILE:
        name = e.about.rpartition("/")[2]
        line = f"{name} and its {e.cue or '.cue'} play as one song, {time_text(e.length)}."
    return {
        "index": i, "entry": hit.entry, "kind": e.kind, "level": level,
        "tone": "err" if e.kind == attention.UNREADABLE else "warn" if level == "problem" else "",
        "icon": icon, "heading": heading, "line": line, "error": error, "rows": rows,
        "actions": actions, "ignorable": level == problems.PROBLEM,
        "ignoreTip": ignore_tip(e, spreads), "ignoreIcon": IGNORE_ICON,
    }  # fmt: skip


def encoding_text(raw: str, read: str, label: str) -> str:
    """A song in the wrong encoding (L35): The tags read "Ñåâåðíûé Âåòåð"; as Cyrillic
    (Windows-1251), "Северный Ветер"."""
    if raw and raw != read:
        return f'The tags read "{raw}"; as {label}, "{read}"'
    return f'As {label}, "{read}"' if read else f"Reads as {label}"


def cards_of(s: Survey, song: int, path_diff: object = None, raw: str = "") -> list[dict[str, Any]]:
    """A song's cards (R2.8.1): its problems, in PROBLEMS' order, then its suggestions; a group
    problem's card for a song on its most used value too (Survey.shown), that value its own
    row."""
    return [card_of(s, i, h, song, path_diff, raw) for i, h in enumerate(s.shown(song))]


def count_text(selected: int) -> str:
    """How many are selected, when the panel shows one of several: 1 of 3 selected."""
    return f"1 of {selected:,} selected" if selected > 1 else ""


# ---------- the panel ----------


def last_song(model: QObject | None) -> tuple[int | None, int]:
    """The song a list's selection shows in the panel, the one clicked last (L09), and how many
    songs are selected: Folders', a list of songs' and Needs attention's page's (its model has
    `last_song` and `selected_count` too)."""
    if isinstance(model, (SongsModel, FolderModel)) or hasattr(model, "last_song"):
        return model.last_song(), model.selected_count()  # type: ignore[union-attr]
    return None, 0


class ProblemsPanel(QObject):
    """The Problems panel as the window sees it (R2.8.1). `library` gives the view open and its
    lists, and the survey's marks (Library.marks, `marksChanged`); `read` this thread's reading
    connection to the index; `edit` the Edit tags panel docked in the same place; `needs`
    Needs attention's actions (attention.Attention.act_on: the fixes' dialogs, Ignore, Show in
    folder); `removing` Move to trash (R2.11); `player` what ▶ plays a copy with."""

    changed = Signal()
    settle = Signal(str)  # a sync problem's Settle…: its panel in this one's place (R20.23)

    def __init__(
        self,
        library: QObject,
        read: Callable[[], sqlite3.Connection],
        edit: QObject | None = None,
        needs: QObject | None = None,
        removing: QObject | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._library, self._read = library, read
        self._edit, self._needs, self._removing = edit, needs, removing
        self._open = False
        self._source: QObject | None = None
        self._song: int | None = None
        self._selected = 0
        self._head: dict[str, str] = {}
        self._cards: list[dict[str, Any]] = []
        self._editing = edit is not None and bool(edit.property("opened"))
        library.marksChanged.connect(self._update)  # type: ignore[attr-defined]
        library.viewChanged.connect(self._on_view)  # type: ignore[attr-defined]
        if edit is not None:
            edit.changed.connect(self._on_edit)  # type: ignore[attr-defined]

    # ---------- opening and closing ----------

    @Slot(QObject, int)
    def openRow(self, model: QObject, row: int) -> None:  # noqa: N802
        """A song's mark clicked, or its right-click menu's Problems: the panel on that row's
        song, following its list's selection from now on."""
        song = model.song_at(row)  # type: ignore[attr-defined]
        self._show(model, song)

    @Slot()
    def openCurrent(self) -> None:  # noqa: N802
        """Its key (R6.9): the panel on the open view's selection, the song clicked last."""
        model = self.source_of_view()
        self._show(model, last_song(model)[0])

    @Slot()
    def toggleCurrent(self) -> None:  # noqa: N802
        """Its keys (Ctrl+I and F4, R6.9): the panel on the open view's selection, or closed
        again when it is open, as Edit tags' Ctrl+E and F2 are."""
        if self._open:
            self.hide()
        else:
            self.openCurrent()

    def _show(self, model: QObject | None, song: int | None) -> None:
        self._follow(model)
        self._open = True
        if self._edit is not None and self._edit.property("opened"):
            self._edit.hide()  # type: ignore[attr-defined]  # asking first when changes wait
        self._selected = last_song(model)[1]
        self._song = song
        self._update()

    @Slot()
    def hide(self) -> None:
        """× or Esc: the panel closes."""
        if self._open:
            self._open = False
            self._follow(None)
            self.changed.emit()

    def _on_edit(self) -> None:
        """Edit tags opened: this panel gives it the place (one of the two at a time)."""
        assert self._edit is not None
        opened = bool(self._edit.property("opened"))
        if opened and not self._editing:
            self.hide()
        self._editing = opened

    # ---------- following the selection ----------

    def source_of_view(self) -> QObject | None:
        """The list of songs of the view open whose selection the panel follows: Folders', Songs',
        an album's, an artist's or a genre's page's, Needs attention's; None for a view with no
        songs listed."""
        lib = self._library
        view = lib.property("view")
        if view == "folders":
            return lib.property("folders").property("model")  # type: ignore[no-any-return]
        pages = {"album": ("album", "songs"), "artist": ("artist", "others"),
                 "genre": ("genrePage", "songs")}  # fmt: skip
        if view == "songs":
            found: QObject | None = lib.property("songs")
        elif view == "attention":  # Needs attention's page (R2.8, L09)
            found = lib.property("attention")
        elif view in pages:
            page, songs = pages[view]
            found = lib.property(page).property(songs)
        else:
            found = None
        return found

    def _follow(self, source: QObject | None) -> None:
        if source is self._source:
            return
        if self._source is not None:
            self._source.selectionChanged.disconnect(self._on_selection)  # type: ignore[attr-defined]
        self._source = source
        if source is not None:
            source.selectionChanged.connect(self._on_selection)  # type: ignore[attr-defined]

    def _on_view(self) -> None:
        """Another view opened: the panel follows its list's selection."""
        if self._open:
            model = self.source_of_view()
            self._follow(model)
            song, self._selected = last_song(model)
            if song is not None:
                self._song = song
            self._update()

    def _on_selection(self) -> None:
        """The list was selected anew: its song clicked last shown; an empty selection leaves the
        song shown as it is."""
        if not self._open:
            return
        song, self._selected = last_song(self._source)
        if song is not None:
            self._song = song
        self._update()

    # ---------- what it shows ----------

    def _update(self) -> None:
        if not self._open:
            return
        marks: Marks = self._library.marks  # type: ignore[attr-defined]
        head, diff = self._read_song(self._song)
        self._head = head
        raw = head.get("raw", "")
        cards = cards_of(marks.survey, self._song, diff, raw) if head and self._song else []
        if head:
            # first: a group's card may be about other songs' spellings, these are this song's own
            cards = [*(sync_card(r, 0) for r in marks.sync_of(self._song)), *cards]
        self._cards = [{**c, "index": i} for i, c in enumerate(cards)]
        self.changed.emit()

    def _read_song(self, song: int | None) -> tuple[dict[str, str], object]:
        """The song's heading (L29): its cover, its title (else its file's name), its artist and
        file (else its folder), and how its tags differ from its path; one row by its id."""
        if song is None:
            return {}, None
        r = (
            self._read()
            .execute(
                "SELECT song.path, song.title, song.artist, album.thumb, song.path_diff FROM song"
                " LEFT JOIN album ON album.id = song.album_id WHERE song.id = ?",
                (song,),
            )
            .fetchone()
        )
        if r is None:
            return {}, None
        path, title, artist, thumb, diff = r
        folder, _, name = str(path).rpartition("/")
        line = " · ".join(p for p in (artist or "", name) if p) if title else folder
        return {"title": title or name, "line": line, "cover": cover_url(thumb),
                "path": str(path), "raw": title or ""}, diff  # fmt: skip

    def card(self, index: int) -> dict[str, Any] | None:
        return self._cards[index] if 0 <= index < len(self._cards) else None

    def entry_of(self, index: int) -> Entry | None:
        card = self.card(index)
        if card is None or card["entry"] < 0:
            return None
        marks: Marks = self._library.marks  # type: ignore[attr-defined]
        entries = marks.survey.entries
        return entries[card["entry"]] if card["entry"] < len(entries) else None

    # ---------- what it does ----------

    @Slot(int, str)
    def act(self, index: int, action: str) -> None:
        """A card's button: a fix opens its dialog (Needs attention's, attention.act_on), Ignore
        dismisses the entry for every song of it, Show in folder and Move to trash a file that
        couldn't be read; Settle…, its sync problem's panel."""
        card = self.card(index)
        if card is not None and action == "settle":
            self.settle.emit(card["listing"])
            return
        e = self.entry_of(index)
        if e is None or self._needs is None:
            return
        if action == "trash":
            if self._removing is not None:
                self._removing.askFile(e.about)  # type: ignore[attr-defined]
            return
        self._needs.act_on(e, action)  # type: ignore[attr-defined]

    @Slot(str)
    def goToFile(self, path: str) -> None:  # noqa: N802
        """A copy's folder (L29): Folders opens it with the file selected; Back returns."""
        self._library.showFile(path)  # type: ignore[attr-defined]

    @Slot(str)
    def showSongs(self, search: str) -> None:  # noqa: N802
        """A group's value (L31): Songs, with the search that lists its songs."""
        if search:
            self._library.searchSongs(search)  # type: ignore[attr-defined]

    def go(self, step: Mapping[str, Any]) -> None:
        """A tour's step (A1.6): {"problems": True} opens the panel on the view's selection, as
        its key does; without it the panel is closed."""
        if step.get("problems"):
            self.openCurrent()
        else:
            self.hide()

    def close(self) -> None:
        """For closing the window: nothing followed, nothing held (A1.3)."""
        self._open = False
        self._follow(None)
        self._edit = self._needs = self._removing = None

    def _get_empty(self) -> str:
        if not self._head:
            return NO_SONG
        return "" if self._cards else NOTHING

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    song = QtProperty(
        int, lambda self: self._song if self._song is not None else -1, notify=changed
    )
    title = QtProperty(str, lambda self: self._head.get("title", ""), notify=changed)
    line = QtProperty(str, lambda self: self._head.get("line", ""), notify=changed)
    cover = QtProperty(str, lambda self: self._head.get("cover", ""), notify=changed)
    selectedText = QtProperty(str, lambda self: count_text(self._selected), notify=changed)
    problems = QtProperty(list, lambda self: [c for c in self._cards if c["level"] == "problem"],
                          notify=changed)  # fmt: skip
    suggestions = QtProperty(
        list, lambda self: [c for c in self._cards if c["level"] != "problem"], notify=changed
    )
    emptyText = QtProperty(str, _get_empty, notify=changed)
