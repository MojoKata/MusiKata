"""The Equalizer panel in the running app (R19.2, N05-equalizer, N06-equalizer-graphic): opened from
Now Playing's Equalizer button and ⋮ › Equalizer… (R6.6), floating over the view while the music
plays. What it shows and what each control does are decided here, the QML only binding
(docs/process/coding.md):

- **The top row:** the on/off switch; the preset picker with the preset playing, "(changed)" while
  its bands are set and not saved (R19.3), and a one-word pill saying why it plays ("Genre",
  "Song"), the words of R19.4 in its tooltip ("Classical, chosen by genre"; "Car, for this
  song"); the Parametric / Graphic switch (R19.6); the preset's actions (R19.3, R19.7).
- **Parametric** (N05): the response from 20 Hz to 20 kHz with a numbered handle per band, and
  under it the selected band's handle, type, frequency, gain and Q, and the preamp. Dragging a
  handle, the wheel over it, double-clicks and Delete (R19.2) come here as plain numbers: the
  pointer's place as fractions of the graph, the wheel's notches; the keyboard's arrows, Page
  Up / Down and Delete do the same (R18.2).
- **Graphic** (N06): the preamp and ten sliders with their values, the curve across them.
- **The level held down** (R19.1): "−2.7 dB more, to keep from clipping", from Player.headroom.
- **Choose by genre** (R19.4): the switch, the sentence saying which preset plays and why, and
  Genres…'s table, a genre added from the library's genres and R9.6's list.
- **Changing kind** (R19.6): parametric to graphic first shows both curves and how close the ten
  sliders come, to confirm; a built-in one becomes a custom copy ("Rock (graphic)").
- **Import… and Export…** (R19.7): the file read or written on the panel's own thread (a file is
  small, but it may be on a slow drive: coding.md's "Threads and processes" keeps every file off
  the GUI thread), what was skipped listed after an import, a file that can't be read said so in
  the panel.

What plays is the Player bridge's `equalizer` (presets.Choice), changed here and heard at once
through `Player.equalizer_changed`, which keeps what is saved in the shared settings (R19.5). The
curves are presets' and eq's, worked out here and drawn by curveitem.py as one image."""

from __future__ import annotations

import logging
import math
import os
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import numpy as np
from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QUrl, Signal, Slot

from musikata_core.audio import presets
from musikata_core.audio.eq import CUTS, FREQS, GAINS, QS, TYPES, Band, curve_db, response_db
from musikata_core.audio.presets import (
    BUILT_IN_NAMES,
    CURVE_RATE,
    GRAPHIC_FREQS,
    MAX_BANDS,
    Choice,
    Imported,
    Pick,
    Preset,
    PresetFileError,
)

log = logging.getLogger(__name__)

CURVE_POINTS = 241  # the curve's points across the graph, every 1/80 of a decade (as N05 draws)
SPAN = GAINS[1]  # the graph's and the sliders' dB, up and down
FREQ_STEP = 2 ** (1 / 12)  # ← / → move a band a twelfth of an octave
GAIN_STEP = 0.5  # ↑ / ↓ move a band, a slider or the preamp half a dB
Q_STEP = 2 ** (1 / 6)  # a notch of the wheel, or Page Up / Down, changes a band's Q this much
MAX_FILE = 1 << 20  # an Equalizer APO file larger than this isn't one
MINUS = "−"  # the minus R19 and the mockups write
TYPE_NAMES = {"bell": "Bell", "low-shelf": "Low shelf", "high-shelf": "High shelf",
              "low-cut": "Low cut", "high-cut": "High cut"}  # fmt: skip
GRAPHIC_LABELS = ("31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
# the graph's grid (N05): dB across, frequencies up
GRID_DB = (12, 6, 0, -6, -12)
GRID_FREQS = ((20, "20 Hz"), (50, "50"), (100, "100"), (200, "200"), (500, "500"), (1000, "1k"),
              (2000, "2k"), (5000, "5k"), (10_000, "10k"), (20_000, "20k"))  # fmt: skip
# what each field of the panel holds: its limits, and whether its slider is logarithmic
FIELDS = {"freq": (FREQS, True), "gain": (GAINS, False), "q": (QS, True), "preamp": (GAINS, False)}
TOUR_CAR = Preset("Car", "graphic", -2.0, gains=(4.0, 3.5, 1.5, 0.0, -1.0, 0.0, 1.0, 2.0, 2.5, 2.0))


# ---------- numbers and their words ----------


def signed(value: float, digits: int = 1) -> str:
    """A gain with its sign: +2.5, −5.0, +0.0 (never −0.0)."""
    value = round(value, digits) or 0.0
    return f"{value:+.{digits}f}".replace("-", MINUS)


def db_text(value: float) -> str:
    """A gain or the preamp as its field shows it: +2.5 dB, −5.0 dB."""
    return f"{signed(value)} dB"


def freq_text(freq: float) -> str:
    """A band's frequency as its field shows it (N05): 31.5 Hz, 250 Hz, 4.00 kHz, 12.0 kHz."""
    if freq < 100:
        return f"{freq:.1f} Hz"
    if freq < 999.5:
        return f"{freq:.0f} Hz"
    if freq < 9995:
        return f"{freq / 1000:.2f} kHz"
    return f"{freq / 1000:.1f} kHz"


def q_text(q: float) -> str:
    """A band's Q as its field shows it: 1.20."""
    return f"{q:.2f}"


_TYPED = re.compile(r"^\s*([-+−]?(?:\d+(?:[.,]\d*)?|[.,]\d+))\s*([a-z]*)\s*$", re.I)


def _typed(text: str) -> tuple[float, str] | None:
    m = _TYPED.match(text)
    if m is None:
        return None
    return float(m.group(1).replace("−", "-").replace(",", ".")), m.group(2).lower()


def parse_freq(text: str) -> float | None:
    """A frequency typed into its field, in Hz: 4000, 4k, 4 kHz, 4,5 kHz, 250hz; None when it
    isn't one."""
    found = _typed(text)
    if found is None:
        return None
    value, unit = found
    scale = {"": 1.0, "hz": 1.0, "k": 1000.0, "khz": 1000.0}.get(unit)
    return value * scale if scale is not None else None


def parse_db(text: str) -> float | None:
    """A gain typed into its field: -3, −3, +2.5 dB, 2,5; None when it isn't one."""
    found = _typed(text)
    return found[0] if found is not None and found[1] in ("", "db") else None


def parse_q(text: str) -> float | None:
    """A Q typed into its field: 1.2, 0,7; None when it isn't one."""
    found = _typed(text)
    return found[0] if found is not None and found[1] == "" else None


PARSERS: dict[str, Callable[[str], float | None]] = {
    "freq": parse_freq, "gain": parse_db, "q": parse_q, "preamp": parse_db,
}  # fmt: skip


def clamped(value: float, limits: tuple[float, float]) -> float:
    return min(max(value, limits[0]), limits[1])


def fraction(value: float, limits: tuple[float, float], logarithmic: bool) -> float:
    """Where `value` is along a slider of `limits`, 0 to 1: by its logarithm for a frequency or a
    Q (N05's sliders)."""
    low, high = limits
    value = clamped(value, limits)
    if logarithmic:
        return math.log(value / low) / math.log(high / low)
    return (value - low) / (high - low)


def from_fraction(at: float, limits: tuple[float, float], logarithmic: bool) -> float:
    """The value at `at` (0 to 1) along a slider of `limits`."""
    low, high = limits
    at = clamped(at, (0.0, 1.0))
    return low * (high / low) ** at if logarithmic else low + at * (high - low)


# ---------- the bands on the graph ----------


def handle_db(band: Band) -> float:
    """Where a band's handle sits on the graph, in dB: on its own curve at its frequency, so a
    bell's is its gain, a shelf's half of it and a cut's its Q's (−3 dB at 0.71), as N05 draws."""
    return float(response_db(band, np.array([band.freq]), CURVE_RATE)[0])


def gain_for(band: Band, db: float) -> float:
    """The gain that puts `band`'s handle at `db` (`handle_db`): a bell's is that, a shelf's
    twice it; a cut has none to set."""
    if band.type in CUTS:
        return band.gain
    return clamped(db * (2 if band.type in ("low-shelf", "high-shelf") else 1), GAINS)


def curve_freqs(low: float, high: float, n: int = CURVE_POINTS) -> np.ndarray:
    """`n` frequencies evenly spread by their logarithm from `low` to `high`."""
    return np.asarray(low * (high / low) ** (np.arange(n) / (n - 1)))


def parametric_curve(bands: Sequence[Band]) -> list[float]:
    """The bands' curve in dB across N05's graph, 20 Hz to 20 kHz, without the preamp."""
    return [float(v) for v in curve_db(bands, curve_freqs(*FREQS), CURVE_RATE)]


def graphic_curve(gains: Sequence[float]) -> list[float]:
    """Ten sliders' curve in dB across N06's sliders, from the first's frequency to the last's:
    the sliders are an octave apart, so it lines up with them."""
    freqs = curve_freqs(GRAPHIC_FREQS[0], GRAPHIC_FREQS[-1])
    return [float(v) for v in curve_db(presets.graphic_bands(gains), freqs, CURVE_RATE)]


def free_place(bands: Sequence[Band]) -> float:
    """Where a band added from the keyboard goes: the middle, by its logarithm, of the widest gap
    between 20 Hz, the bands' frequencies and 20 kHz."""
    edges = sorted([FREQS[0], *(b.freq for b in bands), FREQS[1]])
    gaps = [(math.log(b / a), a, b) for a, b in zip(edges, edges[1:], strict=False)]
    _, low, high = max(gaps)
    return math.sqrt(low * high)


def nudged(band: Band, key: str) -> Band:
    """A band moved by a key (R19.2, R18.2): ← and → its frequency a twelfth of an octave, ↑ and ↓
    its gain half a dB (a cut has none), Page Up and Down its Q, Home its gain to 0 dB."""
    if key in ("left", "right"):
        step = FREQ_STEP if key == "right" else 1 / FREQ_STEP
        return replace(band, freq=clamped(band.freq * step, FREQS))
    if key in ("up", "down") and band.type not in CUTS:
        step = GAIN_STEP if key == "up" else -GAIN_STEP
        return replace(band, gain=clamped(band.gain + step, GAINS))
    if key in ("pageUp", "pageDown"):
        return wheeled(band, 1 if key == "pageUp" else -1)
    if key == "home" and band.type not in CUTS:
        return replace(band, gain=0.0)
    return band


def wheeled(band: Band, notches: float) -> Band:
    """A band's Q after the wheel turned `notches` over its handle (R19.2): up narrows it."""
    return replace(band, q=clamped(band.q * Q_STEP**notches, QS))


def stepped(value: float, field: str, direction: int) -> float:
    """A field's value moved a step by its slider's arrow keys: a frequency a twelfth of an
    octave, a Q a sixth of one, a gain or the preamp half a dB."""
    limits, logarithmic = FIELDS[field]
    if logarithmic:
        step = FREQ_STEP if field == "freq" else Q_STEP
        return clamped(value * step**direction, limits)
    return clamped(value + GAIN_STEP * direction, limits)


# ---------- what the panel says ----------


def pill(pick: Pick) -> tuple[str, str]:
    """The preset picker's pill (N05, N06): one word, R19.4's words in its tooltip; none for a
    preset chosen in the panel."""
    if pick.why == "genre":
        return "Genre", f"{pick.preset}, chosen by genre"
    if pick.why == "song":
        return "Song", f"{pick.preset}, for this song"
    return "", ""


def why_text(pick: Pick, title: str, by_genre: bool) -> str:
    """What Choose by genre's row says of the song playing (R19.4, N05, N06)."""
    if not by_genre:
        return f"Every song plays with {pick.preset}"
    if pick.why == "genre":
        if title:
            return f"{title} is {pick.genre}, so it plays with {pick.preset}"
        return f"{pick.genre} songs play with {pick.preset}"
    if pick.why == "song":
        return f"{pick.preset} was chosen for this song; the next song takes its genre's preset"
    if title:
        return f"{title} has no genre with a preset, so it plays with {pick.preset}"
    return f"Each song plays with its genre's preset, else with {pick.preset}"


def clipping_text(headroom: float) -> str:
    """The line under the preamp (R19.1): "−2.7 dB more, to keep from clipping"; "" when the level
    isn't held down."""
    held = round(headroom, 1)
    return f"{MINUS}{held:.1f} dB more, to keep from clipping" if held > 0 else ""


def close_text(closest: float) -> str:
    """How near ten sliders come to a parametric curve (R19.6)."""
    return f"Ten sliders come within {closest:.1f} dB of this curve"


def shown_name(name: str, changed: bool) -> str:
    """The preset picker's name: "Bass boost (changed)" while its bands are set and not saved."""
    return f"{name} (changed)" if changed else name


def actions(built_in: bool, changed: bool) -> list[dict[str, str]]:
    """The preset's actions beside the kind switch (N05, N06): a built-in one can't be changed,
    so it is duplicated, or its bands as set saved as new; a custom one is updated, renamed or
    deleted (R19.3). Import… and Export… go with a built-in's, and in the picker's menu with
    New preset and Save as new… for every preset."""
    if built_in:
        first = {"id": "saveAs", "label": "Save as new…"} if changed else {
            "id": "duplicate", "label": "Duplicate"}  # fmt: skip
        return [first, {"id": "import", "label": "Import…"}, {"id": "export", "label": "Export…"}]
    return [{"id": "update", "label": "Update"}, {"id": "rename", "label": "Rename…"},
            {"id": "delete", "label": "Delete"}]  # fmt: skip


MENU_ACTIONS = [
    {"id": "new", "label": "New preset"},
    {"id": "saveAs", "label": "Save as new…"},
    {"id": "import", "label": "Import…"},
    {"id": "export", "label": "Export…"},
]
NEW_PRESET = "New preset"  # New preset's name, or the first free one after it (R19.3)


def imported_text(name: str, file: str, imported: Imported) -> tuple[str, list[str]]:
    """What the panel says after an import (R19.7): the preset made, and the lines skipped and
    brought into range, each named."""
    lines = [f"Skipped: {line}" for line in imported.skipped]
    lines += [f"Brought into range: {line}" for line in imported.changed]
    return f"{name} imported from {file}", lines


def genre_choices(
    library: Iterable[str], built_in: Iterable[str], table: Mapping[str, str],
    key: Callable[[str], str],
) -> list[str]:  # fmt: skip
    """The genres Genres… offers to add (R19.4, R9.6): the library's, then the built-in list's,
    each once by `key` (its first spelling), none the table has, in order of name."""
    taken = {key(g) for g in table}
    found: dict[str, str] = {}
    for genre in (*library, *built_in):
        name = genre.strip()
        k = key(name)
        if name and k not in taken and k not in found:
            found[k] = name
    return sorted(found.values(), key=str.casefold)


def read_preset_file(path: str) -> Imported | str:
    """Import…'s file (R19.7) read as Equalizer APO's text, a custom preset named after it; why
    not, as the panel says it, when it can't be read or holds no filter MusiKata reads."""
    name = os.path.splitext(os.path.basename(path))[0]
    try:
        if os.path.getsize(path) > MAX_FILE:
            return "it is too large to be a preset"
        with open(path, "rb") as f:
            data = f.read(MAX_FILE + 1)
        return presets.read_apo(presets.decode_apo(data), name)
    except PresetFileError as e:
        return str(e)
    except OSError as e:
        return e.strerror or str(e)


def write_preset_file(path: str, text: str) -> str:
    """Export…'s file (R19.7) written; why not, as the panel says it ("" when written)."""
    try:
        with open(path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(text)
    except OSError as e:
        return e.strerror or str(e)
    return ""


def library_genres(read: Callable[[], sqlite3.Connection] | None) -> list[str]:
    """The genres of the library's songs (R9.6)."""
    if read is None:
        return []
    return [str(g) for (g,) in read().execute("SELECT DISTINCT genre FROM song_genre")]


def _path_of(url: object) -> str:
    """A file dialog's answer as a path ("" when it isn't a local file)."""
    u = url if isinstance(url, QUrl) else QUrl(str(url))
    if u.isLocalFile():
        return u.toLocalFile()
    return u.path() if not u.scheme() else ""


# ---------- the panel ----------

GRID_DB_ROWS = [{"level": d / SPAN, "text": signed(d, 0) if d else "0"} for d in GRID_DB]
GRID_FREQ_ROWS = [{"at": fraction(f, FREQS, True), "text": t} for f, t in GRID_FREQS]


def _getter(key: str, default: Any) -> Callable[[EqualizerPanel], Any]:
    """A property of the panel: its value as last worked out (`EqualizerPanel._view`)."""

    def get(self: EqualizerPanel) -> Any:
        return self._view.get(key, default)

    return get


class EqualizerPanel(QObject):
    """The Equalizer panel over `player` (the Player bridge, whose `equalizer` it changes), the
    library's genres read through `read`, R9.6's built-in list `genre_list` beside them; its
    files read and written by `executor` (its own thread by default)."""

    changed = Signal()  # everything it shows
    _imported = Signal(str, object)  # a file's path, and what read_preset_file gave
    _exported = Signal(str, str)  # a file's path, and why it couldn't be written ("": written)
    _genres_read = Signal(object)  # the library's genres

    def __init__(
        self,
        player: Any,
        read: Callable[[], sqlite3.Connection] | None = None,
        genre_list: Sequence[str] = (),
        executor: Callable[[], Executor] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._player, self._read, self._genre_list = player, read, tuple(genre_list)
        self._make_executor = executor or (
            lambda: ThreadPoolExecutor(1, thread_name_prefix="equalizer")
        )
        self._executor: Executor | None = None
        self._closed = False
        self._opened = False
        self._selected = 0
        self._shown = ""  # the preset the selection belongs to
        self._converting: tuple[Preset, float] | None = None  # R19.6: the graphic one, how close
        self._sheet: dict[str, str] = {}  # Save as new… or Rename…: what, its name, why not
        self._question: dict[str, str] = {}  # Delete's (R6.8)
        self._genres_open = False
        self._library: list[str] = []
        self._message = ""
        self._details: list[str] = []
        self._before: Choice | None = None  # the choice before a tour's step changed it
        self._view: dict[str, Any] = {}
        self._refresh()
        player.equalizerChanged.connect(self._refresh)
        player.changed.connect(self._refresh)  # the song's title
        self._imported.connect(self._on_imported)
        self._exported.connect(self._on_exported)
        self._genres_read.connect(self._on_genres)

    # ---------- what plays ----------

    @property
    def _choice(self) -> Choice:
        choice: Choice = self._player.equalizer
        return choice

    def _pick(self) -> Pick:
        pick: Pick = self._player.equalizer_pick()
        return pick

    def _name(self) -> str:
        return self._pick().preset

    def _preset(self) -> Preset:
        return self._choice.preset(self._name())

    def _heard(self, *kept: str) -> None:
        self._player.equalizer_changed(*kept)
        self._refresh()

    # ---------- opened and closed ----------

    @Slot()
    def open(self) -> None:
        if not self._opened:
            self._opened = True
            self._refresh()

    @Slot()
    def close(self) -> None:
        """The panel's ×, Esc or a click beside it: closed, what it asked let go."""
        if self._opened:
            self._opened = False
            self._sheet, self._question, self._genres_open = {}, {}, False
            self._converting = None
            self._message, self._details = "", []
            self._refresh()

    @Slot()
    def toggle(self) -> None:
        """Now Playing's Equalizer button: opens it, or closes it again."""
        if self._opened:
            self.close()
        else:
            self.open()

    # ---------- the top row ----------

    @Slot(bool)
    def setOn(self, on: bool) -> None:  # noqa: N802
        self._player.setEqualizerOn(on)

    @Slot(str)
    def choose(self, name: str) -> None:
        """A preset chosen in the picker (R19.3, R19.4)."""
        self._converting = None
        self._player.choosePreset(name)
        self._refresh()

    @Slot(str)
    def setKind(self, kind: str) -> None:  # noqa: N802
        """The Parametric / Graphic switch (R19.6): to graphic first asks, showing both curves;
        back to parametric at once, a custom preset's bands set and not saved."""
        preset = self._preset()
        if kind == preset.kind or kind not in presets.KINDS:
            self._converting = None
        elif kind == "graphic":
            self._converting = presets.to_graphic(preset)
        else:
            self._edit(presets.to_parametric(preset))
            return
        self._refresh()

    @Slot(bool)
    def confirmKind(self, confirmed: bool) -> None:  # noqa: N802
        """The question of R19.6 answered: the sliders as fitted, a built-in preset's as its
        custom copy ("Rock (graphic)"); or nothing changed."""
        converting, self._converting = self._converting, None
        if confirmed and converting is not None:
            graphic = converting[0]
            if graphic.name in BUILT_IN_NAMES:
                made = self._choice.add(replace(graphic, name=f"{graphic.name} (graphic)"))
                self._player.equalizer_changed("presets")
                self._player.choosePreset(made.name)
            else:
                self._edit(graphic)
                return
        self._refresh()

    def _edit(self, preset: Preset) -> None:
        """The preset playing set to `preset` (its kind changed), heard at once, not kept."""
        self._choice.edit = replace(preset, name=self._name())
        self._heard()

    # ---------- the preset's actions (R19.3, R19.7) ----------

    @Slot(str)
    def act(self, action: str) -> None:
        """One of the preset's actions: New preset, Duplicate, Save as new…, Update, Rename…,
        Delete (asked first). Import… and Export… are the file dialogs' (`importFile`,
        `exportFile`)."""
        name = self._name()
        names = self._choice.names()
        if action == "new":  # R19.1, R19.3: Flat's five bands, chosen and kept at once
            made = self._choice.add(presets.new_parametric(NEW_PRESET))
            self._player.equalizer_changed("presets")
            self._player.choosePreset(made.name)
        elif action == "duplicate":
            made = self._choice.add(replace(self._preset(), name=f"{name} copy"))
            self._player.equalizer_changed("presets")
            self._player.choosePreset(made.name)
        elif action == "saveAs":
            base = name if name not in BUILT_IN_NAMES else f"{name} copy"
            self._sheet = {"what": "saveAs", "title": "Save as new preset", "label": "Save",
                           "name": presets.unique_name(base, names), "problem": ""}  # fmt: skip
        elif action == "update" and self._choice.update(name):
            self._heard("presets")
        elif action == "rename" and name not in BUILT_IN_NAMES:
            self._sheet = {"what": "rename", "title": "Rename preset", "label": "Rename",
                           "name": name, "problem": ""}  # fmt: skip
        elif action == "delete" and name not in BUILT_IN_NAMES:
            self._question = {
                "title": f"Delete the preset {name}?",
                "detail": "The genres it plays for take the preset chosen instead.",
                "yes": "Delete", "name": name,
            }  # fmt: skip
        self._refresh()

    @Slot(str)
    def setName(self, name: str) -> None:  # noqa: N802
        """The name typed into Save as new… or Rename…: why it can't be one, said as it is."""
        if self._sheet:
            old = self._name() if self._sheet["what"] == "rename" else None
            problem = presets.name_problem(name, self._choice.names(), old)
            self._sheet = {**self._sheet, "name": name, "problem": problem}
            self._refresh()

    @Slot()
    def submitName(self) -> None:  # noqa: N802
        """Save as new… or Rename… done: the custom preset made from the bands as set, or the
        preset renamed; nothing while the name can't be one."""
        if not self._sheet:
            return
        name = self._sheet["name"].strip()
        old = self._name()
        renamed = old if self._sheet["what"] == "rename" else None
        problem = presets.name_problem(name, self._choice.names(), renamed)
        if problem:
            self._sheet = {**self._sheet, "problem": problem}
        elif self._sheet["what"] == "saveAs":
            self._sheet = {}
            made = self._choice.add(replace(self._preset(), name=name))
            self._player.equalizer_changed("presets")
            self._player.choosePreset(made.name)
        else:
            self._sheet = {}
            self._choice.rename(old, name)
            self._heard("presets", "preset", "genres")
            return
        self._refresh()

    @Slot()
    def cancelName(self) -> None:  # noqa: N802
        self._sheet = {}
        self._refresh()

    @Slot(bool)
    def answer(self, yes: bool) -> None:
        """Delete's question answered (R6.8)."""
        name = self._question.get("name", "")
        self._question = {}
        if yes and self._choice.delete(name):
            self._heard("presets", "preset", "genres")
        else:
            self._refresh()

    @Slot(object)
    def importFile(self, url: object) -> None:  # noqa: N802
        """Import…'s file chosen (R19.7): read on the panel's thread."""
        path = _path_of(url)
        if path:
            self._submit(lambda: self._imported.emit(path, read_preset_file(path)))

    @Slot(object)
    def exportFile(self, url: object) -> None:  # noqa: N802
        """Export…'s file chosen (R19.7): the preset as it plays written on the panel's thread, a
        graphic one as its ten bells; ".txt" added to a name without an extension."""
        path = _path_of(url)
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".txt"
        text = presets.write_apo(self._preset())
        self._submit(lambda: self._exported.emit(path, write_preset_file(path, text)))

    def export_name(self) -> str:
        return f"{self._name()}.txt"

    @Slot(str, object)
    def _on_imported(self, path: str, read: Imported | str) -> None:
        file = os.path.basename(path)
        if isinstance(read, str):
            log.warning("couldn't import %s: %s", path, read)
            self._message, self._details = f"Couldn't import {file}: {read}", []
        else:
            made = self._choice.add(read.preset)
            self._player.equalizer_changed("presets")
            self._player.choosePreset(made.name)
            self._message, self._details = imported_text(made.name, file, read)
            if read.skipped:
                log.info("imported %s, skipping %d lines", path, len(read.skipped))
        self._refresh()

    @Slot(str, str)
    def _on_exported(self, path: str, problem: str) -> None:
        file = os.path.basename(path)
        if problem:
            log.warning("couldn't export to %s: %s", path, problem)
            self._message = f"Couldn't export to {file}: {problem}"
        else:
            log.info("wrote %s: the equalizer's preset exported", path)
            self._message = f"Exported to {file}"
        self._details = []
        self._refresh()

    @Slot()
    def dismiss(self) -> None:
        """The message after an import or an export closed."""
        self._message, self._details = "", []
        self._refresh()

    def _submit(self, job: Callable[[], None]) -> None:
        if self._closed:
            return
        if self._executor is None:
            self._executor = self._make_executor()

        def run() -> None:
            try:
                job()
            except Exception:  # noqa: BLE001  (logged: the panel stays as it was)
                log.exception("the equalizer's file or genres couldn't be read or written")

        self._executor.submit(run)

    # ---------- the bands (R19.2) ----------

    def _bands(self) -> tuple[Band, ...]:
        return presets.bands_of(self._preset())

    def _set_bands(self, bands: Sequence[Band], selected: int | None = None) -> None:
        preset = self._preset()
        if preset.kind != "parametric" or not 1 <= len(bands) <= MAX_BANDS:
            return
        self._converting = None
        self._choice.set_bands(self._name(), preset.preamp, list(bands))
        if selected is not None:
            self._selected = selected
        self._heard()

    def _band(self, index: int) -> Band | None:
        bands = self._bands()
        return bands[index] if 0 <= index < len(bands) else None

    def _replace(self, index: int, band: Band) -> None:
        bands = list(self._bands())
        if 0 <= index < len(bands):
            bands[index] = band
            self._set_bands(bands, index)

    @Slot(int)
    def select(self, index: int) -> None:
        """A band's handle clicked, or reached by Tab (R19.2)."""
        if self._band(index) is not None and index != self._selected:
            self._selected = index
            self._refresh()

    @Slot(int, float, float)
    def dragBand(self, index: int, at: float, level: float) -> None:  # noqa: N802
        """A handle dragged to `at` across the graph (0 to 1, 20 Hz to 20 kHz by its logarithm)
        and `level` up it (−1 to 1, −12 to +12 dB): its frequency and gain (R19.2)."""
        band = self._band(index)
        if band is not None:
            freq = from_fraction(at, FREQS, True)
            self._replace(index, replace(band, freq=freq, gain=gain_for(band, level * SPAN)))

    @Slot(int, float)
    def wheelBand(self, index: int, notches: float) -> None:  # noqa: N802
        """The wheel over a handle: its Q (R19.2)."""
        band = self._band(index)
        if band is not None:
            self._replace(index, wheeled(band, notches))

    @Slot(int)
    def resetGain(self, index: int) -> None:  # noqa: N802
        """A handle double-clicked: its gain 0 dB (R19.2)."""
        band = self._band(index)
        if band is not None:
            self._replace(index, replace(band, gain=0.0))

    @Slot(float, float)
    def addBand(self, at: float, level: float) -> None:  # noqa: N802
        """The graph double-clicked where there's no handle: a bell there (R19.2), in its place
        by frequency, selected; none past the tenth."""
        bands = list(self._bands())
        freq = from_fraction(at, FREQS, True)
        self._insert(bands, Band("bell", freq, clamped(level * SPAN, GAINS), 1.0))

    @Slot()
    def addFreeBand(self) -> None:  # noqa: N802
        """Insert, from the keyboard: a bell at 0 dB in the widest gap between the bands."""
        bands = list(self._bands())
        self._insert(bands, Band("bell", free_place(bands), 0.0, 1.0))

    def _insert(self, bands: list[Band], band: Band) -> None:
        if len(bands) >= MAX_BANDS or self._preset().kind != "parametric":
            return
        at = sum(1 for b in bands if b.freq <= band.freq)
        bands.insert(at, band)
        self._set_bands(bands, at)

    @Slot(int)
    def removeBand(self, index: int) -> None:  # noqa: N802
        """Delete, or the delete button: the band gone; never the last one (R19.1)."""
        bands = list(self._bands())
        if 0 <= index < len(bands) and len(bands) > 1:
            del bands[index]
            self._set_bands(bands, min(index, len(bands) - 1))

    @Slot(int, str)
    def nudge(self, index: int, key: str) -> None:
        """A key on a handle (R19.2, R18.2): the arrows, Page Up and Down, Home (`nudged`),
        Delete and Insert."""
        if key == "delete":
            self.removeBand(index)
        elif key == "insert":
            self.addFreeBand()
        else:
            band = self._band(index)
            if band is not None:
                moved = nudged(band, key)
                if moved != band:
                    self._replace(index, moved)

    @Slot(str)
    def setType(self, kind: str) -> None:  # noqa: N802
        """The selected band's type (R19.1), from its segmented control."""
        band = self._band(self._selected)
        if band is not None and kind in TYPES and kind != band.type:
            self._replace(self._selected, replace(band, type=kind))

    def _value(self, field: str) -> float | None:
        if field == "preamp":
            return self._preset().preamp
        band = self._band(self._selected)
        if band is None or self._preset().kind != "parametric":
            return None
        return float({"freq": band.freq, "gain": band.gain, "q": band.q}[field])

    def _set_value(self, field: str, value: float) -> None:
        limits, _ = FIELDS[field]
        value = clamped(value, limits)
        if field == "preamp":
            self._set_preamp(value)
            return
        band = self._band(self._selected)
        if band is not None and not (field == "gain" and band.type in CUTS):
            moved = {"freq": replace(band, freq=value), "gain": replace(band, gain=value),
                     "q": replace(band, q=value)}[field]  # fmt: skip
            self._replace(self._selected, moved)

    def _set_preamp(self, value: float) -> None:
        preset = self._preset()
        self._converting = None
        if preset.kind == "graphic":
            self._choice.set_bands(self._name(), value, None, preset.gains)
        else:
            self._choice.set_bands(self._name(), value, list(preset.bands))
        self._heard()

    @Slot(str, str)
    def setField(self, field: str, text: str) -> None:  # noqa: N802
        """A value typed into a slider's field (R19.2): "freq", "gain", "q" of the selected band,
        or "preamp"; what isn't a number leaves it as it was, one out of range is brought in."""
        value = PARSERS[field](text) if field in PARSERS else None
        if value is not None and math.isfinite(value):
            self._set_value(field, value)
        else:
            self._refresh()  # the field shows its value again

    @Slot(str, float)
    def setFraction(self, field: str, at: float) -> None:  # noqa: N802
        """A slider dragged or clicked to `at` (0 to 1) along it."""
        if field in FIELDS:
            limits, logarithmic = FIELDS[field]
            self._set_value(field, from_fraction(at, limits, logarithmic))

    @Slot(str, int)
    def step(self, field: str, direction: int) -> None:
        """A slider's arrow keys (R18.2): a step up (1) or down (−1)."""
        value = self._value(field) if field in FIELDS else None
        if value is not None:
            self._set_value(field, stepped(value, field, direction))

    # ---------- the graphic sliders (N06) ----------

    def _set_slider(self, index: int, gain: float) -> None:
        preset = self._preset()
        if preset.kind != "graphic" or not 0 <= index < len(preset.gains):
            return
        gains = list(preset.gains)
        gains[index] = clamped(gain, GAINS)
        self._choice.set_bands(self._name(), preset.preamp, None, gains)
        self._heard()

    @Slot(int, float)
    def setSlider(self, index: int, at: float) -> None:  # noqa: N802
        """A graphic slider dragged to `at`, 0 (−12 dB) to 1 (+12 dB)."""
        self._set_slider(index, from_fraction(at, GAINS, False))

    @Slot(int, int)
    def stepSlider(self, index: int, direction: int) -> None:  # noqa: N802
        preset = self._preset()
        if preset.kind == "graphic" and 0 <= index < len(preset.gains):
            self._set_slider(index, preset.gains[index] + GAIN_STEP * direction)

    @Slot(int)
    def resetSlider(self, index: int) -> None:  # noqa: N802
        """A graphic slider double-clicked: back to 0 dB (R19.2)."""
        self._set_slider(index, 0.0)

    @Slot(int, str)
    def setSliderText(self, index: int, text: str) -> None:  # noqa: N802
        value = parse_db(text)
        if value is not None and math.isfinite(value):
            self._set_slider(index, value)
        else:
            self._refresh()

    # ---------- by genre (R19.4) ----------

    @Slot(bool)
    def setByGenre(self, on: bool) -> None:  # noqa: N802
        if on != self._choice.by_genre:
            self._choice.by_genre = on
            self._heard("by_genre")

    @Slot()
    def openGenres(self) -> None:  # noqa: N802
        """Genres…: the table, the library's genres read on the panel's thread to add from."""
        self._genres_open = True
        read = self._read
        self._submit(lambda: self._genres_read.emit(library_genres(read)))
        self._refresh()

    @Slot()
    def closeGenres(self) -> None:  # noqa: N802
        self._genres_open = False
        self._refresh()

    @Slot(object)
    def _on_genres(self, found: list[str]) -> None:
        self._library = list(found)
        self._refresh()

    @Slot(str)
    def addGenre(self, genre: str) -> None:  # noqa: N802
        """A genre added to the table (R19.4), playing the preset that plays now."""
        if self._choice.set_genre(genre, self._choice.chosen):
            self._heard("genres")

    @Slot(str, str)
    def setGenrePreset(self, genre: str, name: str) -> None:  # noqa: N802
        if self._choice.set_genre(genre, name):
            self._heard("genres")

    @Slot(str)
    def removeGenre(self, genre: str) -> None:  # noqa: N802
        if self._choice.remove_genre(genre):
            self._heard("genres")

    # ---------- the tour (A1.6) ----------

    def go(self, step: Mapping[str, Any]) -> None:
        """A tour's step: {"equalizer": "parametric"} opens it as N05 draws it (on, Choose by
        genre on, the song's genre's preset, its fourth band selected); "graphic" as N06 does (a
        custom graphic Car, chosen for the song). Nothing is kept, and the choice before is put
        back at a step without it."""
        wanted = step.get("equalizer")
        if wanted not in ("parametric", "graphic"):
            self.close()
            if self._before is not None:
                self._player.equalizer = self._before
                self._before = None
                self._heard()
            return
        if self._before is None:
            self._before = self._choice
            self._player.equalizer = replace(self._choice)
        choice = self._choice
        choice.on = choice.by_genre = True
        if wanted == "graphic":
            if presets.find(TOUR_CAR.name, choice.custom) is None:
                choice.custom = (*choice.custom, TOUR_CAR)
            choice.chosen = TOUR_CAR.name
            choice.for_song = (self._player.equalizer_ticket(), TOUR_CAR.name)
        self._selected = 3 if wanted == "parametric" else 0
        self._shown = self._name()
        self._heard()
        self.open()

    def set_genre_list(self, genre_list: Sequence[str]) -> None:
        """The Genre list (R9.6) changed in Settings (R13.3): the genre table offers it."""
        self._genre_list = tuple(genre_list)

    def shut(self) -> None:
        """For closing the window: a file being read or written is waited for; nothing starts
        after."""
        self._closed = True
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None

    # ---------- what QML reads ----------

    def _refresh(self) -> None:
        """Everything the panel shows, worked out again (while open)."""
        if not self._opened:
            if self._view.get("opened") is not False:
                self._view = {"opened": False}
                self.changed.emit()
            return
        self._view = self._worked_out()
        self.changed.emit()

    def _worked_out(self) -> dict[str, Any]:
        choice, pick = self._choice, self._pick()
        name = pick.preset
        preset = choice.preset(name)
        if name != self._shown:
            self._shown, self._selected = name, 0
            self._converting = None
        bands = presets.bands_of(preset)
        self._selected = min(self._selected, len(bands) - 1)
        label, tip = pill(pick)
        built_in = name in BUILT_IN_NAMES
        changed = choice.changed(name)
        headroom = float(self._player.property("headroom") or 0.0)
        view: dict[str, Any] = {
            "opened": True,
            "on": choice.on,
            "name": shown_name(name, changed),
            "pill": label,
            "pillTip": tip,
            "kind": preset.kind,
            "builtIn": built_in,
            "actions": actions(built_in, changed),
            "menuActions": MENU_ACTIONS,
            "presets": [
                {"name": n, "checked": n == name, "builtIn": n in BUILT_IN_NAMES}
                for n in choice.names()
            ],  # fmt: skip
            "preamp": {
                "text": db_text(preset.preamp),
                "at": fraction(preset.preamp, GAINS, False),
            },  # fmt: skip
            "clipping": clipping_text(headroom),
            "byGenre": choice.by_genre,
            "why": why_text(pick, str(self._player.property("title") or ""), choice.by_genre),
            "converting": close_text(self._converting[1]) if self._converting else "",
            "sheet": dict(self._sheet),
            "question": dict(self._question),
            "genresOpen": self._genres_open,
            "genres": [
                {"genre": g, "preset": p}
                for g, p in sorted(choice.table.items(), key=lambda gp: gp[0].casefold())
            ],  # fmt: skip
            "genreChoices": genre_choices(
                self._library, self._genre_list, choice.table, choice.key
            ),  # fmt: skip
            "message": self._message,
            "details": list(self._details),
            "exportName": self.export_name(),
        }
        if preset.kind == "parametric":
            view.update(self._parametric(bands))
        else:
            view.update(self._graphic(preset))
        return view

    def _parametric(self, bands: Sequence[Band]) -> dict[str, Any]:
        selected = bands[self._selected]
        handles = [
            {
                "number": i + 1,
                "at": fraction(b.freq, FREQS, True),
                "level": clamped(handle_db(b), GAINS) / SPAN,
                "selected": i == self._selected,
                "name": f"Band {i + 1}: {TYPE_NAMES[b.type]}, {freq_text(b.freq)}"
                + ("" if b.type in CUTS else f", {db_text(b.gain)}"),
            }
            for i, b in enumerate(bands)
        ]
        compare: list[float] = []
        if self._converting is not None:
            compare = parametric_curve(presets.bands_of(self._converting[0]))
        return {
            "handles": handles,
            "selected": self._selected,
            "canRemove": len(bands) > 1,
            "canAdd": len(bands) < MAX_BANDS,
            "band": {
                "number": self._selected + 1,
                "type": selected.type,
                "hasGain": selected.type not in CUTS,
                "freq": {
                    "text": freq_text(selected.freq),
                    "at": fraction(selected.freq, FREQS, True),
                },  # fmt: skip
                "gain": {
                    "text": db_text(selected.gain) if selected.type not in CUTS else "",
                    "at": fraction(selected.gain, GAINS, False),
                },  # fmt: skip
                "q": {"text": q_text(selected.q), "at": fraction(selected.q, QS, True)},
            },
            "types": [
                {"type": t, "name": TYPE_NAMES[t], "checked": t == selected.type} for t in TYPES
            ],  # fmt: skip
            "curve": parametric_curve(bands),
            "own": parametric_curve([selected]) if len(bands) > 1 else [],
            "compare": compare,
            "sliders": [],
        }

    def _graphic(self, preset: Preset) -> dict[str, Any]:
        return {
            "handles": [],
            "selected": 0,
            "canRemove": False,
            "canAdd": False,
            "band": {},
            "types": [],
            "curve": graphic_curve(preset.gains),
            "own": [],
            "compare": [],
            "sliders": [
                {
                    "label": label,
                    "text": signed(g),
                    "at": fraction(g, GAINS, False),
                    "name": f"{label} Hz: {db_text(g)}",
                }
                for label, g in zip(GRAPHIC_LABELS, preset.gains, strict=True)
            ],  # fmt: skip
        }

    opened = QtProperty(bool, _getter("opened", False), notify=changed)
    on = QtProperty(bool, _getter("on", False), notify=changed)
    name = QtProperty(str, _getter("name", ""), notify=changed)  # Bass boost (changed)
    pill = QtProperty(str, _getter("pill", ""), notify=changed)  # Genre, Song
    pillTip = QtProperty(str, _getter("pillTip", ""), notify=changed)  # Classical, chosen by genre
    kind = QtProperty(str, _getter("kind", "parametric"), notify=changed)
    builtIn = QtProperty(bool, _getter("builtIn", True), notify=changed)
    actions = QtProperty(list, _getter("actions", []), notify=changed)  # [{id, label}]
    menuActions = QtProperty(list, _getter("menuActions", []), notify=changed)
    presets = QtProperty(
        list, _getter("presets", []), notify=changed
    )  # the picker's menu: [{name, checked, builtIn}]
    preamp = QtProperty(dict, _getter("preamp", {}), notify=changed)  # {text, at}
    clipping = QtProperty(
        str, _getter("clipping", ""), notify=changed
    )  # −2.7 dB more, to keep from clipping
    byGenre = QtProperty(bool, _getter("byGenre", False), notify=changed)
    why = QtProperty(str, _getter("why", ""), notify=changed)
    converting = QtProperty(
        str, _getter("converting", ""), notify=changed
    )  # Ten sliders come within 1.5 dB of this curve
    sheet = QtProperty(
        dict, _getter("sheet", {}), notify=changed
    )  # Save as new… or Rename…: {what, title, label, name, problem}
    question = QtProperty(
        dict, _getter("question", {}), notify=changed
    )  # Delete's: {title, detail, yes}
    genresOpen = QtProperty(bool, _getter("genresOpen", False), notify=changed)
    genres = QtProperty(list, _getter("genres", []), notify=changed)  # [{genre, preset}]
    genreChoices = QtProperty(list, _getter("genreChoices", []), notify=changed)
    message = QtProperty(str, _getter("message", ""), notify=changed)
    details = QtProperty(list, _getter("details", []), notify=changed)
    exportName = QtProperty(str, _getter("exportName", ""), notify=changed)
    handles = QtProperty(
        list, _getter("handles", []), notify=changed
    )  # [{number, at, level, selected, name}]
    selected = QtProperty(int, _getter("selected", 0), notify=changed)
    canRemove = QtProperty(bool, _getter("canRemove", False), notify=changed)
    canAdd = QtProperty(bool, _getter("canAdd", False), notify=changed)
    band = QtProperty(
        dict, _getter("band", {}), notify=changed
    )  # {number, type, hasGain, freq, gain, q: {text, at}}
    types = QtProperty(list, _getter("types", []), notify=changed)  # [{type, name, checked}]
    curve = QtProperty(
        list, _getter("curve", []), notify=changed
    )  # dB across the graph, or across the sliders
    own = QtProperty(list, _getter("own", []), notify=changed)  # the selected band's own
    compare = QtProperty(
        list, _getter("compare", []), notify=changed
    )  # the ten sliders' while R19.6 asks
    sliders = QtProperty(list, _getter("sliders", []), notify=changed)  # [{label, text, at, name}]
    gridDb = QtProperty(list, lambda self: GRID_DB_ROWS, constant=True)  # the graph's dB
    gridFreqs = QtProperty(list, lambda self: GRID_FREQ_ROWS, constant=True)  # and Hz
