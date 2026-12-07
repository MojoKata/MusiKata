"""The preview players (R7.11): a song heard by itself from where it is listed for a fix or a
save (a Needs attention row, a copy in the Problems panel and in Review…, a row of the tools'
preview table), never touching the queue.

A preview plays on an engine of its own (player.Engine, on a playback thread of its own, made the
first time one plays), so what the queue's engine holds stays where it was. A preview starting
pauses the queue's song (`quiet`); the queue's song playing again, by Play, Space, a media key or
a song played, pauses the preview (`hush`, which the Player calls). Only one preview plays: one
started pauses the one playing.

Each button is a preview of its own, named by a `key` its place gives it ("attention:…",
"problems:…", "review:…", "table:…"), even when two show the same file. A paused preview keeps its
place until its place lets it go (`release`, as its dialog, the Problems panel or the Needs
attention page closes); one let go while it plays stops. At its song's end it is forgotten, so its
button is ▶ again, with no ring.

What a button shows is `states`: by key, whether it plays, how far through its song it is (its
ring), and its tooltip; a key not there is a button at rest. A preview plays with the queue's
volume, output device, ReplayGain and equalizer (`find` gives the path, the level and the tone),
and is never counted as a play (R7.9)."""

from __future__ import annotations

import itertools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot

from musikata_core.audio.eq import Tone

from .player import Engine, PlaybackThread

log = logging.getLogger(__name__)

PREVIEW = "Preview this song"  # a button at rest
PAUSE = "Pause this song"  # its preview playing
RESUME = "Resume this song"  # its preview paused partway


class Found(NamedTuple):
    """A song a preview can play: its whole path, its ReplayGain and its equalizer's tone."""

    path: str
    level: float
    tone: Tone | None


@dataclass
class Held:
    """A preview playing or paused: its song, and how far through it it is."""

    path: str
    seconds: float = 0.0
    length: float = 0.0  # 0: not known yet


def fraction(seconds: float, length: float) -> float:
    """How far through its song a preview is, 0 to 1; 0 while its length isn't known."""
    if length <= 0:
        return 0.0
    return max(0.0, min(1.0, seconds / length))


def tip_of(playing: bool, seconds: float) -> str:
    """A button's tooltip: what a click on it does."""
    if playing:
        return PAUSE
    return RESUME if seconds > 0 else PREVIEW


def state_of(held: Held, playing: bool) -> dict[str, Any]:
    """What a button shows of its preview: playing or not, its ring, its tooltip."""
    return {
        "playing": playing,
        "progress": fraction(held.seconds, held.length),
        "tip": tip_of(playing, held.seconds),
    }


def in_place(key: str, place: str) -> bool:
    """Whether the button `key` is one of `place`'s ("attention:3:a.flac" is "attention"'s)."""
    return key.split(":", 1)[0] == place


def _gone(_song: int, _path: str) -> str:
    return "MusiKata is closing"


def _nothing() -> None:
    pass


class Previews(QObject):
    """The preview players' one engine and what each button shows (`states`). `make` makes the
    engine, once, the first time a preview plays; `find` gives a song's path, ReplayGain and tone
    from its id (-1: none) or its path (whole, or under the root), or why it can't play; `quiet`
    pauses the queue's song."""

    changed = Signal()  # a preview started, paused, moved on, ended or was let go
    _play = Signal(str, int, float, float)
    _pause = Signal()
    _resume = Signal()
    _stop = Signal()
    _set_gain = Signal(float)
    _choose = Signal(str)
    _equalize = Signal(int, object)

    def __init__(
        self,
        make: Callable[[], Engine],
        find: Callable[[int, str], Found | str],
        quiet: Callable[[], None],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._make, self._find, self._quiet = make, find, quiet
        self._thread: PlaybackThread | None = None
        self._tickets = itertools.count(1)
        self._ticket = 0  # the ticket of the song the engine was last asked to play
        self._begun = 0  # and of the last one it said began: where it is is that one's
        self._key = ""  # the preview the engine holds, playing or paused ("": none)
        self._playing = False
        self._held: dict[str, Held] = {}  # every preview playing or paused, by key
        self._gain = 1.0  # the volume, as the engine takes it
        self._device = ""  # the output device chosen ("": the system's default)

    # ---------- what QML asks ----------

    @Slot(str, int, str)
    def toggle(self, key: str, song: int, path: str) -> None:
        """A button clicked: its preview pauses while it plays, else plays (from where it was
        paused), pausing the queue's song and any other preview."""
        if key == self._key and self._playing:
            self._pause.emit()
            self._playing = False
        elif key == self._key and key in self._held:
            self._quiet()
            self._resume.emit()
            self._playing = True
        else:
            self._start(key, song, path)
        self.changed.emit()

    @Slot(str)
    def release(self, place: str) -> None:
        """`place` closed (its dialog, the Problems panel, the Needs attention page): its
        previews are let go, one playing stopped."""
        gone = [k for k in self._held if in_place(k, place)]
        if not gone:
            return
        for k in gone:
            del self._held[k]
        if self._key in gone:
            self._stop.emit()
            self._key, self._playing = "", False
        self.changed.emit()

    def _get_states(self) -> dict[str, Any]:
        return {k: state_of(h, self._playing and k == self._key) for k, h in self._held.items()}

    states = QtProperty(dict, _get_states, notify=changed)  # by key: playing, progress, tip

    # ---------- what the Player says ----------

    def hush(self) -> None:
        """The queue's song plays again: the preview playing pauses, keeping its place."""
        if self._playing:
            self._pause.emit()
            self._playing = False
            self.changed.emit()

    def set_gain(self, gain: float) -> None:
        """The volume (R6.5), as the engine takes it: heard at once, and by every preview after."""
        self._gain = gain
        if self._thread is not None:
            self._set_gain.emit(gain)

    def choose_device(self, chosen: str) -> None:
        """The output device chosen in Settings (R7.7), by its id ("" for the default)."""
        self._device = chosen
        if self._thread is not None:
            self._choose.emit(chosen)

    def close(self) -> None:
        """Stops a preview and ends its thread, and lets go of what it was given (the Player's
        own methods: no cycle keeps the Player once its window closes, A1.3): for closing."""
        if self._thread is not None:
            self._thread.close()
            self._thread = None
        self._held.clear()
        self._key, self._playing = "", False
        self._find, self._quiet = _gone, _nothing

    # ---------- the engine ----------

    def _start(self, key: str, song: int, path: str) -> None:
        """`key`'s song plays, from where it was paused if it was; what can't play is said in the
        App log and plays nothing."""
        found = self._find(song, path)
        if isinstance(found, str):
            log.warning("couldn't preview %s: %s", path or song, found)
            return
        self._playing = False  # the one playing, if any, is paused where it is
        held = self._held.get(key)
        if held is None or held.path != found.path:
            held = self._held[key] = Held(found.path)
        self._quiet()
        self._engine()
        self._ticket = next(self._tickets)
        self._key, self._playing = key, True
        self._equalize.emit(self._ticket, found.tone)
        self._play.emit(found.path, self._ticket, found.level, held.seconds)

    def _engine(self) -> None:
        """The engine and its thread, made and started the first time a preview plays."""
        if self._thread is not None:
            return
        engine = self._make()
        self._thread = PlaybackThread(engine)
        self._play.connect(engine.play)
        self._pause.connect(engine.pause)
        self._resume.connect(engine.resume)
        self._stop.connect(engine.stop)
        self._set_gain.connect(engine.set_volume)
        self._choose.connect(engine.choose_device)
        self._equalize.connect(engine.equalize)
        engine.began.connect(self._on_began)
        engine.moved.connect(self._on_moved)
        engine.ended.connect(self._on_ended)
        engine.failed.connect(self._on_failed)
        self._choose.emit(self._device)
        self._set_gain.emit(self._gain)
        self._thread.start()

    def _on_began(self, ticket: int, _path: str, length: float) -> None:
        self._begun = ticket
        held = self._held.get(self._key)
        if ticket == self._ticket and held is not None:
            held.length = max(0.0, length)
            self.changed.emit()

    def _on_moved(self, seconds: float) -> None:
        """Where the song is: the one last asked for's, once it began (a move of the one before
        it, still on its way, isn't)."""
        held = self._held.get(self._key)
        if held is not None and self._begun == self._ticket:
            held.seconds = seconds
            self.changed.emit()

    def _on_ended(self, ticket: int) -> None:
        """Played to its end: forgotten, its button at rest."""
        if ticket == self._ticket and self._key:
            self._held.pop(self._key, None)
            self._key, self._playing = "", False
            self.changed.emit()

    def _on_failed(self, ticket: int, why: str) -> None:
        if ticket == self._ticket and self._key:
            log.warning("couldn't preview %s: %s", self._key, why)
            self._on_ended(ticket)
