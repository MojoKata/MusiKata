"""One song running into the next in one stream (A4.2), and moving within a song (A4.6): plain
logic over the stream of stream.py and songs that give blocks, with no Qt, device or clock in it,
so every join and seek is shown sample for sample on generated songs (docs/process/coding.md).

`Feed` holds the songs on their way to the device. The song the device plays is the first; once
the last song being decoded is ten seconds from its end, the song told to follow it is opened and
its first blocks decoded, and when the last sample of the one has gone in, the next one's first
follows it, so the device never finds a gap. Songs come at their own rates and are resampled to
the device's here, on their way into the ring: songs of the same rate go through one resampler
one after the other, so the join is exactly what resampling them as one would give, and a song of
another rate starts a resampler of its own after the last one's end. A song's place in the stream
is kept: the device is heard to reach the next song at its first frame (`hear`), not when it was
decoded.

The songs are told by tickets, given by the caller: the same file can be in the queue twice, or
follow itself with repeat One. What follows a song can change until the device has taken the next
song's first frame: what the device hasn't taken is then decoded again from where it has got to,
with the new song after it.

Each song comes with its ReplayGain, as a multiplier (gain.py, R7.5), applied to its frames as they
go into the ring; where it differs from the song before's, it is ramped there over 50 ms from the
join (R7.6.1, A4.4). Where songs of different rates meet, each resampler is primed with its song
continued past the seam (seam.py), so the join doesn't click (R7.6). When the device changes
(A4.6, R7.7), `move` goes on into a stream at the new device's rate from the same instant of the
song.

After ReplayGain comes the equalizer (eq.py, A4.4), before the ring: each song comes with the tone
it plays (R19.4 may give each its own; None, off), and where it differs from the song before's the
filter is crossfaded there over 50 ms from the join (R7.6.1). A tone changed for a song while it
plays (`retone`) is heard at once: the stream is taken back to where the device has got to and
what was given from there is filtered again, as the ring has room for it. While the equalizer is
on, its limiter holds back its look-ahead, given out when what follows is known or the stream
ends, so every place in the stream stays where it was."""

from __future__ import annotations

import itertools
import logging
import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from . import gain, seam
from .decode import DecodeError, Resampler, seek_plan
from .eq import Design, Designs, Equalizer, Tone
from .stream import BLOCK_SECONDS, STEP_BLOCKS, Block, Stream, frames_of

log = logging.getLogger(__name__)

OPEN_AHEAD = 10.0  # seconds before a song's end that the next one is opened (A4.2)
PRIME_BLOCKS = 5  # the next song's blocks decoded as it is opened, before they are needed


class Song(Protocol):
    """A song open for playing, as decode.Decoder is: its rate and length, its blocks at its rate
    in the device's channels from the sample `seek` put it at, and closing it."""

    @property
    def rate(self) -> int: ...

    @property
    def seconds(self) -> float | None: ...

    def seek(self, sample: int) -> None: ...

    def blocks(self, frames: int) -> Iterator[Block]: ...

    def close(self) -> None: ...


Opener = Callable[[str], Song]  # a song's path to it, open; raises DecodeError
Resampling = Callable[[int, int, int], Resampler]  # (rate, device, channels) to a resampler
Designing = Callable[[Tone, int], Design]  # a tone and the device's rate to its filter
KEEP_MORE = 0.5  # seconds kept for the equalizer past the ring's: the blocks waiting for room


@dataclass
class Playing:
    """A song on its way to the device: its ticket and path, the song, the place in the stream
    of its frame `offset` (its first frame there: 0 from its start, a seek's frame after one), the
    sample it decodes next, and what is still to decode (None once all of it has gone in). `gain`
    multiplies its frames (its ReplayGain, R7.5), ramped from `ramp_from` (the gain the song
    before ended at) when it joined with another."""

    ticket: int
    path: str
    song: Song
    mark: int = 0
    offset: int = 0
    reached: int = 0
    blocks: Iterator[Block] | None = None
    primed: list[Block] = field(default_factory=list)
    gain: float = 1.0
    ramp_from: float | None = None


@dataclass(frozen=True)
class Failure:
    """A song that couldn't go on playing, and why."""

    ticket: int
    why: str


def why_of(error: Exception) -> str:
    """What a decoder's error says to the user: a DecodeError its own words, anything else its
    kind (logged with its trace, as a fault of MusiKata's)."""
    if isinstance(error, DecodeError):
        return str(error)
    return f"decoding failed ({type(error).__name__})"


def frames_until(samples: int, rate: int, device: int) -> int:
    """The device's frames that fall before `samples` samples at `rate` have passed: frame k falls
    at k / `device`, so the first frame of what follows them is this one."""
    return -(-samples * device // rate)


class Feed:
    """The songs on their way through one stream to the device (A4.2): the one it plays first,
    then those decoded after it, and the one opened to follow the last of them. `fill` decodes
    into the stream, `hear` says where the device has got to, `follow` and `seek` change what
    comes. Everything here runs on one thread, the device's pulls included."""

    def __init__(
        self,
        stream: Stream,
        opener: Opener,
        resampling: Resampling = Resampler,
        designs: Designing | None = None,
    ) -> None:
        self.stream = stream
        self._opener, self._resampling = opener, resampling
        self._designs: Designing = designs if designs is not None else Designs()
        self._tones: dict[int, Tone | None] = {}  # each song's tone, by ticket (None: off)
        self._eq = self._equalizer(stream)
        self.flight: list[Playing] = []  # the first is heard; the last is being decoded
        self._ahead: Playing | None = None  # opened to follow the last, not yet gone in
        self._followers: dict[int, tuple[int, str, float]] = {}  # a ticket to the ticket, path
        # and gain told to follow it
        self._pending: list[Block] = []  # resampled, waiting for room in the ring
        self._done = False  # the last song has all gone in, and nothing follows it
        # the resampler the songs go through, from the place of the first frame it gives
        self._resampler: Resampler | None = None
        self._base = 0  # the place of the first frame it gives
        self._given = 0  # the samples given it
        self._drop = 0  # the frames it gives still to drop (a seek's)
        self._made = 0  # the frames it has given, those dropped included
        self._history = np.zeros((0, stream.channels), np.float32)  # the last samples given it

    def _equalizer(self, stream: Stream) -> Equalizer:
        keep = stream.ring.capacity + frames_of(KEEP_MORE, stream.rate)
        return Equalizer(stream.rate, stream.channels, stream.written, keep)

    def _design(self, ticket: int) -> Design | None:
        """The filter of the song with `ticket` at the stream's rate; None when it plays none."""
        tone = self._tones.get(ticket)
        return None if tone is None else self._designs(tone, self.stream.rate)

    @property
    def equalizer(self) -> Equalizer:
        """The equalizer on the stream."""
        return self._eq

    @property
    def heard(self) -> Playing | None:
        """The song the device plays."""
        return self.flight[0] if self.flight else None

    def start(
        self,
        ticket: int,
        path: str,
        song: Song,
        gain: float = 1.0,
        frame: int = 0,
        tone: Tone | None = None,
    ) -> None:
        """`song` plays from its frame `frame` (at the device's rate; 0, its start: a queue kept
        across a restart starts where it was, R1.8), first in an empty stream, its frames
        multiplied by `gain` and through the equalizer at `tone` (None: off)."""
        frame = max(0, frame)
        playing = Playing(ticket, path, song, mark=self.stream.written, offset=frame, gain=gain)
        self.flight = [playing]
        self._tones[ticket] = tone
        self._eq.schedule(playing.mark, self._design(ticket), ramped=False)
        self._decode(playing, frame)

    def close(self) -> None:
        """Every song let go of."""
        for playing in self.flight:
            playing.song.close()
        self.flight = []
        self._drop_ahead()

    # ---------- decoding ----------

    def _run(self, rate: int, base: int, drop: int = 0) -> None:
        """A resampler of its own from `rate`, its first frame at place `base`."""
        self._resampler = self._resampling(rate, self.stream.rate, self.stream.channels)
        self._base, self._given, self._drop, self._made = base, 0, drop, 0
        self._history = np.zeros((0, self.stream.channels), np.float32)

    def _decode(self, playing: Playing, frame: int) -> None:
        """`playing` decoded from its frame `frame` at the device's rate, which goes to place
        `playing.mark - playing.offset + frame` of the stream: from a sample a little before it
        where the resampler starts as it would have going through (decode.seek_plan)."""
        song = playing.song
        sample, drop = seek_plan(frame, song.rate, self.stream.rate)
        song.seek(sample)
        playing.blocks = song.blocks(frames_of(BLOCK_SECONDS, song.rate))
        playing.primed, playing.reached = [], sample
        self._run(song.rate, playing.mark - playing.offset + frame - drop, drop)

    def fill(self, step: int = STEP_BLOCKS) -> Failure | None:
        """Decodes up to `step` blocks, as the ring has room for them, running from each song into
        the next; opens the next song when it is due. A Failure when the song the device plays,
        or has started to take, can't go on; a song that fails before then is cut out, and the one
        before it ends there."""
        if not self.flight:
            return None
        self._open_due()
        steps = 0
        while True:
            self._feed_pending()
            if self._pending or steps >= step or self.stream.ring.free < self.stream.block:
                break
            if self._eq.redoing:  # a tone changed: what was given, filtered again first
                steps += 1
                self._put(self._eq.redo(self.stream.block))
                continue
            if self._done:
                tail = self._eq.flush()  # what the limiter's look-ahead held
                if len(tail):
                    self._put(tail)
                    continue
                self.stream.finish()
                break
            last = self.flight[-1]
            try:
                block = self._next_block(last)
            except Exception as e:  # noqa: BLE001  (a song's fault stops the song, not the thread)
                failure = self._failed(last, e)
                if failure is not None:
                    return failure
                continue
            if block is None:
                last.blocks = None
                self._join()
                continue
            steps += 1
            last.reached += len(block)
            self._resample(block)
            self._open_due()
        return None

    def _resample(self, block: Block) -> None:
        assert self._resampler is not None
        self._given += len(block)
        if self._resampler.rate != self.stream.rate:  # kept to prime the seam with (seam.py)
            self._history = np.concatenate([self._history, block])[-seam.FIT :]
        self._out(self._resampler.resample(block))

    def _out(self, frames: Block) -> None:
        self._made += len(frames)
        if self._drop:
            cut = min(self._drop, len(frames))
            frames, self._drop = frames[cut:], self._drop - cut
        if len(frames):
            place = self._eq.given
            self._put(self._eq.push(gain.apply(frames, self._gains(place, len(frames)))))

    def _put(self, frames: Block) -> None:
        if len(frames):
            self._pending.append(frames)

    def _steps(self) -> list[gain.Step]:
        return [gain.Step(p.mark, p.gain, p.ramp_from) for p in self.flight]

    def _gains(self, place: int, frames: int) -> NDArray[np.float32] | float:
        """The gain of each of `frames` frames from `place` (A4.4): one for all of them, unless a
        ramp or a join falls among them."""
        steps, ramp = self._steps(), self._ramp()
        first = next((p for p in reversed(steps) if p.place <= place), steps[0])  # in place order
        later = any(place < p.place < place + frames for p in steps)
        if not later and (first.start is None or place - first.place >= ramp):
            return first.gain
        return gain.gains(place, frames, steps, ramp)

    def _feed_pending(self) -> None:
        while self._pending and self.stream.ring.free:
            frames = self._pending[0]
            n = min(len(frames), self.stream.ring.free)
            self.stream.feed(frames[:n])
            if n == len(frames):
                self._pending.pop(0)
            else:
                self._pending[0] = frames[n:]

    def _next_block(self, playing: Playing) -> Block | None:
        """The song's next block; None at its end."""
        if playing.blocks is None:
            return None
        if playing.primed:
            return playing.primed.pop(0)
        return next(playing.blocks, None)

    def _failed(self, playing: Playing, error: Exception) -> Failure | None:
        if not isinstance(error, DecodeError):
            log.error("decoding %s failed", playing.path, exc_info=error)
        why = why_of(error)
        at = self.flight.index(playing)
        if at == 0 or playing.mark < self.stream.taken:
            return Failure(playing.ticket, why)
        # not yet reached: the song before it ends where it ends, and the caller plays this one in
        # its turn, where it fails again and says why
        log.warning("couldn't play %s after %s: %s", playing.path, self.flight[at - 1].path, why)
        self._followers.pop(self.flight[at - 1].ticket, None)
        self._again()
        return None

    def _again(self) -> None:
        """What the device hasn't taken, decoded again from where it has got to: from the song it
        has started to take, those after it closed, to be opened again as they are due."""
        taken = self.stream.taken
        at = max([0] + [i for i, p in enumerate(self.flight) if p.mark < taken])
        for later in self.flight[at + 1 :]:
            later.song.close()
        del self.flight[at + 1 :]
        self._drop_ahead()
        self._pending, self._done = [], False
        self.stream.cut(taken)
        self.stream.reopen()
        self._eq.rewind(taken)
        playing = self.flight[at]
        self._decode(playing, taken - playing.mark + playing.offset)

    def _drop_ahead(self) -> None:
        if self._ahead is not None:
            self._ahead.song.close()
            self._ahead = None

    def _due(self, playing: Playing) -> bool:
        """Whether the song after `playing` should be opened now: ten seconds before its end, or
        at its end when its length isn't known."""
        if playing.blocks is None:
            return True
        seconds = playing.song.seconds
        if seconds is None:
            return False
        return (seconds - OPEN_AHEAD) * playing.song.rate <= playing.reached

    def _open_due(self) -> None:
        last = self.flight[-1]
        if self._ahead is None and last.ticket in self._followers and self._due(last):
            self._open(last)

    def _open(self, last: Playing) -> None:
        """Opens the song to follow `last` and decodes its first blocks (A4.2); one that can't
        be opened isn't joined, and `last` ends there."""
        ticket, path, level = self._followers[last.ticket]
        try:
            song = self._opener(path)
        except Exception as e:  # noqa: BLE001  (a song that won't open isn't played, here)
            self._unjoinable(last, path, e)
            return
        blocks = song.blocks(frames_of(BLOCK_SECONDS, song.rate))
        playing = Playing(ticket, path, song, blocks=blocks, gain=level)
        try:
            playing.primed = list(itertools.islice(blocks, PRIME_BLOCKS))
        except Exception as e:  # noqa: BLE001
            song.close()
            self._unjoinable(last, path, e)
            return
        self._ahead = playing

    def _unjoinable(self, last: Playing, path: str, error: Exception) -> None:
        if not isinstance(error, DecodeError):
            log.error("opening %s failed", path, exc_info=error)
        log.warning("couldn't open %s to follow %s: %s", path, last.path, why_of(error))
        del self._followers[last.ticket]

    def _join(self) -> None:
        """The last song has all gone in: the song opened to follow it goes in after it, through
        the same resampler at the same rate, else after its end; with none, the stream ends."""
        last = self.flight[-1]
        if self._ahead is None and last.ticket in self._followers:
            self._open(last)
        assert self._resampler is not None
        following = self._ahead
        if following is not None and following.song.rate == self._resampler.rate:
            following.mark = self._base + frames_until(
                self._given, following.song.rate, self.stream.rate
            )
        elif following is None:
            self._out(self._resampler.flush())
            self._done = True
            return
        else:
            self._end_primed()
            following.mark = self._eq.given
            self._start_primed(following)
        at = gain.gain_at(following.mark - 1, self._steps(), self._ramp())
        following.ramp_from = None if at == following.gain else at
        self.flight.append(following)
        self._ahead = None
        self._eq.schedule(following.mark, self._design(following.ticket))  # R7.6.1

    def _ramp(self) -> int:
        return frames_of(gain.RAMP_SECONDS, self.stream.rate)

    def _end_primed(self) -> None:
        """The last song's resampler to its end before a song of another rate: given the song
        continued past its end (seam.py) and flushed, and what it made of the continuation
        dropped, so its last frames are what they would be if the song went on (R7.6)."""
        assert self._resampler is not None
        resampler = self._resampler
        end = self._base + frames_until(self._given, resampler.rate, self.stream.rate)
        if resampler.rate == self.stream.rate:
            self._out(resampler.flush())
            return
        more = seam.continued(self._history, seam.EXTEND)
        tail = np.concatenate([resampler.resample(more), resampler.flush()])
        self._out(tail[: max(0, end - self._base - self._made)])

    def _start_primed(self, following: Playing) -> None:
        """A resampler of its own for `following`, a song of another rate starting at its mark:
        given first the song continued back before its start (seam.py), on an instant where its
        samples and the device's frames fall together, and what it makes of that dropped, so its
        first frames are what they would be if the song had been going already (R7.6)."""
        rate = following.song.rate
        if rate == self.stream.rate or not following.primed:
            self._run(rate, following.mark)
            return
        common = math.gcd(rate, self.stream.rate)
        step_in, step_out = rate // common, self.stream.rate // common
        k = -(-seam.EXTEND // step_in)
        self._run(rate, following.mark - k * step_out, k * step_out)
        start = np.concatenate(following.primed)[: seam.FIT]
        self._resample(seam.preceding(start, k * step_in))
        self._history = np.zeros((0, self.stream.channels), np.float32)  # only the song's own

    # ---------- what the device has played ----------

    def hear(self, frame: int) -> list[Playing]:
        """The device has played the stream up to place `frame`: the songs it has reached since,
        in order, each the one it plays now in place of the one before (which is closed)."""
        reached = []
        while len(self.flight) > 1 and self.flight[1].mark <= frame:
            gone = self.flight.pop(0)
            gone.song.close()
            self._followers.pop(gone.ticket, None)
            reached.append(self.flight[0])
        return reached

    def position(self, frame: int) -> float:
        """Where the song the device plays is, in seconds, with the device at place `frame`.
        After a seek, the place sought until the device gets there."""
        playing = self.heard
        if playing is None:
            return 0.0
        return (max(0, frame - playing.mark) + playing.offset) / self.stream.rate

    # ---------- changes ----------

    def follow(self, after: int, ticket: int, path: str, gain: float = 1.0) -> bool:
        """The song with ticket `after` is to be followed by `path` with `ticket` (0: by
        nothing), its frames multiplied by `gain`. What is in the stream after it is taken back
        and decoded again while the device has taken none of the song that followed it; once it
        has, nothing changes and this is False."""
        at = next((i for i, p in enumerate(self.flight) if p.ticket == after), None)
        if at is None:
            return False
        want = (ticket, path, gain) if ticket else None
        if self._followers.get(after) == want:
            return True
        if at + 1 < len(self.flight) and self.flight[at + 1].mark < self.stream.taken:
            return False  # the device has it: the caller hears it begin
        if want is None:
            del self._followers[after]
        else:
            self._followers[after] = want
        last = self.flight[at]
        if at + 1 == len(self.flight) and last.blocks is not None:
            self._drop_ahead()  # opened again as it is due
        else:  # the change is in what has gone in
            self._again()
        return True

    def seek(self, ticket: int, frame: int) -> bool:
        """The song the device plays, if its ticket is `ticket`, goes on from its frame `frame`
        (A4.6): what the ring holds is taken back and that song decoded from there in its place,
        the songs after it closed (the next one is opened again when it is due). False for
        another ticket."""
        playing = self.heard
        if playing is None or playing.ticket != ticket:
            return False
        for later in self.flight[1:]:
            later.song.close()
        del self.flight[1:]
        playing.mark, playing.offset = self.stream.taken, max(0, frame)
        playing.ramp_from = None  # what it ramped from is no longer before it
        self._again()
        return True

    def move(self, stream: Stream, opener: Opener, frame: int) -> Failure | None:
        """The device changed (A4.6, R7.7): from now on the songs go into `stream`, at the new
        device's rate and channels, opened by `opener` for it. The song the device had played up
        to place `frame` of the old stream goes on from the same instant of it (to the frame, at
        the new rate, rounded up), opened again; the songs after it are let go of, and the one to
        follow it is opened again when it is due. A Failure when the song can't be opened
        again."""
        self.hear(frame)
        playing = self.heard
        old = self.stream.rate
        for later in self.flight[1:]:
            later.song.close()
        del self.flight[1:]
        self._drop_ahead()
        self.stream, self._opener = stream, opener
        self._pending, self._done = [], False
        self._eq = self._equalizer(stream)
        if playing is None:
            return None
        self._followers = {k: v for k, v in self._followers.items() if k == playing.ticket}
        at = max(0, frame - playing.mark) + playing.offset  # its frame at the old rate
        playing.song.close()
        try:
            playing.song = opener(playing.path)
        except Exception as e:  # noqa: BLE001  (a song that won't open again stops here)
            self.flight = []
            if not isinstance(e, DecodeError):
                log.error("opening %s again failed", playing.path, exc_info=e)
            return Failure(playing.ticket, why_of(e))
        # the new rate's frame at that instant or the first after it, never one before: the
        # position never moves back as the device changes (R7.7)
        playing.mark, playing.offset = stream.written, -(-at * stream.rate // old)
        playing.ramp_from = None
        self._eq.schedule(playing.mark, self._design(playing.ticket), ramped=False)
        self._decode(playing, playing.offset)
        return None

    def retone(self, ticket: int, tone: Tone | None) -> bool:
        """The song with `ticket` plays `tone` from now on (None: the equalizer off), the songs
        before and after it as they were. Heard at once when it is in the stream: from where the
        device has got to, or from its first frame when the device hasn't reached it, what was
        given is filtered again, crossfaded over 50 ms (A4.4). False when it isn't in the stream
        (a song to follow, which plays it when it joins), has been played out, or played `tone`
        already."""
        if ticket in self._tones and self._tones[ticket] == tone:
            return False
        self._tones[ticket] = tone
        at = next((i for i, p in enumerate(self.flight) if p.ticket == ticket), None)
        if at is None:
            return False
        until = self.flight[at + 1].mark if at + 1 < len(self.flight) else None
        taken = self.stream.taken
        if until is not None and until <= taken:
            return False
        place = max(self.flight[at].mark, taken)
        back = max(taken, min(place, self.stream.written))
        self._pending = []
        self.stream.cut(back)
        self.stream.reopen()
        self._eq.retune(back, place, self._design(ticket), until)
        return True
