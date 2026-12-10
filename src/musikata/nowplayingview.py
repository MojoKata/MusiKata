"""Now Playing (R11.4), as QML sees it: whether it is open (`open`, `close`, `toggle`: the bar's
Now Playing button, its cover, ‹ Library and Esc, R11.4.4), the visualization chosen in its picker
and kept (R11.4.5), and what it says of the song playing: "Now playing · Track 4 of 10", the album
line, the chips of its format, bit depth and sample rate, bit rate and ReplayGain (R11.4.1), the
format N03 shows under its cover (R11.4.3), and the waveform's minute marks. The queue both
Waveform and the picker cleared show is the Player bridge's `queueList` (#161).

The picker (R11.4.5) lists its seven choices by name in alphabetical order (`MODES`), the current
one checked; a choice clicked is shown and kept (`choose`), and the checked one clicked, or the
picker's ×, clears it (`clear`): cleared, it says "Visualization" with no icon and no ×, and Now
Playing shows the song and the queue (R11.4.3), kept as "none", the value No visualization was
kept as before #172, so a file reads the same both ways.

Now Playing is drawn over everything above the now-playing bar, the sidebar and the header
included; the view it was opened from stays as it was underneath, so closing it goes back there.
The song's words are read from the index by its id when the song shown changes, a row and its
genres; the queue is the Player bridge's (bridges.py). What every text says is decided here
(docs/process/coding.md: QML only lays out and binds).

The choice of visualization is kept in the shared settings' `appearance` (A2.10): it belongs to
this computer and this person, as Appearance does (R13.9), not to the root; so are the 3D
analyzer's bands and speed, set from its gear (R11.3.1), and what its gear and its labels say is
decided here too. The radial analyzers (R11.5) draw the same bands; their gear says and sets only
those, as they have no speed (`gear_text`), and the ring each draws is `radialKind`; Cymatic's
(R11.6.3) says only its sand, and sets the sand and Cycle pattern (R11.6.5), whose figures take
turns at Settings' Cymatic cycle (`cycleSeconds`), the mini player's Radial cymatic's too. The
Lyrics switch (R17.3) is lyrics.py's; the Equalizer button (R19.2) opens equalizer.py's panel.

With 3D analyzer, a radial analyzer or Cymatic (R11.4.2, R11.5, R11.6), its controls rest as a
video player's do (musikata.resting, as the mini player's Cover and Analyzer): the top row, the
song's card, the gear and the octaves' labels fade out, and the now-playing bar slides away, 2
seconds after the mouse stops, leaving the visualization; a mouse move over the window or a key
press shows them again, and the song's change for a moment, while the window is active; a control
under the pointer or tabbed to, or an open menu, keeps them; the pointer leaving the window or
another window becoming active rests them at once. Waveform and the picker cleared keep them shown
(`rests`)."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QWindow

from musikata_core.analysis.landscape import SECONDS
from musikata_core.settings import (
    ANALYZER_BANDS,
    ANALYZER_SPEEDS,
    CLEARED,
    CYMATIC_CYCLES,
    CYMATIC_SANDS,
    RADIALS,
    VISUALIZATIONS,
)

from .models import KINDS, LOSSLESS, artist_text, cover_url, time_text
from .resting import Rest

# each choice of the picker (R11.4.5), in its order, its names' alphabetical order: its setting,
# its name and its icon (Icons.js)
MODES = {"analyzer": ("3D analyzer", "cube"), "cymatic": ("Cymatic", "cymatic"),
         "radial_breath": ("Radial breath", "radialBreath"),
         "radial_ripple": ("Radial ripple", "radialRipple"),
         "radial_scope": ("Radial scope", "radialScope"),
         "radial_wave": ("Radial wave", "radialWave"),
         "waveform": ("Waveform", "wave")}  # fmt: skip
assert [name for name, _ in MODES.values()] == sorted(name for name, _ in MODES.values())
assert set(MODES) | {CLEARED} == set(VISUALIZATIONS)
UNCHOSEN = "Visualization"  # what the picker says cleared (R11.4.5)
# the visualizations that fill the view, and rest (R11.4.2)
FILLING = ("analyzer", *RADIALS, "cymatic")
SAND_NAMES = {"fine": "Fine", "medium": "Medium", "coarse": "Coarse"}  # Cymatic's sand (R11.6.3)
assert tuple(SAND_NAMES) == CYMATIC_SANDS
# Cymatic's gear's check item under the sand (R11.6.5): its label, and its tooltip
CYCLE = ("Cycle pattern", "Cycle the patterns instead of follow the music")
CYCLE_SECONDS = 15  # R11.6.5: the seconds each figure holds, by default
MARKS_AT_MOST = 12  # the waveform's minute marks, at most: longer songs mark every few minutes
NOTHING = "Nothing is playing. Play a song, or press play on what's queued."
MINUS = "−"  # the minus the mockups set before a negative gain


def kicker_text(track: int | None, total: int | None) -> str:
    """The line over the title (N01): Now playing · Track 4 of 10; the track alone without its
    total; Now playing without either."""
    if not track:
        return "Now playing"
    return f"Now playing · Track {track} of {total}" if total else f"Now playing · Track {track}"


def album_line(album: str, year: int | None, genres: list[str]) -> str:
    """The line under the artist: Glass Harbor · 2019 · Electronic, each part when known."""
    return " · ".join(p for p in (album, str(year) if year else "", ", ".join(genres)) if p)


def rate_text(bits: int | None, rate: int | None) -> str:
    """The bit depth and sample rate: 16-bit / 44.1 kHz; the rate alone for a lossy song."""
    hz = f"{rate / 1000:g} kHz" if rate else ""
    if bits and hz:
        return f"{bits}-bit / {hz}"
    return f"{bits}-bit" if bits else hz


def bitrate_text(bitrate: int | None) -> str:
    """The bit rate: 912 kbps; "" when unknown."""
    kbps = round((bitrate or 0) / 1000)
    return f"{kbps} kbps" if kbps else ""


def gain_shown(mode: str, track_gain: float | None, album_gain: float | None) -> float | None:
    """The ReplayGain the song's chip shows (R7.5's mode): the album's with Album (the track's
    when it has none), the track's with Track, none when Off or untagged."""
    if mode == "album":
        return album_gain if album_gain is not None else track_gain
    return track_gain if mode == "track" else None


def gain_text(gain: float | None) -> str:
    """The ReplayGain chip: ReplayGain −6.2 dB; "" for none."""
    if gain is None:
        return ""
    sign = MINUS if gain < 0 else "+" if gain > 0 else ""
    return f"ReplayGain {sign}{abs(gain):.1f} dB"


def chips_of(
    kind: str | None, bits: int | None, rate: int | None, bitrate: int | None, gain: float | None
) -> list[str]:
    """The chips under the rating (N01): the format, bit depth and sample rate, bit rate and
    ReplayGain, each when known."""
    lossless = kind in LOSSLESS
    parts = [
        KINDS.get(kind or "", kind or ""),
        rate_text(bits if lossless else None, rate),
        bitrate_text(bitrate),
        gain_text(gain),
    ]
    return [p for p in parts if p]


def format_line(kind: str | None, bits: int | None, rate: int | None, bitrate: int | None) -> str:
    """The format N03 shows under its cover: FLAC 16-bit / 44.1 kHz; MP3 320 kbps."""
    name = KINDS.get(kind or "", kind or "")
    detail = rate_text(bits, rate) if kind in LOSSLESS else bitrate_text(bitrate)
    return " ".join(p for p in (name, detail) if p)


def speed_text(seconds: float) -> str:
    """The analyzer's speed (R11.3.1) as its gear says it: 1× for the SECONDS N02 holds, 2× for
    half of them, 0.5× for twice as many."""
    return f"{round(SECONDS / seconds, 2):g}×"


def analyzer_text(bands: int, seconds: float) -> str:
    """What the analyzer's gear says (N02): Bands: 96 · Speed: 1×."""
    return f"Bands: {bands} · Speed: {speed_text(seconds)}"


def gear_text(mode: str, bands: int, seconds: float, sand: str = "medium") -> str:
    """What the gear says with `mode`: the 3D analyzer's bands and speed; a radial analyzer's
    bands alone, as it has no speed (R11.5.3): Bands: 96; Cymatic's sand alone (R11.6.3): Sand:
    Medium."""
    if mode == "cymatic":
        return f"Sand: {SAND_NAMES.get(sand, SAND_NAMES['medium'])}"
    return f"Bands: {bands}" if mode in RADIALS else analyzer_text(bands, seconds)


def picked(current: str, clicked: str) -> str:
    """What the picker shows after `clicked` is clicked in its menu with `current` shown (R11.4.5):
    the choice clicked, or cleared when it was the one checked already."""
    return CLEARED if clicked == current else clicked


def radial_kind(mode: str) -> str:
    """The ring a radial analyzer draws (R11.5.2: breath, wave, scope or ripple); "" for
    another visualization."""
    return mode.removeprefix("radial_") if mode in RADIALS else ""


def rests(opened: bool, mode: str) -> bool:
    """Whether Now Playing's controls rest (R11.4.2): open, with 3D analyzer, a radial analyzer or
    Cymatic; with Waveform and the picker cleared they stay shown."""
    return opened and mode in FILLING


def minute_marks(length: float) -> list[dict[str, Any]]:
    """The waveform's marks (N01): one a minute from the start, each its place (0 to 1) and its
    time; every few minutes when a minute each would be more than MARKS_AT_MOST."""
    if length <= 0:
        return []
    step = 60
    while length / step >= MARKS_AT_MOST:
        step *= 5 if step == 60 else 2
    count = int(length // step) + 1
    return [{"at": i * step / length, "text": time_text(i * step)} for i in range(count)]


def details_of(c: sqlite3.Connection, song: int, mode: str) -> dict[str, Any]:
    """What Now Playing says of the song with id `song` (R11.4.1, R11.4.3), under ReplayGain's
    `mode` (R7.5); {} when the index no longer has it."""
    row = c.execute(
        "SELECT song.title, song.artist, song.album, song.year, song.track, song.tracktotal,"
        " song.kind, song.bits, song.sample_rate, song.bitrate, song.rg_track_gain,"
        " song.rg_album_gain, album.thumb, song.path"
        " FROM song LEFT JOIN album ON album.id = song.album_id WHERE song.id = ?",
        (song,),
    ).fetchone()
    if row is None:
        return {}
    title, artist, album, year, track, total, kind, bits, rate, bitrate, tg, ag, thumb, path = row
    genres = [g for (g,) in c.execute(
        "SELECT genre FROM song_genre WHERE song_id = ? ORDER BY position", (song,)
    )]  # fmt: skip
    gain = gain_shown(mode, tg, ag)
    return {
        "kicker": kicker_text(track, total),
        "title": title or path.rpartition("/")[2],
        "artist": artist_text(artist),
        "line": album_line(album or "", year, genres),
        "chips": chips_of(kind, bits, rate, bitrate, gain),
        "format": format_line(kind, bits, rate, bitrate),
        "cover": cover_url(thumb),
    }


class NowPlayingView(QObject):
    """Now Playing over the window (R11.4): open or not, its visualization, and the words of the
    song `player` (the Player bridge) shows, read through `read` with ReplayGain's `replaygain`
    mode (R7.5). `visualization` is the one kept (settings.Appearance), with the analyzer's `bands`
    and `seconds` (R11.3.1) and Cymatic's `sand` (R11.6.3), its `cycle` and the seconds each figure
    holds while it cycles, `every` (R11.6.5); `keep` keeps a new one, given as the
    appearance group's fields (Player.remember_appearance: on its thread). `controls` is whether
    its controls show, `fade`
    their fade in and out, at Reduce motion's `motion` (R18.5); `rest` is what rests them, on
    `clock`."""

    changed = Signal()  # open, the visualization
    # its controls shown or at rest, and their fade: apart from `changed`, so that a control
    # taking the focus as it opens (the cleared picker's queue) doesn't say `opened` changed in the
    # middle of QML's binding on it (a binding loop)
    restChanged = Signal()
    songChanged = Signal()  # the song's words, its chips, the minute marks
    analyzerChanged = Signal()  # the analyzer's bands or speed, or what its gear says
    pickerRequested = Signal(bool)  # the tour opens the picker's menu (N02, N13), or closes it

    def __init__(
        self,
        player: QObject,
        read: Callable[[], sqlite3.Connection] | None,
        replaygain: str = "album",
        visualization: str = "waveform",
        keep: Callable[..., object] | None = None,
        bands: int = 96,
        seconds: float = SECONDS,
        sand: str = "medium",
        cycle: bool = False,
        every: int = CYCLE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        motion: str = "system",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._player, self._read, self._replaygain, self._keep = player, read, replaygain, keep
        self._mode = visualization if visualization in VISUALIZATIONS else VISUALIZATIONS[0]
        self._bands = bands if bands in ANALYZER_BANDS else 96
        self._seconds = seconds if seconds > 0 else SECONDS
        self._sand = sand if sand in CYMATIC_SANDS else "medium"
        self._cycle = cycle is True
        self._every = every if every in CYMATIC_CYCLES else CYCLE_SECONDS
        self._opened = False
        self._song: int | None = None
        self._details: dict[str, Any] = {}
        self._marks: list[dict[str, Any]] = []
        self._length = 0.0
        self.rest = Rest(clock, motion, listening=self._rests, parent=self)
        self.rest.changed.connect(self.restChanged)
        player.changed.connect(self._song_changed)  # type: ignore[attr-defined]

    # ---------- open and closed (R11.4, R11.4.4) ----------

    @Slot()
    def open(self) -> None:
        if not self._opened:
            self._opened = True
            self._song_changed()
            self._stir_as_it_rests()
            self.changed.emit()
            self.restChanged.emit()  # whether they rest at all

    @Slot()
    def close(self) -> None:
        """‹ Library, Esc or the button again: back to the view it was opened from, which stayed
        as it was underneath."""
        if self._opened:
            self._opened = False
            self.changed.emit()
            self.restChanged.emit()

    @Slot()
    def toggle(self) -> None:
        """The bar's Now Playing button: opens it, or closes it again."""
        if self._opened:
            self.close()
        else:
            self.open()

    # ---------- the picker (R11.4.5) ----------

    @Slot(str)
    def choose(self, mode: str) -> None:
        """A choice clicked in the picker's menu (R11.4.5): shown and kept, or the picker cleared
        when it was the one checked."""
        if mode in MODES:
            self.setMode(picked(self._mode, mode))

    @Slot()
    def clear(self) -> None:
        """The picker's ×: cleared, Now Playing showing the song and the queue (R11.4.5)."""
        self.setMode(CLEARED)

    @Slot(str)
    def setMode(self, mode: str) -> None:  # noqa: N802
        """A visualization, or the picker cleared ("none"): shown, and kept (R11.4.5)."""
        if mode in VISUALIZATIONS and mode != self._mode:
            self._mode = mode
            self._stir_as_it_rests()
            self.changed.emit()
            self.restChanged.emit()
            self.analyzerChanged.emit()  # the gear says the bands alone, or the speed too
            if self._keep is not None:
                self._keep(visualization=mode)

    # ---------- the analyzer's gear (R11.3.1) ----------

    @Slot(int)
    def setBands(self, bands: int) -> None:  # noqa: N802
        """A band count chosen from the gear: shown, and kept."""
        if bands in ANALYZER_BANDS and bands != self._bands:
            self._bands = bands
            self.analyzerChanged.emit()
            if self._keep is not None:
                self._keep(analyzer_bands=bands)

    @Slot(float)
    def setSeconds(self, seconds: float) -> None:  # noqa: N802
        """A speed chosen from the gear, as the seconds it holds: shown, and kept."""
        if seconds in ANALYZER_SPEEDS and seconds != self._seconds:
            self._seconds = seconds
            self.analyzerChanged.emit()
            if self._keep is not None:
                self._keep(analyzer_seconds=seconds)

    @Slot(str)
    def setSand(self, sand: str) -> None:  # noqa: N802
        """Cymatic's sand chosen from its gear (R11.6.3): shown, and kept."""
        if sand in CYMATIC_SANDS and sand != self._sand:
            self._sand = sand
            self.analyzerChanged.emit()
            if self._keep is not None:
                self._keep(cymatic_sand=sand)

    @Slot(bool)
    def setCycle(self, on: bool) -> None:  # noqa: N802
        """Cycle pattern checked or unchecked, on Cymatic's gear or in Settings (R11.6.5): shown,
        and kept."""
        if isinstance(on, bool) and on != self._cycle:
            self._cycle = on
            self.analyzerChanged.emit()
            if self._keep is not None:
                self._keep(cymatic_cycle=on)

    @Slot()
    def toggleCycle(self) -> None:  # noqa: N802
        """The gear's Cycle pattern clicked: checked if it wasn't, unchecked if it was."""
        self.setCycle(not self._cycle)

    def set_cycle_seconds(self, every: int) -> None:
        """Settings' Cymatic cycle (R13.8, R11.6.5): the seconds each figure holds while it cycles,
        in Now Playing and the mini player at once, and kept."""
        if every in CYMATIC_CYCLES and not isinstance(every, bool) and every != self._every:
            self._every = int(every)
            self.analyzerChanged.emit()
            if self._keep is not None:
                self._keep(cymatic_cycle_seconds=self._every)

    # ---------- its rest (R11.4.2) ----------

    def _rests(self) -> bool:
        return rests(self._opened, self._mode)

    def _stir_as_it_rests(self) -> None:
        """Its controls shown as they begin to rest, then at rest 2 seconds on."""
        if self._rests():
            self.rest.stir()

    def watch(self, window: QWindow) -> None:
        """MusiKata's window, whose mouse moves and key presses show its controls."""
        self.rest.watch(window)

    def unwatch(self) -> None:
        """The window going: let go of."""
        self.rest.unwatch()

    @Slot(bool)
    def hold(self, on: bool) -> None:
        """A control under the pointer or given the focus by Tab, or a panel open over it (`on`),
        or no longer: its controls stay (`Rest.hold`)."""
        self.rest.hold(on)

    @Slot(bool)
    def menuHold(self, on: bool) -> None:  # noqa: N802
        """A menu of its own open (`on`), or closed: its controls stay (`Rest.menu`)."""
        self.rest.menu(on)

    def set_motion(self, motion: str) -> None:
        """Reduce motion changed in Settings (R13.8, R18.5): its fades at once or not."""
        self.rest.set_motion(motion)

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"nowPlaying": "none"} opens Now Playing with that visualization
        (not kept: the tour keeps nothing), its controls shown, or with "nowRest" at rest, and
        still, and with "nowPicker" the picker's menu open (N02, N13); closed otherwise."""
        mode = step.get("nowPlaying")
        if mode in VISUALIZATIONS:
            keep, self._keep = self._keep, None
            self.setMode(mode)
            self._keep = keep
            self.open()
            self.rest.still(not step.get("nowRest"))
        else:
            self.close()
        self.pickerRequested.emit(bool(step.get("nowPicker")) and self._opened)

    # ---------- the song ----------

    def set_replaygain(self, mode: str) -> None:
        """ReplayGain's mode changed in Settings (R7.5, R13.7): the chip says the gain it plays at
        from now on."""
        self._replaygain = mode
        self._song_changed()

    def _song_changed(self) -> None:
        """The song shown, or its words, changed: read again while open (closed, when opened)."""
        if not self._opened:
            return
        song = getattr(self._player, "song_id", lambda: None)()
        length = float(self._player.property("length") or 0.0)
        details: dict[str, Any] = {}
        if song is not None and self._read is not None:
            details = details_of(self._read(), song, self._replaygain)
        if length != self._length:
            self._marks = minute_marks(length)
        if song != self._song and self._song is not None:
            self.rest.stir()  # the new song's card shown for a moment (R11.4.2)
        self._song, self._details, self._length = song, details, length
        self.songChanged.emit()

    # ---------- what QML reads ----------

    def _get_opened(self) -> bool:
        return self._opened

    def _get_mode(self) -> str:
        return self._mode

    def _get_sand_choices(self) -> list[dict[str, Any]]:
        return [
            {"value": s, "text": name, "checked": s == self._sand} for s, name in SAND_NAMES.items()
        ]

    def _get_cycle_choice(self) -> dict[str, Any]:
        return {"text": CYCLE[0], "tip": CYCLE[1], "checked": self._cycle}

    def _get_modes(self) -> list[dict[str, Any]]:
        return [
            {"mode": m, "name": name, "icon": icon, "checked": m == self._mode}
            for m, (name, icon) in MODES.items()
        ]

    def _get_mode_name(self) -> str:
        return MODES[self._mode][0] if self._mode in MODES else UNCHOSEN

    def _get_mode_icon(self) -> str:
        return MODES[self._mode][1] if self._mode in MODES else ""

    def _get_picker_name(self) -> str:
        """The picker's name for a screen reader: Visualization: Cymatic; Visualization, cleared."""
        return f"{UNCHOSEN}: {MODES[self._mode][0]}" if self._mode in MODES else UNCHOSEN

    def _get_band_choices(self) -> list[dict[str, Any]]:
        return [
            {"value": n, "text": f"{n} bands", "checked": n == self._bands} for n in ANALYZER_BANDS
        ]

    def _get_speed_choices(self) -> list[dict[str, Any]]:
        return [
            {"value": s, "text": f"{speed_text(s)} · {s:g} s", "checked": s == self._seconds}
            for s in ANALYZER_SPEEDS
        ]

    def _get_details(self) -> dict[str, Any]:
        return self._details

    def _get_marks(self) -> list[dict[str, Any]]:
        return self._marks

    def _get_empty_text(self) -> str:
        return "" if self._details or self._player.property("path") else NOTHING

    opened = QtProperty(bool, _get_opened, notify=changed)
    mode = QtProperty(str, _get_mode, notify=changed)  # waveform, analyzer, cymatic, none
    cleared = QtProperty(bool, lambda self: self._mode == CLEARED, notify=changed)  # R11.4.5
    cymatic = QtProperty(bool, lambda self: self._mode == "cymatic", notify=changed)  # R11.6
    # the 3D analyzer or a radial one: it fills the view under the song's card and the gear
    fills = QtProperty(bool, lambda self: self._mode in FILLING, notify=changed)
    radialKind = QtProperty(str, lambda self: radial_kind(self._mode), notify=changed)  # wave
    modes = QtProperty(list, _get_modes, notify=changed)  # the picker's menu
    modeName = QtProperty(str, _get_mode_name, notify=changed)  # Waveform
    modeIcon = QtProperty(str, _get_mode_icon, notify=changed)  # wave; "" cleared
    pickerName = QtProperty(str, _get_picker_name, notify=changed)
    details = QtProperty(dict, _get_details, notify=songChanged)
    marks = QtProperty(list, _get_marks, notify=songChanged)  # [{at: 0.23, text: "1:00"}]
    emptyText = QtProperty(str, _get_empty_text, notify=songChanged)
    controls = QtProperty(  # its controls shown, or at rest (R11.4.2)
        bool, lambda self: not self._rests() or self.rest.shown, notify=restChanged
    )
    fade = QtProperty(list, lambda self: self.rest.fade, notify=restChanged)  # in, out
    analyzerBands = QtProperty(int, lambda self: self._bands, notify=analyzerChanged)
    analyzerSeconds = QtProperty(float, lambda self: self._seconds, notify=analyzerChanged)
    analyzerText = QtProperty(
        str, lambda self: analyzer_text(self._bands, self._seconds), notify=analyzerChanged
    )  # Bands: 96 · Speed: 1×
    gearText = QtProperty(
        str,
        lambda self: gear_text(self._mode, self._bands, self._seconds, self._sand),
        notify=analyzerChanged,
    )  # the analyzer's, a radial one's (Bands: 96) or Cymatic's (Sand: Medium)
    sand = QtProperty(str, lambda self: self._sand, notify=analyzerChanged)  # Cymatic's (R11.6.3)
    sandChoices = QtProperty(list, _get_sand_choices, notify=analyzerChanged)
    cycle = QtProperty(bool, lambda self: self._cycle, notify=analyzerChanged)  # R11.6.5
    cycleChoice = QtProperty(dict, _get_cycle_choice, notify=analyzerChanged)  # the gear's item
    cycleSeconds = QtProperty(int, lambda self: self._every, notify=analyzerChanged)  # R13.8
    bandChoices = QtProperty(list, _get_band_choices, notify=analyzerChanged)  # the gear's menu
    speedChoices = QtProperty(list, _get_speed_choices, notify=analyzerChanged)
