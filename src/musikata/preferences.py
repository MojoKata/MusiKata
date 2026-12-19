"""The Settings dialog (R13, S01-settings-tags): its groups down the left, the chosen group's rows
on the right, each row a name, a line saying what it does, and its control; a change takes effect
at once, with no Save button. Ctrl+, (⌘, on macOS) and ⋮ › Settings… open it, a sheet over the
main window as the app's other dialogs are (R6.8), and ⋮'s theme items (R6.6) are its Theme row.

What the rows show and what a change does are plain functions over a `State` (`rows_of`, `change`,
`listed`), tested without Qt; the bridge (`Preferences`) holds the State, gives it to QML, and hands
each change to the app (`Hooks`): the root's own settings (R13.9) to the consumers that write files
with them and to the root's settings.json, the shared ones to what plays and shows and to the
shared settings.json, each file written on the thread that keeps the shared settings (A1.3). A row
says which file it is in: a pill beside the group's title, or on each row of a group whose rows are
in both (General), one word with the detail in its tooltip (Chip.qml's `tip`). A root whose
`.musikata` can't be written, or whose settings a newer MusiKata wrote, shows its rows unchanged
and says why (R1.5.2, A2.10). On the first start's window (R2.1, X01-first-run), before a music
folder is chosen, Ctrl+, opens it too over a State with no folder (`State.folder`): the shared
groups work as in the main window, and the folder's own (`FOLDER_GROUPS`) say "Choose your music
folder first" in place of their rows.

Text size (R13.8) scales the whole interface at once (musikata.scaling, R18.3); Reduce motion is
kept and shown, its effect R18.5's, a later version's. Smooth scrolling (R6.13), a shared setting
on by default, reaches every view at once through `scrolling` (musikata.scrolling), with Reduce
motion making its glides instant. Open on double-click (R6.12.2), shared and on by default, reaches
the views as `openOnDoubleClick`, which their clicks pass on to the models that decide.
Online's switches (R13.10) are the gate every lookup passes (`online.http.Gate`, given each change
at once); Check for updates weekly is read at the next start (musikata.updates, R1.9), and isn't a
lookup's: GitHub is asked for MusiKata's latest release whether Allow online lookups is on or off.
Clear lookup cache shows the cache's size, found off the GUI thread, and empties it there (A7.7)."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, tzinfo
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from musikata_core import albums, organize, patterns, settings
from musikata_core.genres import BUILT_IN as BUILT_IN_GENRES

from . import palettes, rotation
from .bridges import shown_path
from .models import Searcher, size_text
from .scrolling import Scrolling

log = logging.getLogger(__name__)

ROOT, SHARED = "root", "shared"  # the two settings.json of R13.9
# (key, name, icon): S01's groups, in its order
GROUPS: tuple[tuple[str, str, str], ...] = (
    ("general", "General", "home"),
    ("tags", "Tags", "genre"),
    ("patterns", "Path patterns", "wand"),
    ("art", "Album art", "image"),
    ("playlists", "Playlists", "playlist"),
    ("playback", "Playback", "play"),
    ("appearance", "Appearance", "sun"),
    ("online", "Online", "globe"),
    ("lyrics", "Lyrics", "lyrics"),
    ("sync", "Sync", "sync"),  # its page is musikata.sync's (R13.12, S06), the last group
)
# the pill saying which file a row is in (R13.9): one word, the detail in its tooltip
PILLS = {
    ROOT: ("Root", "Kept in this music folder's .musikata/settings.json, so the folder is written "
                   "the same way on any computer; a new music folder starts with a copy"),
    SHARED: ("Shared", "Kept in this computer's own settings, the same for every music folder"),
}  # fmt: skip
NOTES = {
    "tags": "Changes apply to the next save; files already written are not rewritten.",
    "art": "Changes apply to the next save; covers already written are not rewritten.",
    "playlists": "Changes apply to playlists written from now on; the others are left as they are.",
}
LATER_TIP = "Kept now; it takes effect in a later version of MusiKata"
# rows kept and changed as any other, not yet shown in the dialog: a key taken out shows its row
SHOWN_LATER: frozenset[str] = frozenset()
THEMES = (("system", "Match system"), ("dark", "Dark"), ("light", "Light"))  # R6.2, R6.6
REPLAYGAIN = (("album", "Album"), ("track", "Track"), ("off", "Off"))  # R7.5
SCALES = (("windows-media", "Windows Media"), ("musikata", "MusiKata"))  # R10.4.1
SPEEDS = ((6.0, "0.5×"), (3.0, "1×"), (1.5, "2×"))  # the 3D analyzer's gear's (R11.3.1)
SANDS = (("fine", "Fine"), ("medium", "Medium"), ("coarse", "Coarse"))  # Cymatic's gear's (R11.6.3)
CYCLES = tuple((s, f"{s} s") for s in settings.CYMATIC_CYCLES)  # Cymatic cycle's (R11.6.5)
ROTATES = (("never", "Never"), ("hourly", "Hourly", "On the hour"),
           ("daily", "Daily", "At midnight"))  # fmt: skip  # Rotate palette's (R6.2.4)
NEXTS = (("random", "Random", "Every palette once, in a random order, before any comes again"),
         ("cycle", "Cycle", "In the order of the cards above"))  # fmt: skip
MOTION = (("system", "Match system"), ("on", "On"), ("off", "Off"))  # R18.5
LYRICS = (("lrc", "Beside the song as .lrc"), ("tags", "In the song's tags"), ("both", "Both"))
KINDS = (("m3u8", ".m3u8 (UTF-8)"), ("m3u", ".m3u (for old players)"))  # R13.6
SERVICES = (
    ("musicbrainz", "MusicBrainz", "Albums, artists, track lists, dates and ids"),
    ("coverartarchive", "Cover Art Archive", "Covers"),
    ("acoustid", "AcoustID", "Naming a file by its sound"),
    ("lrclib", "LRCLIB", "Lyrics"),
)  # R16.1's
# the groups that wait for a music folder at the first start (R13.1): the root's own settings; and
# General's rows of the folder (its path, Change…, Rescan, what to skip under it) say they wait too,
# while its two switches of R20.8 work
FOLDER_GROUPS = ("tags", "patterns", "art", "playlists", "lyrics", "sync")  # Sync: R13.1, R20.9
FOLDER_ROWS = ("library.root", "library.watch", "skip")  # General's, the folder's own
FOLDER_FIRST = "Choose your music folder first"
# the Equalizer panel is over what plays (R19.2): there is nothing to play before a folder is chosen
NO_EQUALIZER = "Bands and presets, and a preset for each genre, once your music folder is chosen."
DEFAULT_DEVICE = "System default"
EMPTY_CACHE = "The lookup cache is empty: there is nothing to clear"
HISTORY_DAYS = (1, 3650)
SIDES = (16, 10_000)
PREAMP = (-24.0, 12.0)


@dataclass(frozen=True)
class State:
    """What the dialog shows: the root's own settings (`root`, R13.9) and the shared ones' values
    (`shared`, settings.shared_values); the music root and the home it is shown under; why the
    root's settings can't be changed ("" when they can, R1.5.2); the sound outputs (id, name),
    the folders a .musikataignore keeps out (R2.11.1), the Organize layout's example from the
    library (R13.4), text typed into a field that isn't a value yet, by row, the bytes the
    lookup cache holds (R13.10), whether a music folder is open (`folder`: not on the first
    start's window, R13.1, where the folder's groups wait for one), and the palette that shows,
    where Rotate palette has gone on from the one kept (`showing`, R6.2.4; "": the one kept)."""

    root: settings.Root = field(default_factory=settings.Root)
    shared: Mapping[str, Mapping[str, object]] = field(
        default_factory=lambda: settings.shared_values(settings.Shared())
    )
    music: str = ""
    home: str = ""
    locked: str = ""
    devices: tuple[tuple[str, str], ...] = ()
    ignored: tuple[str, ...] = ()
    example: str = ""
    typed: Mapping[str, str] = field(default_factory=dict)
    cache: int = 0
    folder: bool = True
    showing: str = ""


def dark_of(theme: str, system: str) -> bool:
    """Whether the dark theme shows (R6.2): Dark, or Match system unless the system says light
    (dark, the design target, when it says nothing)."""
    return theme == "dark" or (theme == "system" and system != "light")


# a root that isn't there (R2.10): nothing is made in its place, its settings.json included
MISSING_LOCKED = "The music folder isn't there: its settings can't be changed until it is back"


def locked_text(root_dir: str, writable: bool, newer: bool) -> str:
    """Why the root's own settings can't be changed (R1.5.2, A2.10), or "": a root whose
    `.musikata` can't be written says that its music can't be changed either (the actions that
    would are disabled, app.Library.writeNote)."""
    if newer:
        return "A newer MusiKata wrote this music folder's settings: update MusiKata to change them"
    if not writable:
        return (f"{root_dir}'s .musikata folder can't be written, so its settings can't be "
                "changed, and changes to its music are off too, as no Undo could be kept; its "
                "plays and dismissals are kept on this computer only")  # fmt: skip
    return ""


# ---------- the rows (R13.2 to R13.8, R13.10, R13.11) ----------


def _options(pairs: Sequence[tuple[object, ...]]) -> list[dict[str, Any]]:
    """A control's choices from (value, label) or (value, label, tooltip)."""
    return [dict(zip(("value", "label", "tip"), p, strict=False)) for p in pairs]


def _row(key: str, name: str, about: str, kind: str, file: str, **more: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"key": key, "name": name, "about": about, "kind": kind, "file": file,
                           "later": "", "error": "", "enabled": True}  # fmt: skip
    row.update(more)
    return row


def rows_of(group: str, state: State) -> list[dict[str, Any]]:
    """The rows of `group` as QML shows them: each a dict of its key, name, the line saying what it
    does (`about`), its control (`kind`: choice, switch, number, text, list, buttons, menu,
    palette) and that control's value and choices (and, beside it, a `second` choice's, a row
    within the row: how Rotate palette picks the next), the file it is in (ROOT or SHARED), what is
    wrong with what was typed (`error`), whether it can be changed (`enabled`), and `later` when
    its effect is a later version's. With no music folder (`State.folder`), the folder's groups
    have none (`waiting_of`)."""
    if not state.folder and group in FOLDER_GROUPS:
        return []
    t, a, p = state.root.tags, state.root.art, state.root.playlists
    sh = state.shared
    look, play, online = sh["appearance"], sh["playback"], sh["online"]
    root_on = not state.locked
    rows: list[dict[str, Any]] = []
    if group == "general":
        rows = [
            _row("library.root", "Music folder", shown_path(state.music, state.home), "buttons",
                 SHARED, actions=_options([("change", "Change…"), ("rescan", "Rescan")])),
            _row("library.watch", "Watch for changes",
                 "Files added, changed or removed by other programs appear within seconds.",
                 "switch", SHARED, value=bool(sh["library"]["watch"])),
            _row("skip", "Folders to skip",
                 "Kept out of the library, their files left as they are. Exclude, in Folders, "
                 "adds one.", "list", ROOT, items=skipped_items(state),
                 placeholder="A folder under the music folder, such as _Incoming/Unsorted",
                 add="Add", reorder=False, enabled=root_on),
        ] if state.folder else []  # fmt: skip
        rows += [
            _row("sync.keep_running", "Keep running when no window is open",
                 "Closing the window keeps the music playing and sync running, with an icon in "
                 "the tray (the menu bar on macOS).", "switch", SHARED,
                 value=bool(sh["sync"]["keep_running"])),
            _row("sync.start_at_login", "Start at login",
                 "Starts when you log in: to the tray with Keep running on, with its window "
                 "otherwise.",
                 "switch", SHARED, value=bool(sh["sync"]["start_at_login"])),
        ]  # fmt: skip
    elif group == "tags":
        rows = [
            _row("tags.id3_version", "ID3 version for MP3",
                 "2.4 keeps UTF-8 and multiple values; 2.3 for older players and car stereos.",
                 "choice", ROOT, value=t.id3_version, options=_options([("2.3", "2.3"),
                                                                       ("2.4", "2.4")])),
            _row("tags.write_ratings", "Write ratings into the files",
                 "POPM for MP3, a RATING field for FLAC and Ogg, so other players see them.",
                 "switch", ROOT, value=t.write_ratings),
            _row("tags.rating_scale", "Rating scale in files",
                 "How 1–5 stars are written to POPM: the values most players read.", "choice",
                 ROOT, value=t.rating_scale, options=_options(SCALES)),
            _row("tags.history", "Keep a history of tag changes",
                 f"Every save can be undone, file by file, for {t.history_days} days.", "switch",
                 ROOT, value=t.history),
            _row("tags.history_days", "Days the history keeps a save",
                 "Older saves are let go of when MusiKata starts.", "number", ROOT,
                 value=t.history_days, least=HISTORY_DAYS[0], most=HISTORY_DAYS[1], step=1,
                 unit="days", enabled=root_on and t.history),
            _row("tags.genres", "Genre list",
                 "Suggested while typing, with the genres you say are the same; merging and "
                 "renaming are on the Genres page.",
                 "buttons", ROOT, actions=_options([("edit", "Edit list…")])),
            _row("tags.articles", "Articles skipped when sorting",
                 "So The Beatles sorts under B. Add others, such as Die, Le or El.", "list", ROOT,
                 items=[{"text": x, "tip": ""} for x in t.articles], placeholder="An article",
                 add="Add", reorder=False),
            _row("tags.keep_modified_times", "Leave file modification times alone",
                 "Some backup tools use them; the tags still change.", "switch", ROOT,
                 value=t.keep_modified_times),
        ]  # fmt: skip
    elif group == "patterns":
        layout = state.typed.get("patterns.organize", t.layout or "")
        rows = [
            _row("patterns.user", "Your path patterns",
                 "Tried before the built-in layouts when tags are read from paths (Infer from "
                 "path).", "list", ROOT, items=[{"text": x, "tip": patterns.parse(x).problem}
                                                for x in t.patterns],
                 placeholder="{artist}/{album}/{track} - {title}", add="Add", reorder=True,
                 error=pattern_problem(state.typed.get("patterns.user", ""))),
            _row("patterns.organize", "Organize files layout",
                 "Where Organize files puts each song, under the music folder.", "text", ROOT,
                 value=layout, placeholder=patterns.LAYOUT, mono=True, wide=True,
                 error=layout_problem(layout), example=state.example),
        ]  # fmt: skip
    elif group == "art":
        name = state.typed.get("album_art.file_name", a.file_name)
        rows = [
            _row("album_art.file_name", "Cover file name",
                 "Written beside an album's songs by Album art and Save cover.", "text",
                 ROOT, value=name, placeholder=settings.COVER_NAME,
                 error=settings.cover_name_problem(name)),
            _row("album_art.embed_max", "Largest size to embed",
                 "A larger image is shrunk to this before it is embedded; the cover file keeps "
                 "its size.", "number", ROOT, value=a.embed_max, least=SIDES[0], most=SIDES[1],
                 step=100, unit="px"),
            _row("album_art.jpeg_quality", "JPEG quality",
                 "For images shrunk or converted before they are written.", "number", ROOT,
                 value=a.jpeg_quality, least=1, most=100, step=5, unit=""),
            _row("album_art.attention_min", "Smallest cover",
                 "Needs attention lists albums whose cover is smaller than this a side.",
                 "number", ROOT, value=a.attention_min, least=SIDES[0], most=SIDES[1], step=100,
                 unit="px"),
        ]  # fmt: skip
    elif group == "playlists":
        folder = state.typed.get("playlists.folder", p.folder)
        rows = [
            _row("playlists.folder", "Playlists folder",
                 "Where new playlists are made, under the music folder.", "text", ROOT,
                 value=folder, placeholder=settings.PLAYLISTS_FOLDER,
                 error=folder_problem(folder)),
            _row("playlists.relative", "Relative paths",
                 "Songs are named from the playlist's folder, so the music folder can move or be "
                 "copied and its playlists still work.", "switch", ROOT, value=p.relative),
            _row("playlists.encoding", "New playlists",
                 "UTF-8 for every player since 2010; .m3u in the system's encoding for old ones.",
                 "choice", ROOT, value=p.encoding, options=_options(KINDS)),
        ]  # fmt: skip
    elif group == "playback":
        rows = [
            _row("playback.device", "Output device",
                 "Where MusiKata plays: the system's default unless one is chosen.", "menu",
                 SHARED, value=play["device"] or "", options=device_options(
                     state.devices, play["device"])),
            _row("playback.equalizer", "Equalizer",
                 "Bands and presets, and a preset for each genre." if state.folder
                 else NO_EQUALIZER, "buttons", SHARED,
                 actions=_options([("equalizer", "Equalizer…")]), enabled=state.folder),
            _row("playback.replaygain", "ReplayGain",
                 "Plays songs at an even loudness, by album or by song.", "choice", SHARED,
                 value=play["replaygain"], options=_options(REPLAYGAIN)),
            _row("playback.replaygain_default", "Pre-amp for songs without ReplayGain",
                 "So they play about as loud as the songs that have it.", "number", SHARED,
                 value=play["replaygain_default"], least=PREAMP[0], most=PREAMP[1], step=0.5,
                 unit="dB"),
            _row("playback.resume", "Resume where I left off",
                 "The queue and the place in the song come back, paused, at the next start.",
                 "switch", SHARED, value=play["resume"]),
        ]  # fmt: skip
    elif group == "appearance":
        rotate = look.get("palette_rotate", settings.PALETTE_ROTATE)
        rows = [
            _row("appearance.theme", "Theme", "Match system follows the system's light or dark.",
                 "choice", SHARED, value=look["theme"], options=_options(THEMES)),
            _row("appearance.palette", "Color palette",
                 "The visualizations, progress, buttons and selection.", "palette", SHARED,
                 value=state.showing or look.get("palette", settings.PALETTE),
                 options=palettes.cards(), bars=list(palettes.BARS), wide=True),
            _row("appearance.palette_rotate", "Rotate palette",
                 "Palettes take turns, hourly or daily.", "choice", SHARED,
                 value=rotate, options=_options(ROTATES),
                 second=_row("appearance.palette_next", "Next palette",
                             "How the next palette is picked.", "choice", SHARED,
                             value=look.get("palette_next", settings.PALETTE_NEXT),
                             options=_options(NEXTS), enabled=rotate != "never")),
            _row("appearance.analyzer_bands", "Analyzer bands",
                 "How many bands the 3D analyzer draws, from 32 Hz to 16 kHz.", "choice", SHARED,
                 value=look["analyzer_bands"], options=_options([(48, "48"), (96, "96"),
                                                                 (128, "128")])),
            _row("appearance.analyzer_seconds", "Analyzer speed",
                 "How fast the analyzer's landscape moves back.", "choice", SHARED,
                 value=look["analyzer_seconds"], options=_options(SPEEDS)),
            _row("appearance.cymatic_sand", "Cymatic sand",
                 "Fine is more grains and smaller; Coarse fewer and larger.", "choice", SHARED,
                 value=look.get("cymatic_sand", "medium"), options=_options(SANDS),
                 tip="The sand of Now Playing's Cymatic, as its gear sets it"),
            _row("appearance.cymatic_cycle", "Cycle pattern",
                 "Cymatic's patterns take turns, C up to B and back, instead of following the "
                 "music.", "switch", SHARED, value=bool(look.get("cymatic_cycle", False)),
                 tip="As Cymatic's gear sets it, for the mini player's Radial cymatic too"),
            _row("appearance.cymatic_cycle_seconds", "Cymatic cycle",
                 "How long each pattern holds while Cycle pattern is on.", "choice", SHARED,
                 value=look.get("cymatic_cycle_seconds", 15), options=_options(CYCLES)),
            _row("appearance.tint", "Tint views with the cover's color",
                 "An album's page, Now Playing and Folders' cards take their cover's color.",
                 "switch", SHARED, value=look["tint"]),
            _row("appearance.text_size", "Text size", "Scales the whole window.", "choice",
                 SHARED, value=look["text_size"],
                 options=_options([(s, f"{s} %") for s in settings.TEXT_STEPS])),
            _row("appearance.smooth_scrolling", "Smooth scrolling",
                 "Glide when the wheel scrolls; faster when it turns quickly",
                 "switch", SHARED, value=bool(look.get("smooth_scrolling", True))),
            _row("appearance.open_on_double_click", "Open on double-click",
                 "A click selects a folder, album, artist or genre; a double click opens it",
                 "switch", SHARED, value=bool(look.get("open_on_double_click", True)),
                 tip="Off: a click opens a folder, album, artist or genre"),
            _row("appearance.reduce_motion", "Reduce motion",
                 "Views change without sliding or fading, and the moving visualizations stand "
                 "still.", "choice", SHARED, value=look["reduce_motion"],
                 options=_options(MOTION), later=LATER_TIP),
        ]  # fmt: skip
    elif group == "online":
        services = online["services"]
        assert isinstance(services, Mapping)
        allowed = bool(online["allowed"])
        rows = [
            _row("online.allowed", "Allow online lookups",
                 "Off, nothing is looked up online; Find online… and Look up… ask first.",
                 "switch", SHARED, value=allowed),
            *(_row(f"online.services.{key}", name, what, "switch", SHARED,
                   value=bool(services.get(key, True)), enabled=allowed,
                   indent=True)
              for key, name, what in SERVICES),
            _row("online.save_mbids", "Save MusicBrainz ids in tags",
                 "So Picard and later lookups go straight to the same release.", "switch",
                 SHARED, value=online["save_mbids"]),
            _row("online.cache", "Clear lookup cache",
                 f"Answers kept to save asking again: {size_text(state.cache)}.", "buttons", SHARED,
                 actions=_options([("clear", "Clear")])),
            _row("online.check_updates", "Check for updates weekly",
                 "Asks GitHub for MusiKata's latest release, and sends nothing else.", "switch",
                 SHARED, value=online["check_updates"]),
        ]  # fmt: skip
    elif group == "lyrics":
        rows = [
            _row("lyrics.save", "Where saved lyrics go",
                 "Lyrics found online or edited are saved here; most players read a .lrc beside "
                 "the song.", "choice", ROOT, value=state.root.lyrics, options=_options(LYRICS)),
        ]  # fmt: skip
    for row in rows:
        if row["file"] == ROOT and state.locked:
            row["enabled"] = False
    return rows


def controls_of(group: str, state: State) -> list[dict[str, Any]]:
    """The rows of `group` and the second control of each that has one (`second`: how the next
    palette is picked, beside how often), each a row of its own to `change`."""
    return [c for r in rows_of(group, state) for c in (r, r.get("second")) if c is not None]


def waiting_of(group: str, state: State) -> str:
    """What `group` shows in place of its rows: "Choose your music folder first" for the folder's
    groups on the first start's window (R13.1), else ""."""
    waits = group in FOLDER_GROUPS or group == "general"  # General: its folder's rows (R13.1)
    return FOLDER_FIRST if not state.folder and waits else ""


def file_of(group: str, state: State) -> str:
    """The file every row of `group` is in, ROOT or SHARED; "" when its rows are in both, as
    with a music folder open, General's are (R13.9), whose rows then each say theirs."""
    if group == "sync":  # its page is musikata.sync's, every field of it shared (R13.9)
        return SHARED if state.folder else ""
    files = {
        r["file"] for r in rows_of(group, replace(state, folder=group == "general" or state.folder))
    }
    return files.pop() if len(files) == 1 else ""


def pill_of(file: str, locked: str = "") -> dict[str, str]:
    """The pill saying which file (R13.9): its one word, tooltip and tone; read-only, warning,
    where the root's settings can't be changed (R1.5.2)."""
    if file == ROOT and locked:
        return {"label": "Read-only", "tip": locked, "tone": "warn"}
    label, tip = PILLS.get(file, ("", ""))
    return {"label": label, "tip": tip, "tone": "quiet" if label else ""}


def device_options(devices: Sequence[tuple[str, str]], chosen: object) -> list[dict[str, Any]]:
    """The output device's menu (R7.7): the system's default, then each output, and a chosen one
    that isn't there now, named so."""
    out = [{"value": "", "label": DEFAULT_DEVICE}]
    out += [{"value": i, "label": name} for i, name in devices]
    if isinstance(chosen, str) and chosen and all(i != chosen for i, _ in devices):
        out.append({"value": chosen, "label": f"{chosen} (not connected)"})
    return out


def skipped_items(state: State) -> list[dict[str, str]]:
    """The folders to skip (R13.2): those the root's settings name, then those a .musikataignore
    keeps out (R2.11.1), each with where it comes from in its tooltip."""
    items = [{"text": f, "tip": "Skipped by these settings", "source": "skip"}
             for f in state.root.skip]  # fmt: skip
    items += [{"text": f, "tip": "Excluded: it holds a .musikataignore file",
               "source": "ignore"} for f in state.ignored if f not in state.root.skip]  # fmt: skip
    return items


def pattern_problem(text: str) -> str:
    """Why `text` can't be one of the user's path patterns (R3.2), or "" (nothing typed too)."""
    return patterns.parse(text).problem if text.strip() else ""


def layout_problem(text: str) -> str:
    """Why `text` can't be Organize files' layout (R12.1), or "" (empty: the default)."""
    return patterns.parse(text, naming=True).problem if text.strip() else ""


def folder_problem(text: str) -> str:
    """Why `text` can't be the playlists folder (R8.1, R13.6), or ""."""
    _folder, problems = settings.parse_root_playlists(json.dumps({"playlists": {"folder": text}}))
    return "A folder under the music folder, not hidden, such as Playlists" if problems else ""


def example_of(c: sqlite3.Connection, layout: str) -> str:
    """The Organize files layout's live example (R13.4): where it puts a song of the library,
    the first by album artist, album and track that it can place; "" when it can't be used or
    the library has none. On a thread, never the GUI thread."""
    parsed = patterns.parse(layout or patterns.LAYOUT, naming=True)
    if parsed.problem:
        return ""
    ids = [int(i) for (i,) in c.execute(
        "SELECT id FROM song WHERE title IS NOT NULL AND title != '' AND album IS NOT NULL"
        " ORDER BY album_key, disc, track, path LIMIT 20"
    )]  # fmt: skip
    articles = albums.articles_of(c)
    for source in organize.sources_of(c, ids):
        found = organize.target(parsed, source, articles)
        if found:
            return found
    return ""


# ---------- a change (what a row's control does) ----------


@dataclass(frozen=True)
class Change:
    """What a row's change writes: in which file (ROOT or SHARED), which group (a root's "" for
    its own fields, `skip`) and the fields."""

    file: str
    group: str
    fields: Mapping[str, object]


def _number(value: object, least: float, most: float, whole: bool) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    if not least <= number <= most:
        return None
    if whole:
        return round(number) if number == round(number) else None
    return number


def change(key: str, value: object, state: State) -> Change | str:
    """What setting row `key` to `value` writes (`Change`), or why it can't be (the text the row
    shows); a row of the root's settings can't be changed while they are locked (R1.5.2), nor one
    of the folder's groups before a folder is chosen (R13.1)."""
    row = next((r for g, _, _ in GROUPS for r in controls_of(g, state) if r["key"] == key), None)
    if row is None:
        opened = replace(state, folder=True)
        if key in FOLDER_ROWS or any(
            r["key"] == key for g in FOLDER_GROUPS for r in rows_of(g, opened)
        ):
            return FOLDER_FIRST
        return f"no such setting: {key}"
    if not row["enabled"] and not key.startswith("online.services."):
        return state.locked or "This can't be changed now"
    kind, file = row["kind"], row["file"]
    group, _, name = key.partition(".")
    if key.startswith("online.services."):
        services = dict(state.shared["online"]["services"])  # type: ignore[call-overload]
        if not isinstance(value, bool):
            return "On or off"
        services[key.rpartition(".")[2]] = value
        return Change(SHARED, "online", {"services": services})
    if kind == "switch":
        if not isinstance(value, bool):
            return "On or off"
    elif kind in ("choice", "menu", "palette"):
        allowed = [o["value"] for o in row["options"]]
        if isinstance(value, bool) or value not in allowed:
            return f"One of {', '.join(str(o['label']) for o in row['options'])}"
        value = allowed[allowed.index(value)]  # 96, never QML's 96.0
        if key == "playback.device":
            value = value or None
    elif kind == "number":
        whole = isinstance(row["step"], int)
        got = _number(value, row["least"], row["most"], whole)
        if got is None:
            unit = f" {row['unit']}" if row["unit"] else ""
            return f"From {row['least']:g} to {row['most']:g}{unit}"
        value = float(got) if key == "playback.replaygain_default" else got
    elif kind == "text":
        text = str(value).strip()
        problem = (layout_problem(text) if key == "patterns.organize"
                   else settings.cover_name_problem(text) if key == "album_art.file_name"
                   else folder_problem(text))  # fmt: skip
        if problem:
            return problem
        value = text or None
    else:
        return f"{row['name']} isn't set this way"
    return Change(file, group, {name: value})


def listed(key: str, action: str, index: int, text: str, state: State) -> Change | str:
    """What a list row's `action` writes (R13.2, R13.3, R13.4): "add" `text`, "remove", "up" or
    "down" the item at `index`; or why it can't be. Removing a folder a .musikataignore keeps out
    is the app's (`Hooks.unignore`), never a settings change."""
    if not state.folder:
        return FOLDER_FIRST
    if state.locked:
        return state.locked
    if key == "tags.articles":
        items, group, name = list(state.root.tags.articles), "tags", "articles"
    elif key == "patterns.user":
        items, group, name = list(state.root.tags.patterns), "patterns", "user"
    elif key == "skip":
        items, group, name = list(state.root.skip), "", "skip"
    else:
        return f"no such list: {key}"
    if action == "add":
        word = text.strip()
        if key == "tags.articles":
            if not word or " " in word:
                return "One word, such as Die"
            if word.casefold() in (a.casefold() for a in items):
                return f"{word} is in the list already"
        elif key == "patterns.user":
            problem = pattern_problem(word) or ("Type a pattern" if not word else "")
            if problem:
                return problem
            if word in items:
                return "That pattern is in the list already"
        else:
            folder = settings.skip_folder(word)
            if folder is None:
                return "A folder under the music folder, such as _Incoming/Unsorted"
            if folder in items:
                return f"{folder} is skipped already"
            word = folder
        items.append(word)
    elif action in ("remove", "up", "down"):
        if not 0 <= index < len(items):
            return "No such item"
        if action == "remove":
            del items[index]
        else:
            other = index - 1 if action == "up" else index + 1
            if not 0 <= other < len(items):
                return "It can't move further"
            items[index], items[other] = items[other], items[index]
    else:
        return f"no such action: {action}"
    return Change(ROOT, group, {name: tuple(items)})


def genre_text(state: State) -> str:
    """The Genre list as the sheet edits it (R9.6): one genre a line, the built-in one until it
    is set."""
    found = state.root.tags.genres
    return "\n".join(found if found is not None else BUILT_IN_GENRES)


def same_text(state: State) -> str:
    """The genres the user has said are the same (R9.5), as the sheet edits them: a group a line,
    its names between commas."""
    return "\n".join(", ".join(g) for g in state.root.tags.same_genres)


def same_of(text: str) -> tuple[tuple[str, ...], ...]:
    """The groups of genres said to be the same from the sheet's text: each line's names between
    commas or semicolons, each once; a line of fewer than two names left out."""
    groups = []
    for line in text.splitlines():
        names = tuple(dict.fromkeys(n.strip() for n in line.replace(";", ",").split(",")
                                    if n.strip()))  # fmt: skip
        if len(names) >= 2:
            groups.append(names)
    return tuple(groups)


def genres_of(text: str) -> tuple[str, ...] | None:
    """The Genre list from the sheet's text: each line a genre, the spaces around it and the
    empty lines left out, each once; None (the built-in list) when it is the built-in list."""
    names = tuple(dict.fromkeys(n.strip() for n in text.splitlines() if n.strip()))
    return None if names == tuple(BUILT_IN_GENRES) else names


def applied(state: State, done: Change) -> State:
    """The state after `done`: the root's settings as the file would read with it (R13.9's
    defaults for what it couldn't use), or the shared values with its fields."""
    if done.file == ROOT:
        data = settings.with_root_fields(state.root, done.group, done.fields)
        found = settings.parse_root(json.dumps(data))
        return replace(state, root=found)
    shared = {g: dict(v) for g, v in state.shared.items()}
    shared.setdefault(done.group, {}).update(done.fields)
    return replace(state, shared=shared)


# ---------- the bridge ----------


@dataclass
class Hooks:
    """What a change reaches beyond the dialog (app.py gives these): `root_changed`, the
    consumers of the root's settings given them anew (R13.9: what writes tags, covers, playlists,
    lyrics, sorts and scans); `keep_root`, the root's settings.json written with a change (on the
    keeping thread); `shared_changed`, a shared change applied and kept (on the same thread);
    `devices`, the sound outputs; `ignored`, the folders a .musikataignore keeps out (off the GUI
    thread); `unignore`, one let back in (its .musikataignore removed, then a scan); `example`,
    the layout's example (off the GUI thread); `rescan` and `equalizer`, Library's Rescan and
    Playback's Equalizer…; `cache_size` and `clear_cache`, the lookup cache's bytes and Clear
    lookup cache, which gives the bytes it held (both off the GUI thread, R13.10, A7.7)."""

    root_changed: Callable[[settings.Root], None] = lambda _r: None
    keep_root: Callable[[Change], None] = lambda _c: None
    shared_changed: Callable[[str, Mapping[str, object]], None] = lambda _g, _f: None
    devices: Callable[[], Sequence[tuple[str, str]]] = lambda: ()
    ignored: Callable[[Sequence[str]], Sequence[str]] = lambda _s: ()
    unignore: Callable[[str], object] = lambda _f: None
    example: Callable[[str], str] = lambda _l: ""
    rescan: Callable[[], object] = lambda: None
    equalizer: Callable[[], object] = lambda: None
    cache_size: Callable[[], int] = lambda: 0
    clear_cache: Callable[[], int] = lambda: 0


class Preferences(QObject):
    """The Settings dialog's bridge (R13): open or not, the group chosen, its rows (`rows_of`),
    the pill saying which file (R13.9) and the group's note, the Genre list's sheet (R9.6), and
    the theme shown (`dark`, R6.2) with ⋮'s theme items (R6.6). `system` says the system's
    colour scheme ("dark", "light" or "": unknown), read again when `systemChanged` is called.
    While the palette rotates (R6.2.4) it looks at the `clock`, in `zone` (None: the computer's),
    as each hour turns and gives the theme the palette whose turn it is. With no music folder
    (the first start's, R13.1) it opens at General, and a folder's group says it waits for one
    (`waiting`)."""

    changed = Signal()  # open or not, the group, its rows, the sheet
    darkChanged = Signal()
    paletteChanged = Signal()
    pickRoot = Signal()  # General's Change…: Main.qml opens the folder dialog (R2.1)
    # a shared change, by group and fields, once given to the app: what lives beyond the window
    # follows it (Keep running and Start at login, R20.8: app.Session)
    sharedChanged = Signal(str, dict)  # noqa: N815

    def __init__(
        self,
        state: State,
        hooks: Hooks | None = None,
        system: Callable[[], str] = lambda: "",
        parent: QObject | None = None,
        sync: QObject | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        zone: tzinfo | None = None,
    ) -> None:
        super().__init__(parent)
        self.state, self.hooks, self._system = state, hooks or Hooks(), system
        self._clock, self._zone = clock, zone  # Rotate palette's (R6.2.4); None: the computer's
        self._sync = sync  # the Sync page's bridge (musikata.sync), with a music folder open
        self._open = False
        # Tags, as S01 draws it, until one is chosen; General, first, while there is no music
        # folder, its switches working as S04 draws it (R13.1)
        self._group = GROUPS[1][0] if state.folder else GROUPS[0][0]
        self._scroll = ""  # a tour's: the part of Sync's page scrolled to ("copies", "shared")
        self._sheet = False
        self._message = ""
        self._dark = self._work_out_dark()
        self._turning = QTimer(self)  # to the next look at the clock, while the palette rotates
        self._turning.setSingleShot(True)
        self._turning.timeout.connect(self.turnPalette)
        self._palette = ""
        self._work_out_palette()
        look = state.shared["appearance"]
        # the wheel's smooth scrolling (R6.13), as every view of the window reads it
        self._scrolling = Scrolling(
            bool(look.get("smooth_scrolling", True)),
            str(look.get("reduce_motion", "system")),
            parent=self,
        )
        self._searcher = Searcher(self)
        self._closed = False

    def _work_out_dark(self) -> bool:
        return dark_of(str(self.state.shared["appearance"]["theme"]), self._system())

    def _work_out_palette(self) -> bool:
        """The palette that shows now (R6.2.3, R6.2.4), and, while it rotates, the next look at
        the clock; whether it is another than it was."""
        look, now = self.state.shared["appearance"], self._clock()
        palette = rotation.shown(look, now, self._zone)
        if look.get("palette_rotate", "never") == "never":
            self._turning.stop()
        else:  # a moment past the hour, never just before it
            self._turning.start(round(rotation.wait(now, self._zone) * 1000) + 20)
        was, self._palette = self._palette, palette
        self.state = replace(self.state, showing=palette)
        return palette != was

    def _redo(self) -> None:
        look = self.state.shared["appearance"]
        self._scrolling.set_on(bool(look.get("smooth_scrolling", True)))
        self._scrolling.set_motion(str(look.get("reduce_motion", "system")))
        dark = self._work_out_dark()
        if dark != self._dark:
            self._dark = dark
            self.darkChanged.emit()
        if self._work_out_palette():
            self.paletteChanged.emit()
        self.changed.emit()

    @Slot()
    def turnPalette(self) -> None:  # noqa: N802
        """The clock looked at while the palette rotates (R6.2.4): the one whose turn it is shown,
        its card chosen where the picker is open. The rows of another group are left alone, with
        what is being typed in them."""
        if self._work_out_palette():
            self.paletteChanged.emit()
            if self._open and self._group == "appearance":
                self.changed.emit()

    def set_locked(self, locked: str) -> None:
        """Why the root's settings can't be changed, now (R1.5.2: `locked_text`): the root found
        read-only by a refused save shows so at once, its rows unchanged from then on."""
        if locked != self.state.locked:
            self.state = replace(self.state, locked=locked)
            self.changed.emit()

    # ---------- open, close and the group ----------

    @Slot()
    def open(self) -> None:
        """Ctrl+, or ⋮ › Settings… (R13.1): open at the group last chosen, the sound outputs and
        the folders ignored found again."""
        self._open, self._sheet, self._message = True, False, ""
        self.state = replace(self.state, devices=tuple(self.hooks.devices()), typed={})
        self._look()
        self.changed.emit()

    @Slot()
    def close(self) -> None:
        """Esc, the × or a click beside it."""
        if self._open:
            self._open = self._sheet = False
            self.state = replace(self.state, typed={})
            self.changed.emit()

    @Slot(str)
    def choose(self, group: str) -> None:
        """A group of the left column."""
        if group in (g for g, _, _ in GROUPS) and group != self._group:
            self._group, self._message = group, ""
            self.state = replace(self.state, typed={})
            self.changed.emit()

    def _look(self) -> None:
        """The folders a .musikataignore keeps out, the layout's example and the lookup cache's
        size, found off the GUI thread (scanner.ignored_folders reads the disk, the example and
        the size the index)."""
        if self._closed:
            return
        skip, layout = (
            self.state.root.skip,
            self.state.typed.get("patterns.organize", self.state.root.tags.layout or ""),
        )
        ignored, example, size = self.hooks.ignored, self.hooks.example, self.hooks.cache_size
        self._searcher.submit("look", lambda: (tuple(ignored(skip)), example(layout), size()),
                              self._looked)  # fmt: skip

    def _looked(self, found: tuple[tuple[str, ...], str, int] | None) -> None:
        if found is None or self._closed:
            return
        self.state = replace(self.state, ignored=found[0], example=found[1], cache=found[2])
        self.changed.emit()

    def _cleared(self, held: int | None) -> None:
        """Clear lookup cache done (or failed: None, the log saying why): its size and what it
        held."""
        if self._closed:
            return
        if held is None:
            self._message = "The lookup cache couldn't be cleared: the app log says why"
        else:
            self.state = replace(self.state, cache=0)
            self._message = f"Cleared {size_text(held)} of lookups" if held else EMPTY_CACHE
        self.changed.emit()

    # ---------- changes ----------

    def _do(self, done: Change | str, key: str = "") -> bool:
        if isinstance(done, str):
            self._message = done
            self.changed.emit()
            return False
        old = self.state
        self.state = replace(applied(old, done), typed={
            k: v for k, v in old.typed.items() if k != key})  # fmt: skip
        self._message = ""
        if done.file == ROOT:
            self.hooks.root_changed(self.state.root)
            self.hooks.keep_root(done)
        else:
            self.hooks.shared_changed(done.group, done.fields)
            self.sharedChanged.emit(done.group, dict(done.fields))
        if done.file == ROOT and done.group in ("patterns", ""):
            self._look()
        self._redo()
        return True

    def follow(self, group: str, fields: Mapping[str, object]) -> None:
        """Shared values changed and kept elsewhere (Now Playing's gear: the bands, speed and sand,
        R11.3.1, R11.6.3): shown in their rows, not kept again."""
        mine = self.state.shared.get(group, {})
        if any(mine.get(k) != v for k, v in fields.items()):
            self.state = applied(self.state, Change(SHARED, group, dict(fields)))
            self._redo()

    @Slot(str, "QVariant")
    def set(self, key: str, value: object) -> None:
        """A row's control changed: kept and in effect at once (R13.1), or why it can't be said
        under the row. A text field's text that isn't a value yet is kept as typed (`typed`)."""
        found = change(key, value, self.state)
        if isinstance(found, Change) and key in rotation.KEYS:  # on from what shows (R6.2.4)
            look = self.state.shared["appearance"]
            fields = rotation.started(look, self._palette, found.fields, self._clock())
            found = replace(found, fields=fields)
        kind = next((r["kind"] for g, _, _ in GROUPS for r in controls_of(g, self.state)
                     if r["key"] == key), "")  # fmt: skip
        if isinstance(found, str) and kind == "text":
            self.state = replace(self.state, typed={**self.state.typed, key: str(value)})
            self.changed.emit()
            return
        self._do(found, key)

    @Slot(str, str, int, str)
    def act(self, key: str, action: str, index: int = -1, text: str = "") -> None:
        """A row's button or a list's Add, ↑, ↓ or ×; with no music folder (R13.1), only Clear
        lookup cache's, the one shown that can act."""
        if not self.state.folder and key != "online.cache":  # General's switches are set()s
            self._do(FOLDER_FIRST)
            return
        if key == "library.root":
            if action == "change":
                self.close()
                self.pickRoot.emit()
            elif action == "rescan":
                self.hooks.rescan()
            return
        if key == "playback.equalizer":
            self.close()
            self.hooks.equalizer()
            return
        if key == "tags.genres":
            self.editGenres()
            return
        if key == "online.cache":  # emptied off the GUI thread (R13.10, A7.7)
            self._searcher.submit("cache", self.hooks.clear_cache, self._cleared)
            return
        if key == "skip" and action == "remove":
            items = skipped_items(self.state)
            if 0 <= index < len(items) and items[index]["source"] == "ignore":
                if self.state.locked:
                    self._do(self.state.locked)
                    return
                self.hooks.unignore(items[index]["text"])
                self.state = replace(self.state, ignored=tuple(
                    f for f in self.state.ignored if f != items[index]["text"]))  # fmt: skip
                self.changed.emit()
                return
        if self._do(listed(key, action, index, text, self.state), key) and action == "add":
            self.state = replace(self.state, typed={
                k: v for k, v in self.state.typed.items() if k != key})  # fmt: skip
            self.changed.emit()

    # ---------- the Genre list's sheet (R9.6) ----------

    @Slot()
    def editGenres(self) -> None:  # noqa: N802
        """Genre list › Edit list…"""
        self._sheet = True
        self.changed.emit()

    @Slot()
    def closeGenres(self) -> None:  # noqa: N802
        self._sheet = False
        self.changed.emit()

    @Slot(str, str)
    def saveGenres(self, text: str, same: str) -> None:  # noqa: N802
        """The sheet's Save: the list kept as typed, one genre a line (the built-in one when it
        is that list), and the genres said to be the same (R9.5), a group a line."""
        fields = {"genres": genres_of(text), "same_genres": same_of(same)}
        refused = FOLDER_FIRST if not self.state.folder else self.state.locked
        if self._do(refused or Change(ROOT, "tags", fields)):
            self._sheet = False
            self.changed.emit()

    @Slot(str)
    def resetGenres(self, same: str) -> None:  # noqa: N802
        """The sheet's Use built-in: the built-in list saved, the groups as typed."""
        self.saveGenres("\n".join(BUILT_IN_GENRES), same)

    # ---------- the theme (R6.2, R6.6) ----------

    @Slot(str)
    def setTheme(self, theme: str) -> None:  # noqa: N802
        """⋮ › Theme's items, and Appearance's Theme."""
        self.set("appearance.theme", theme)

    @Slot()
    def systemChanged(self) -> None:  # noqa: N802
        """The system's colour scheme changed: Match system follows it."""
        self._redo()

    def go(self, step: Mapping[str, Any]) -> None:
        """A tour's step (A1.6): {"settings": "tags"} opens the dialog at that group, its rows as
        a root that can be written shows them, as S01 draws them (the tour's demo library is
        mounted read-only, and a tour keeps nothing either way); any other step leaves it
        closed; {"scroll": "copies"} scrolls Sync's page down to its copies, as S06 draws it, and
        {"scroll": "shared"} to its shared folder's row, as S06's inset does."""
        group = step.get("settings")
        scroll = step.get("scroll", "")
        self._scroll = scroll if isinstance(scroll, str) else ""
        if isinstance(group, str):
            self._group = group
            self.state = replace(self.state, locked="")
            self.open()
        else:
            self.close()

    def shut(self) -> None:
        """For closing the window: what is being looked for is waited on, its answer dropped."""
        self._closed = True
        self._turning.stop()
        self._searcher.wait()
        self.hooks = Hooks()

    # ---------- what QML reads ----------

    def _get_groups(self) -> list[dict[str, Any]]:
        return [{"key": k, "name": n, "icon": i, "chosen": k == self._group} for k, n, i in GROUPS]

    def _get_rows(self) -> list[dict[str, Any]]:
        return [r for r in rows_of(self._group, self.state) if r["key"] not in SHOWN_LATER]

    def _get_pill(self) -> dict[str, str]:
        return pill_of(file_of(self._group, self.state), self.state.locked)

    def _get_row_pills(self) -> dict[str, dict[str, str]]:
        return {f: pill_of(f, self.state.locked) for f in (ROOT, SHARED)}

    def _get_themes(self) -> list[dict[str, Any]]:
        theme = self.state.shared["appearance"]["theme"]
        return [{"key": k, "text": t, "checked": k == theme} for k, t in THEMES]

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    group = QtProperty(str, lambda self: self._group, notify=changed)
    title = QtProperty(str, lambda self: dict((k, n) for k, n, _ in GROUPS)[self._group],
                       notify=changed)  # fmt: skip
    groups = QtProperty(list, _get_groups, notify=changed)
    rows = QtProperty(list, _get_rows, notify=changed)
    pill = QtProperty(dict, _get_pill, notify=changed)
    rowPills = QtProperty(dict, _get_row_pills, notify=changed)
    note = QtProperty(str, lambda self: "" if waiting_of(self._group, self.state)
                      else NOTES.get(self._group, ""), notify=changed)  # fmt: skip
    waiting = QtProperty(str, lambda self: waiting_of(self._group, self.state), notify=changed)
    locked = QtProperty(str, lambda self: self.state.locked, notify=changed)
    message = QtProperty(str, lambda self: self._message, notify=changed)
    genreSheet = QtProperty(bool, lambda self: self._sheet, notify=changed)
    genreText = QtProperty(str, lambda self: genre_text(self.state), notify=changed)
    sameText = QtProperty(str, lambda self: same_text(self.state), notify=changed)
    themes = QtProperty(list, _get_themes, notify=changed)
    dark = QtProperty(bool, lambda self: self._dark, notify=darkChanged)
    palette = QtProperty(dict, lambda self: palettes.of(self._palette), notify=paletteChanged)
    scrolling = QtProperty(QObject, lambda self: self._scrolling, constant=True)  # R6.13
    sync = QtProperty(QObject, lambda self: self._sync, constant=True)  # R13.12
    scrollTo = QtProperty(str, lambda self: self._scroll, notify=changed)  # noqa: N815  # a tour's
    # R6.12.2: a click selects a folder, album, artist or genre and a double click opens it; off,
    # a click opens it
    openOnDoubleClick = QtProperty(
        bool,
        lambda self: bool(self.state.shared["appearance"].get("open_on_double_click", True)),
        notify=changed,
    )
