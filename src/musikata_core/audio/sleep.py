"""The sleep timer's arithmetic (R7.10): when it ends, how much time is left, and how loud its fade
lets the music be, with no Qt, device or clock of its own in it (docs/process/coding.md).

A timer is one of R7.10's choices: a number of minutes (15, 30, 45, 60, or Custom…'s), which runs
on the clock it is given whatever playback does, or the end of this song or of this album, which
is a place in what plays: the time left is what is left of the song playing, and of the songs
after it in the queue that are on its album. Either way, over the last FADE seconds the music
fades to nothing (`fade_gain`); at the end, playback pauses and the volume is whole again (the
caller's: musikata.sleeptimer).

The fade is a gain multiplied in after the volume, never the volume itself, so the volume shown
stays where the user put it and is back exactly, as it never moved. It falls evenly in decibels,
to FLOOR_DB at the end, then to nothing: an even fall in decibels is heard as an even fade, where
an even fall of the amplitude would hardly be heard until its last seconds."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..clock import Clock

FADE = 30.0  # the seconds the music fades over before the end (R7.10)
FLOOR_DB = -60.0  # how far the fade has fallen as it reaches the end, where it is nothing
STEP = 0.1  # seconds between the fade's steps, each ramped to by the volume's 50 ms (A4.4)
MINUTES = (15, 30, 45, 60)  # the menu's numbers of minutes (R7.10)
LEAST, MOST = 1, 720  # the minutes Custom… takes: one minute to twelve hours

TIMED, SONG, ALBUM = "minutes", "song", "album"  # what a timer runs to


@dataclass(frozen=True)
class Choice:
    """A sleep timer chosen: `minutes` of them (TIMED; `custom` when typed into Custom…), or the
    end of this SONG or this ALBUM."""

    kind: str
    minutes: int = 0
    custom: bool = False


def fade_gain(left: float | None) -> float:
    """The gain the fade multiplies the music by with `left` seconds to go: 1 until the last FADE
    seconds, then falling evenly in decibels to FLOOR_DB, and 0 at the end and after it. 1 when
    the time left isn't known (None)."""
    if left is None or left >= FADE:
        return 1.0
    if left <= 0:
        return 0.0
    return float(10 ** (FLOOR_DB * (1 - left / FADE) / 20))


def custom_minutes(text: str) -> int | None:
    """The minutes typed into Custom…: a whole number from LEAST to MOST, spaces around it allowed;
    None for anything else (empty, a fraction, words, out of range)."""
    text = text.strip()
    if not text.isascii() or not text.isdigit():
        return None
    minutes = int(text)
    return minutes if LEAST <= minutes <= MOST else None


def album_run(album: int | None, following: Sequence[int | None]) -> int:
    """How many of the songs after the one playing are still its album's: `following` holds their
    albums (an album's id; None for a song on none), in the order they will play, and the run is
    those from the first that are on `album`. None for `album` (a song on no album) is an album of
    one: the run is the song alone."""
    if album is None:
        return 0
    run = 0
    for other in following:
        if other != album:
            break
        run += 1
    return run


def play_left(length: float, position: float, after: Sequence[float | None]) -> float | None:
    """The seconds left until the end a song or an album timer runs to: what is left of the song
    playing, `length` seconds long and `position` into it, and the lengths of the songs `after`
    it that the timer runs through. None when a length isn't known (0 or less, or None)."""
    if length <= 0 or any(a is None or a <= 0 for a in after):
        return None
    return max(0.0, length - position) + sum(a for a in after if a is not None)


class SleepTimer:
    """The sleep timer running, if any, on `clock`: a TIMED one ends when its minutes have passed
    on the clock; a SONG or ALBUM one ends when playback reaches that end, its time left given by
    the caller (`play_left`), which only it knows."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.choice: Choice | None = None
        self._ends = 0.0  # the clock's monotonic time a TIMED one ends at

    def start(self, choice: Choice, left: float | None = None) -> None:
        """Runs `choice` from now, in place of the one running; a TIMED one with `left` seconds to
        go (its whole minutes when None)."""
        self.choice = choice
        if choice.kind == TIMED:
            seconds = choice.minutes * 60.0 if left is None else max(0.0, left)
            self._ends = self._clock.monotonic() + seconds

    def cancel(self) -> None:
        """Off: none runs."""
        self.choice = None

    @property
    def running(self) -> bool:
        return self.choice is not None

    def left(self, play: float | None = None) -> float | None:
        """The seconds left: a TIMED one's on the clock, never below 0; a SONG or ALBUM one's is
        `play`, the caller's `play_left`. None when none runs, or the time isn't known."""
        if self.choice is None:
            return None
        if self.choice.kind == TIMED:
            return max(0.0, self._ends - self._clock.monotonic())
        return None if play is None else max(0.0, play)

    def gain(self, play: float | None = None) -> float:
        """The fade's gain now (`fade_gain` of the time left): 1 when none runs."""
        return fade_gain(self.left(play))

    def due(self) -> bool:
        """Whether a TIMED one has reached its end. A SONG or ALBUM one ends as playback reaches
        its end, which the caller hears; never due here."""
        return (
            self.choice is not None
            and self.choice.kind == TIMED
            and self._ends <= self._clock.monotonic()
        )

    def wait(self) -> float:
        """The seconds until a TIMED one next changes what is shown or heard: STEP while it fades,
        else until its time left, shown in whole seconds, next goes down a second (and at most a
        second). A second when none runs or it is another kind."""
        left = self.left()
        if left is None or self.choice is None or self.choice.kind != TIMED:
            return 1.0
        if left <= FADE:
            return STEP
        # shown rounded up, the time left goes down a second as it reaches a whole one
        whole = (left - math.floor(left)) or 1.0
        return max(0.001, min(whole, left - FADE))
