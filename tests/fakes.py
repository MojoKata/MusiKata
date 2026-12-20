"""Fakes for the edges the core is given (docs/process/coding.md, "Thin edges, passed in")."""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QCoreApplication, QObject, Signal, Slot
from waits import WAIT_S


class FakeClock:
    """A clock a test moves: now() starts at `start` and moves only by advance()."""

    def __init__(self, start=datetime(2026, 11, 25, 12, 0, tzinfo=UTC)):
        self._now = start
        self._mono = 1000.0

    def now(self):
        return self._now

    def monotonic(self):
        return self._mono

    def advance(self, **delta):
        step = timedelta(**delta)
        self._now += step
        self._mono += step.total_seconds()


def fill(index, songs):
    """Rows in `index` as a scan would write them, without files: each song a dict of its path, its
    size and length if given, and Tags' fields (genres a tuple)."""
    from musikata_core import scanner
    from musikata_core.tags import AudioInfo, Tags

    batch = []
    for s in songs:
        s = dict(s)
        path, size, length = s.pop("path"), s.pop("size", 1000), s.pop("length", 60.0)
        info = AudioInfo("flac", length, 900, 44100, 2)
        batch.append(scanner.Read(scanner.Seen(path, size, 1), Tags(**s), info, path))
    index.write(lambda c: scanner.write_batch(c, batch, {})).result()


def played(index, plays, computer="this-computer", when=datetime(2026, 11, 25, 20, 41, tzinfo=UTC)):
    """Plays counted in `index` as playing them would count them (rootfiles.count): `plays` the
    times each song, by path, was played on `computer`."""
    from musikata_core import rootfiles

    def write(c):
        for path, n in plays.items():
            (song,) = c.execute("SELECT id FROM song WHERE path = ?", (path,)).fetchone()
            for _ in range(n):
                rootfiles.count(c, computer, song, when)

    index.write(write).result()


def wav(path, seed, title=None):
    """A tenth of a second of WAV at `path` (folders made), its audio, and so its hash (A2.3), made
    from `seed`, and its title tagged when given: a file the scan reads in a millisecond."""
    import os
    import wave

    import mutagen.id3
    import mutagen.wave

    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(bytes((seed * 7 + i) % 256 for i in range(800)))
    if title:
        f = mutagen.wave.WAVE(str(path))
        f.add_tags()
        f.tags.add(mutagen.id3.TIT2(encoding=3, text=title))
        f.save()


def mp3_in_wav(path, title=None, seconds=1.0):
    """`seconds` of silent MP3 in a WAV (RIFF) wrapper, its `fmt ` chunk's format 0x0055 (MPEG
    Layer 3) as FFmpeg's WAV muxer writes it, at `path`; with `title`, an ID3v2.3 tag holding it
    in front of the RIFF header, as a tagger that took the file for an MP3 puts it (#157)."""
    import io

    import av
    import numpy as np

    body = io.BytesIO()
    with av.open(body, "w", format="wav") as out:
        s = out.add_stream("libmp3lame", rate=44100, layout="stereo")
        s.bit_rate = 128000
        for i in range(0, int(44100 * seconds), 1152):
            f = av.AudioFrame.from_ndarray(
                np.zeros((2, 1152), np.float32), format="fltp", layout="stereo"
            )
            f.sample_rate, f.pts = 44100, i
            for p in s.encode(f):
                out.mux(p)
        for p in s.encode(None):
            out.mux(p)
    tag = b""
    if title is not None:
        text = b"\0" + title.encode("latin-1")  # Latin-1, then the text
        frame = b"TIT2" + len(text).to_bytes(4, "big") + b"\0\0" + text
        n = len(frame)
        tag = b"ID3\x03\0\0" + bytes((n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127)) + frame
    with open(path, "wb") as f:
        f.write(tag + body.getvalue())


class FakeEngine(QObject):
    """The engine's signals and slots, playing nothing: a song begins as soon as it is asked
    for, and ends, fails, moves or joins the song told to follow when a test says so (`join`).
    `ticket` is the song playing's, `follower` the ticket and path told to follow it (`told`, each
    in turn); `levels` each song's ReplayGain as asked, by file name, in order."""

    began = Signal(int, str, float)
    joined = Signal(int, str, float)
    moved = Signal(float)
    sought = Signal(int)
    pausedChanged = Signal(bool)
    ended = Signal(int)
    stopped = Signal(int)
    failed = Signal(int, str)
    equalized = Signal(object, int, float)  # a tone's filter built: its rate and headroom

    def __init__(self):
        super().__init__()
        self.asked = []  # what it was asked, in order: ("play", path), ("pause",), …
        self.path = ""
        self.ticket = 0
        self.follower = (0, "")
        self.told = []  # the songs told to follow, by file name ("" for nothing), in order
        self.levels = []  # (file name, ReplayGain) of each song asked to play or follow
        self.device = None  # the device chosen, as told
        self.holding = False
        self.at = 0.0
        self.tones = []  # (ticket, tone) of each song's equalizer, as told (R19)

    @Slot()
    def setup(self):
        pass

    @Slot(str)
    def choose_device(self, chosen):
        self.device = chosen

    @Slot(int, object)
    def equalize(self, ticket, tone):
        self.tones.append((ticket, tone))

    @Slot(str, int, float, float)
    def play(self, path, ticket, level, at=0.0):
        self.asked.append(("play", path))
        self.at = at  # where the song was asked to start, in seconds
        self.levels.append((os.path.basename(path), round(level, 4)))
        self.path, self.ticket, self.follower = path, ticket, (0, "")
        self.began.emit(ticket, path, 42.0)

    @Slot(int, int, str, float)
    def follow(self, after, ticket, path, level):
        self.told.append(os.path.basename(path))
        if path:
            self.levels.append((os.path.basename(path), round(level, 4)))
        if after == self.ticket:
            self.follower = (ticket, path)

    def join(self):
        """The device reaches the song told to follow."""
        ticket, path = self.follower
        self.path, self.ticket, self.follower = path, ticket, (0, "")
        self.joined.emit(ticket, path, 42.0)

    @Slot(int, float)
    def seek(self, ticket, seconds):
        """Says it is done at once, unless `holding`: then when the test says (`sought`)."""
        self.asked.append(("seek", round(seconds, 3)))
        if not self.holding:
            self.sought.emit(ticket)

    def seeks(self):
        return [a[1] for a in self.asked if a[0] == "seek"]

    @Slot()
    def pause(self):
        self.asked.append(("pause",))
        self.pausedChanged.emit(True)

    @Slot()
    def resume(self):
        self.asked.append(("resume",))
        self.pausedChanged.emit(False)

    @Slot()
    def stop(self):
        self.asked.append(("stop",))
        if self.path:
            self.path = ""
            self.stopped.emit(self.ticket)

    @Slot(float)
    def set_volume(self, gain):
        self.asked.append(("volume", round(gain, 3)))

    @Slot()
    def shutdown(self):
        self.moveToThread(QCoreApplication.instance().thread())

    def played(self):
        return [os.path.basename(a[1]) for a in self.asked if a[0] == "play"]


ONLINE = os.path.join(os.path.dirname(__file__), "data", "online")  # the recorded answers (A7.8)


def recorded(name, status=200, **headers):
    """A service's recorded answer (tests/data/online/<service>/<name>.json, A7.8; a name with an
    extension, that file) as the network would give it, with `status` and `headers`
    (`retry_after="2"` is Retry-After: 2)."""
    from musikata_core.online.http import Answer

    with open(
        os.path.join(ONLINE, name if os.path.splitext(name)[1] else f"{name}.json"), "rb"
    ) as f:
        body = f.read()
    return Answer(status, body, {k.replace("_", "-"): v for k, v in headers.items()})


def varied(name, change, status=200):
    """A recorded answer (`recorded`) in a shape the service can give but the recording doesn't
    show (a field null, of another type, or added): its JSON read, given to `change`, which edits
    it in place, and written again. The file itself stays the service's own (A7.8)."""
    import json

    from musikata_core.online.http import Answer

    with open(os.path.join(ONLINE, f"{name}.json"), "rb") as f:
        value = json.loads(f.read().decode("utf-8-sig"))
    change(value)
    return Answer(status, json.dumps(value, ensure_ascii=False).encode())


class Recorded:
    """The network, played back (A7.8): each request whose URL holds a route's text gets the
    route's answers in order, the last one again after them; an answer that is an exception is
    raised, one that is callable is called with the URL first (a slow answer moves the clock).
    `calls` is every request as it was made: its URL and headers."""

    def __init__(self, *routes):
        self.routes = [(text, list(answers)) for text, *answers in routes]
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        for text, answers in self.routes:
            if text in url:
                answer = answers.pop(0) if len(answers) > 1 else answers[0]
                if callable(answer) and not isinstance(answer, type):
                    answer = answer(url)
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        raise OSError(f"no recorded answer for {url}")

    @property
    def urls(self):
        return [url for url, _ in self.calls]


class FakeSleep:
    """The waits of the online client (A7.2), made by moving `clock` instead of sleeping; each
    wait's seconds in `waits`. A wait ends as canceled when its Cancel is set, or `cancel_at` of
    them have been made (then setting it)."""

    def __init__(self, clock, cancel_at=None):
        self.clock, self.waits, self.cancel_at = clock, [], cancel_at

    def __call__(self, seconds, cancel):
        self.waits.append(seconds)
        if self.cancel_at is not None and len(self.waits) >= self.cancel_at:
            cancel.set()
        self.clock.advance(seconds=seconds)
        return cancel.is_set()


class Paced:
    """Worker processes (A1.3) that read a scan's batch only once the views show every batch
    before it, `shown` holding the row counts the views showed: a scan at the pace of the GUI
    thread, which on a busy machine (tests in parallel) could otherwise fall a batch behind and
    show two batches written at once."""

    def __init__(self, shown):
        self._shown, self._pool, self._batches = shown, ThreadPoolExecutor(1), 0

    def shutdown(self, wait=True, *, cancel_futures=False):
        self._pool.shutdown(wait)

    def map(self, fn, *args):
        until = time.monotonic() + WAIT_S  # a failure's: the test then fails on what it shows
        while self._batches and self._batches not in self._shown and time.monotonic() < until:
            time.sleep(0.005)  # on the scan's thread, while the GUI thread shows the batch before
        self._batches += 1
        return self._pool.map(fn, *args)


class FakeJournal:
    """The sync log's logging edge (sync.journal.Journal) as the app's hooks see it: whether it
    logs (`logging`, a paired library), and what it was given: each save's files written
    (`saved`, under its root) and each change's entries' changes (`logged`, sync.journal's
    Wrote), in order."""

    def __init__(self, logging=True):
        self.logging = logging
        self.saved_: list[tuple[str, list[object]]] = []
        self.logged: list[object] = []

    def saved(self, root, saved, also=()):
        if self.logging:
            self.saved_.append((root, list(saved)))
            self.logged += list(also)

    def log(self, wrote):
        if self.logging:
            self.logged += list(wrote)

    def kinds(self):
        return [w.kind for w in self.logged]


def root_json(root, library="0f6d8a52-31c4-4c8e-9a57-6b1de2c40a11"):
    """A music folder's `.musikata/root.json` at `root`: sync writes none of its files where there
    is none (`store.root_gone`). An id there already is left."""
    home = os.path.join(str(root), ".musikata")
    os.makedirs(home, exist_ok=True)
    path = os.path.join(home, "root.json")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "id": library}, f)
