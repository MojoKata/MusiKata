"""The sleep timer in the running app (R7.10), as QML sees it: its choices in ⋮ › Sleep timer
(R6.6), the mini player's menu (R15.4) and the menu of the bar's moon (R6.5), the one running
checked; the moon's time left and its tooltip; Custom…'s sheet over the window, asking for minutes;
and the end.

The countdown and the fade's curve are musikata_core.audio.sleep's, on the clock it is given; this
is the glue. The Player bridge owns it (`Player.sleep_timer`, QML's `player.sleepTimer`) and is told
what it decides:

- **The fade** is a gain the Player multiplies into what it tells the engine, after the volume
  (`Player.fade`): the volume shown, and kept by the system's media controls, never moves, and is
  back exactly as it was at the end, as it was never changed. A volume the user moves while it
  fades is theirs: the fade goes on over it, and it is what plays after.
- **A number of minutes** runs on the clock whatever playback does: a pause, a seek, a skip, the
  queue playing out change nothing. A pause while it fades leaves it fading on the clock, heard
  again on play; at its end, a song playing pauses, and one paused or none stays as it is.
- **End of this song or this album** runs to a place in what plays, which follows the song
  playing: a skip, a song chosen in Up next or a seek moves the end with it, and a pause holds the
  time left and the fade where they are. The album's end is that of the run of the songs in the
  queue, from the one playing, on its album (`sleep.album_run`), so a shuffled queue's album may
  end with its song; a song on no album is an album of its own, and the queue's end, or repeat
  One's next play of the song, comes first when it is sooner. The Player is told nothing follows
  the album's last song (`ends_with_song`), so the stream ends there with no gap to cut, and it
  cues the next song paused at its start (`Player.slept`).

It is never saved (R7.10): nothing here reaches a settings file, and closing cancels it.

What each text says is decided here (docs/process/coding.md: QML only lays out and binds)."""

from __future__ import annotations

import logging
import math
import sqlite3
import weakref
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from musikata_core.audio import sleep
from musikata_core.audio.queue import ONE
from musikata_core.clock import Clock

from .models import time_text

if TYPE_CHECKING:
    from .bridges import Player

log = logging.getLogger(__name__)

CUSTOM = "custom"
OFF = "off"
CUSTOM_FIRST = 90  # what Custom… offers before any minutes were typed into it
# the menu's choices in R7.10's order: a key, and what it says
CHOICES: list[tuple[str, str]] = [
    *((str(m), f"{m} minutes") for m in sleep.MINUTES),
    (CUSTOM, "Custom…"),
    (sleep.SONG, "End of this song"),
    (sleep.ALBUM, "End of this album"),
    (OFF, "Off"),
]
RANGE = f"Whole minutes, from {sleep.LEAST} to {sleep.MOST}"  # Custom…'s problem
WORDS = {sleep.SONG: "Song", sleep.ALBUM: "Album"}  # the moon's word when the time isn't known
CHUNK = 64  # songs to come read at a time while looking for the album's end


def key_of(choice: sleep.Choice | None) -> str:
    """The menu's key of the choice running: its minutes, `custom`, `song` or `album`; `off`."""
    if choice is None:
        return OFF
    if choice.kind == sleep.TIMED:
        return CUSTOM if choice.custom else str(choice.minutes)
    return choice.kind


def choice_of(key: str) -> sleep.Choice | None:
    """The choice a menu's key starts: 15 to 60 minutes, the end of this song or album; None for
    `off`, `custom` (which asks first) and keys it doesn't know."""
    if key in (sleep.SONG, sleep.ALBUM):
        return sleep.Choice(key)
    if key.isdigit() and int(key) in sleep.MINUTES:
        return sleep.Choice(sleep.TIMED, int(key))
    return None


def menu(choice: sleep.Choice | None) -> list[dict[str, Any]]:
    """The menu's choices, each its key, what it says and whether it is the one running (Off when
    none runs)."""
    running = key_of(choice)
    return [{"key": k, "text": t, "checked": k == running} for k, t in CHOICES]


def left_text(choice: sleep.Choice | None, left: float | None) -> str:
    """What the moon says (N03, M02): the time left, counted down in whole seconds (23:40); for an
    end whose time isn't known, its one word (Song, Album); "" when none runs."""
    if choice is None:
        return ""
    if left is None:
        return WORDS.get(choice.kind, "")
    return time_text(math.ceil(left))


def tip_text(choice: sleep.Choice | None, shown: str) -> str:
    """The moon's tooltip, the detail its time leaves out: when playback pauses."""
    if choice is None:
        return ""
    if choice.kind == sleep.TIMED:
        return f"Playback pauses in {shown}"
    end = "this song" if choice.kind == sleep.SONG else "this album"
    timed = "" if shown in WORDS.values() else f", in {shown}"
    return f"Playback pauses at the end of {end}{timed}"


def read_albums(
    c: sqlite3.Connection, songs: Sequence[int]
) -> dict[int, tuple[int | None, float | None]]:
    """Each song's album id (None: on none) and length (None: not known), by id; a song gone from
    the index is left out."""
    if not songs:
        return {}
    marks = ", ".join("?" * len(songs))
    rows = c.execute(f"SELECT id, album_id, length FROM song WHERE id IN ({marks})", list(songs))
    return {song: (album, length) for song, album, length in rows}


class SleepTimer(QObject):
    """R7.10's sleep timer over `player` (the Player bridge, which owns it), reading the songs'
    albums and lengths through `read`, on `clock`."""

    changed = Signal()  # running, the time left and the tooltip
    choicesChanged = Signal()  # the choice running: the menus' check
    sheetChanged = Signal()  # Custom…'s sheet opened, typed into, closed
    menuRequested = Signal()  # the tour opens the moon's menu (N09)

    def __init__(
        self,
        player: Player,
        read: Callable[[], sqlite3.Connection] | None,
        clock: Clock,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        # not held: the Player holds this, and a cycle would keep a closed window's Player until a
        # collection (A1.3, docs/process/coding.md)
        self._owner = weakref.ref(player)
        self._read = read
        self._timer = sleep.SleepTimer(clock)
        self._after: list[float | None] = []  # the lengths of the songs its end runs through
        self._shown = ""
        self._custom = CUSTOM_FIRST
        self._sheet: dict[str, str] = {}
        self._held = False  # the tour's: shown at its time, never counting down
        self._tick = QTimer(self)
        self._tick.setSingleShot(True)
        self._tick.timeout.connect(self.look)
        player.positionChanged.connect(self._moved)
        player.changed.connect(self._song_changed)
        player.queueChanged.connect(self._song_changed)
        player.slept.connect(self._slept)

    @property
    def _player(self) -> Player:
        player = self._owner()
        assert player is not None  # it outlives this, its child
        return player

    # ---------- what QML asks ----------

    @Slot(str)
    def choose(self, key: str) -> None:
        """A choice of the menus: its timer runs from now in place of the one running (the same one
        again starts over); Off cancels it; Custom… asks for the minutes first."""
        if key == OFF:
            self.cancel()
        elif key == CUSTOM:
            self._sheet = {"text": str(self._custom), "problem": ""}
            self.sheetChanged.emit()
        else:
            choice = choice_of(key)
            if choice is not None:
                self._start(choice)

    @Slot(str)
    def setCustomText(self, text: str) -> None:  # noqa: N802
        """Custom…'s minutes, as typed."""
        if self._sheet:
            self._sheet = {"text": text, "problem": ""}
            self.sheetChanged.emit()

    @Slot()
    def submitCustom(self) -> None:  # noqa: N802
        """Custom…'s Start: its minutes run from now, when they are whole minutes in range; else it
        says what it takes and stays open."""
        if not self._sheet:
            return
        minutes = sleep.custom_minutes(self._sheet["text"])
        if minutes is None:
            self._sheet = {**self._sheet, "problem": RANGE}
            self.sheetChanged.emit()
            return
        self._custom = minutes
        self._sheet = {}
        self.sheetChanged.emit()
        self._start(sleep.Choice(sleep.TIMED, minutes, custom=True))

    @Slot()
    def cancelCustom(self) -> None:  # noqa: N802
        """Custom…'s Cancel and Esc: closed, the timer running as it was."""
        if self._sheet:
            self._sheet = {}
            self.sheetChanged.emit()

    # ---------- running ----------

    def _start(self, choice: sleep.Choice, left: float | None = None, held: bool = False) -> None:
        self._tick.stop()
        self._held = held
        self._timer.start(choice, left)
        until = f"{choice.minutes} minutes" if choice.kind == sleep.TIMED else choice.kind
        log.info("sleep timer: %s", until)
        self._reckon()
        self._player.sleep_changed()  # what follows the song playing, told again
        self.choicesChanged.emit()
        self._look()
        self.changed.emit()  # its tooltip, though its time be the one shown before

    @Slot()
    def cancel(self) -> None:
        """None runs: the fade's gain whole again, and the song after this one told to follow."""
        self._tick.stop()
        self._held = False
        was = self._timer.running
        self._timer.cancel()
        self._after = []
        self._player.fade(1.0)
        if was:
            self._player.sleep_changed()
            self.choicesChanged.emit()
        self._show("")

    def close(self) -> None:
        """MusiKata closing: it stops, never saved (R7.10)."""
        self._tick.stop()
        self._timer.cancel()

    def ends_with_song(self) -> bool:
        """Whether a song or album timer ends with the song playing: the Player tells the engine
        that nothing follows it, so the stream ends where the timer does (A4.2)."""
        choice = self._timer.choice
        if choice is None or choice.kind == sleep.TIMED:
            return False
        return choice.kind == sleep.SONG or not self._run()

    def _run(self) -> list[float | None]:
        """The lengths of the songs after the one playing that the album's end runs through, in
        the order they will play: those of its album in the queue from it on (none with repeat
        One, which plays it again)."""
        queue = self._player.queue
        current = queue.current
        if current is None or self._read is None or queue.repeat == ONE:
            return []
        c = self._read()
        album = read_albums(c, [current.song]).get(current.song, (None, None))[0]
        upcoming = queue.upcoming
        run: list[float | None] = []
        for at in range(0, len(upcoming), CHUNK):
            part = [e.song for e in upcoming[at : at + CHUNK]]
            found = read_albums(c, part)
            albums = [found.get(s, (None, None))[0] for s in part]
            n = sleep.album_run(album, albums)
            run += [found[s][1] for s in part[:n]]
            if n < len(part):
                break
        return run

    def _reckon(self) -> None:
        """The songs a song or album timer's end runs through after the one playing, worked out
        again as the song or the queue changes."""
        choice = self._timer.choice
        self._after = self._run() if choice is not None and choice.kind == sleep.ALBUM else []

    def _play_left(self) -> float | None:
        choice = self._timer.choice
        if choice is None or choice.kind == sleep.TIMED or not self._player.property("path"):
            return None
        length = float(self._player.property("length"))
        position = float(self._player.property("position"))
        return sleep.play_left(length, position, self._after)

    @Slot()
    def look(self) -> None:
        """The time left shown, the fade's gain told to the Player, and a timer of minutes ended
        when it is due; looked at again when it next changes. Nothing for the tour's, held at the
        time it was shown at."""
        if not self._held:
            self._look()

    def _look(self) -> None:
        choice = self._timer.choice
        if choice is None:
            return
        if self._timer.due() and not self._held:
            self._end()
            return
        play = self._play_left()
        self._player.fade(self._timer.gain(play))
        self._show(left_text(choice, self._timer.left(play)))
        if choice.kind == sleep.TIMED and not self._held:
            self._tick.start(max(1, round(self._timer.wait() * 1000)))

    def _end(self) -> None:
        """A timer of minutes at its end (R7.10): a song playing pauses, and the volume is whole
        again."""
        log.info("sleep timer: its time is up, playback pauses")
        self._player.fade(0.0)  # silence, whatever step of the fade was told last
        if self._player.property("playing"):
            self._player.pause()
        self.cancel()

    @Slot()
    def _slept(self) -> None:
        """The Player paused at the end the song or album timer ran to."""
        choice = self._timer.choice
        if choice is not None:
            log.info("sleep timer: the end of the %s, playback pauses", choice.kind)
            self.cancel()

    @Slot()
    def _moved(self) -> None:
        choice = self._timer.choice
        if choice is not None and choice.kind != sleep.TIMED:
            self.look()

    @Slot()
    def _song_changed(self) -> None:
        choice = self._timer.choice
        if choice is not None and choice.kind != sleep.TIMED:
            self._reckon()
            self.look()

    def _show(self, text: str) -> None:
        if text != self._shown:
            self._shown = text
            self.changed.emit()

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"sleep": 1420} shows a timer of minutes with that many seconds
        left, held there (N03, M02); "sleepMenu": True opens the moon's menu (N09). None runs on
        a step without "sleep"."""
        if "sleep" not in step:
            if self._timer.running:
                self.cancel()
            return
        seconds = float(step["sleep"])
        # the menu's first time it has run part of (N03's 23:40 is 30 minutes', checked in N09)
        minutes = next((m for m in sleep.MINUTES if m * 60 >= seconds), math.ceil(seconds / 60))
        self._start(sleep.Choice(sleep.TIMED, minutes), seconds, held=True)
        if step.get("sleepMenu"):
            self.menuRequested.emit()

    # ---------- what QML reads ----------

    def _get_running(self) -> bool:
        return self._timer.running

    def _get_left_text(self) -> str:
        return self._shown

    def _get_tip(self) -> str:
        return tip_text(self._timer.choice, self._shown)

    def _get_choices(self) -> list[dict[str, Any]]:
        return menu(self._timer.choice)

    def _get_sheet(self) -> dict[str, str]:
        if not self._sheet:
            return {}
        return {
            **self._sheet,
            "title": "Sleep timer",
            "detail": "Pause playback after how many minutes?",
            "hint": f"{sleep.LEAST} to {sleep.MOST}",
            "label": "Start",
        }

    running = QtProperty(bool, _get_running, notify=choicesChanged)
    leftText = QtProperty(str, _get_left_text, notify=changed)  # 23:40; Song, Album; "" if none
    tip = QtProperty(str, _get_tip, notify=changed)  # Playback pauses in 23:40
    choices = QtProperty(list, _get_choices, notify=choicesChanged)  # [{key, text, checked}]
    sheet = QtProperty(dict, _get_sheet, notify=sheetChanged)  # Custom…'s; {} when closed
