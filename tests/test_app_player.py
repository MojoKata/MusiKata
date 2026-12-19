"""Playing a song (src/musikata/player.py, and the Player bridge of bridges.py; A4.1, R7.1): the
playback thread decoding into the ring buffer, a QAudioSink in pull mode on that thread reading
it, and what QML sees of it; and a double click in the Songs list playing the song.

They play generated audio into a null output: PulseAudio's null sink, which scripts/test-tier1.sh
starts in tier 1's container, as there is no sound card (docs/process/testing.md). A run by hand
without it skips them rather than play tones through the speakers. Each waits for the signal or
state that says the song began, moved or ended; the one fixed wait shows a paused song staying
where it is.

Why: the device pulls on its own schedule, on another thread. A sink starved at the start, a song
whose end is never noticed, a pause that doesn't hold, or a thread left running at close are each
only seen with a real sink pulling; so is a join the device has to cross without a gap, and a
seek it has to hear."""

import logging
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest
from fakes import FakeClock, fill
from PySide6.QtCore import QObject, QPointF, Qt, Slot
from PySide6.QtMultimedia import QAudioDevice, QAudioFormat, QMediaDevices
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import Shiboken
from waits import WAIT

from musikata import app, bridges, models, palettes, player
from musikata_core import nowplaying, settings
from musikata_core.audio import gain, stream
from musikata_core.audio.decode import DecodeError

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import demo_library as demo  # noqa: E402

NULL = b"musikata_null"  # the null sink scripts/test-tier1.sh starts


@pytest.fixture
def null_output(qapp):
    """The null sink, as the engine's output."""
    for device in QMediaDevices.audioOutputs():
        if bytes(device.id().data()) == NULL:
            return lambda: device
    pytest.skip("no null output (musikata_null): tier 1's container starts one")


class Tone:
    """Opens every path as a generated song: a sine `seconds` long, which raises `error` after
    `good` blocks when given one. Remembers what it opened and closed."""

    def __init__(self, seconds=0.3, error=None, good=0, length=True):
        self.seconds_, self.error, self.good, self.length = seconds, error, good, length
        self.opened, self.closed = [], []

    def __call__(self, path, rate, channels):
        if os.path.basename(path).startswith("missing"):
            raise DecodeError(f"couldn't open {path}: gone")
        tone = self

        class Song:
            seconds = tone.seconds_ if tone.length else None

            def __init__(self):
                self.rate, self.start = rate, 0

            def seek(self, sample):
                self.start = sample

            def blocks(self, frames):
                n = int(tone.seconds_ * rate)
                t = np.arange(n) / rate
                x = (0.1 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
                for i, at in enumerate(range(self.start, n, frames)):
                    if tone.error is not None and i >= tone.good:
                        raise tone.error
                    yield np.repeat(x[at : at + frames, None], channels, axis=1)

            def close(self):
                tone.closed.append(path)

        tone.opened.append(path)
        return Song()


@pytest.fixture
def make(tmp_path, null_output):
    """Players over tmp_path, each closed after the test: make(opener=None, output=None)."""
    made = []

    def make_(opener=None, output=None, engine=None):
        if engine is None:
            engine = player.Engine(opener or player.DecodedSong, output or null_output)
        p = bridges.Player(str(tmp_path), engine)
        made.append(p)
        return p

    yield make_
    for p in made:
        p.close()


@pytest.fixture
def queued(tmp_path, null_output):
    """A player over an index of a.flac, b.flac and c.flac (opened by `opener`), closed after the
    test: queued(opener) gives the player and the songs' ids."""
    from musikata_core import db

    made = []
    index = db.Index(str(tmp_path / "musikata.db"))
    fill(index, [{"path": f"{n}.flac", "title": n} for n in "abc"])
    ids = [r[0] for r in index.read().execute("SELECT id FROM song ORDER BY path")]

    def make_(opener):
        engine = player.Engine(opener, null_output)
        p = bridges.Player(str(tmp_path), engine, read=index.read)
        made.append(p)
        return p, ids

    yield make_
    for p in made:
        p.close()
    index.close()


@pytest.fixture(autouse=True)
def no_timer_stopped_from_another_thread(qtlog):
    """Qt's word that a timer was started or stopped from a thread it doesn't live on, said in any
    test here, fails it: the playback thread touches only what lives on it (A1.3)."""
    yield
    crossed = [r.message for r in qtlog.records if "from another thread" in r.message]
    assert crossed == []


class HeardHere(QObject):
    """What an engine's signal said, heard on the GUI thread, where this lives: queued to it.
    pytest-qt's waitSignal isn't used for the engine's: its handler runs on the thread that
    emits, the playback thread, and there stops its own timeout timer, which lives on the GUI
    thread ("QObject::killTimer: Timers cannot be stopped from another thread")."""

    def __init__(self, signal):
        super().__init__()
        self.args = []
        signal.connect(self._hear, Qt.ConnectionType.QueuedConnection)

    @Slot(str)
    def _hear(self, said):
        self.args.append([said])


def heard(p):
    """What a player said, in order: the songs playing and the positions."""
    log = {"now": [], "positions": []}
    p.nowPlaying.connect(log["now"].append)
    p.positionChanged.connect(lambda: log["positions"].append(p.property("position")))
    return log


# ---------- plain pieces, no device ----------


def test_stereo_is_played_on_any_device_that_takes_it_and_mono_on_one_that_doesnt():
    assert [player.channels_for(n) for n in (0, 1, 2, 6)] == [1, 1, 2, 2]


def test_a_device_that_says_nothing_gets_float_samples_at_the_fallback_rate(qapp):
    fmt = player.output_format(QAudioDevice())
    assert fmt.sampleRate() == player.FALLBACK_RATE and fmt.channelCount() == 1
    assert fmt.sampleFormat() == QAudioFormat.SampleFormat.Float


def test_the_device_reads_the_ring_as_bytes_and_writes_nothing():
    s = stream.Stream(1000, 2, ahead=0.1)
    s.feed(np.full((10, 2), 0.5, np.float32))
    io = player.RingDevice(s)
    assert io.isSequential() and io.bytesAvailable() == 80
    assert io.read(24).data() == np.full(6, 0.5, "<f4").tobytes()  # whole frames only
    assert s.taken == 3 and io.bytesAvailable() == 56
    assert io.writeData(b"abc", 3) == -1


def test_the_device_reads_the_ring_at_the_volume_ramped_to():
    s = stream.Stream(1000, 1, ahead=0.1)
    s.feed(np.full((6, 1), 0.5, np.float32))
    volume = gain.Volume(1.0, ramp=4)
    io = player.RingDevice(s, volume)
    volume.set(0.0)
    got = np.frombuffer(io.read(24).data(), "<f4")
    assert np.allclose(got, [0.375, 0.25, 0.125, 0.0, 0.0, 0.0])


def test_what_the_device_takes_is_copied_into_the_analyzers_ring_before_the_volume():
    s = stream.Stream(1000, 1, ahead=0.1)
    s.feed(np.full((6, 1), 0.5, np.float32))
    recent = stream.Recent()
    recent.start(1000, 1)
    recent.want("cover", True)
    io = player.RingDevice(s, gain.Volume(0.0), recent)
    assert np.frombuffer(io.read(16).data(), "<f4").tolist() == [0.0] * 4  # silent: volume 0
    recent.hear(4)
    assert recent.newest(4)[:, 0].tolist() == [0.5] * 4  # the music, whatever the volume


def test_asking_an_engine_with_nothing_playing_to_pause_resume_or_stop_does_nothing(qtbot):
    engine = player.Engine(Tone())
    said = []
    engine.pausedChanged.connect(said.append)
    engine.stopped.connect(said.append)
    engine.pause()
    engine.resume()
    engine.stop()
    assert said == []


def test_the_log_says_once_a_song_that_its_stream_ran_dry_and_that_its_end_is_drained(qapp, caplog):
    """R14.1: what a song's end waits on, for a hang's log to say where it stopped: the stream
    running dry mid-song (the decoder behind the device) and for how long, and the last frame
    taken, the device left to play what it holds; each once a song, never each turn."""
    now = [100.0]
    engine = player.Engine(Tone(), monotonic=lambda: now[0])
    ring = stream.Stream(1000, 2, ahead=0.1)
    caplog.set_level(logging.INFO, logger="musikata.player")

    def turn(seconds=0.02):
        now[0] += seconds
        engine._tell_dry(ring, "/m/a.flac")

    ring.feed(np.zeros((40, 2), np.float32))
    turn()
    ring.take(60)  # 20 short: the decoder fell behind
    turn()
    ring.take(10)
    turn(0.3)
    ring.feed(np.zeros((40, 2), np.float32))
    ring.take(10)
    turn()  # flowing again
    ring.take(60)  # dry again: not told twice
    turn()
    ring.feed(np.zeros((10, 2), np.float32))
    turn()
    ring.finish()
    ring.take(60)
    turn()
    turn()
    lines = [r.getMessage() for r in caplog.records]
    assert lines == [
        "the stream of /m/a.flac ran dry 0.0 s into it: the device had nothing to play for 0.32 s",
        "/m/a.flac is decoded and taken to its end: the device plays what it holds",
    ]


def test_a_player_that_never_played_closes_at_once(tmp_path, qapp):
    p = bridges.Player(str(tmp_path), player.Engine(Tone()))
    p.close()
    assert p.property("path") == "" and p.property("playing") is False


# ---------- into the null output ----------


@pytest.mark.slow
def test_a_song_plays_to_its_end_and_its_position_moves_with_it(make, tmp_path, qtbot):
    demo.encode(str(tmp_path / "Signal Fires.flac"), "flac", 0.4, 440)
    p = make()
    log = heard(p)
    p.play("Signal Fires.flac")
    qtbot.waitUntil(lambda: p.property("path") == "Signal Fires.flac", timeout=WAIT)
    assert p.property("playing") is True and p.property("paused") is False
    assert p.property("length") == pytest.approx(0.4, abs=0.01)
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)
    assert log["now"] == ["Signal Fires.flac", ""]
    moved = [x for x in log["positions"] if x > 0]
    assert moved and moved == sorted(moved) and max(moved) > 0.2
    assert p.property("path") == "" and p.property("playing") is False
    assert p.property("position") == 0 and p.property("error") == ""


@pytest.mark.slow
def test_a_song_in_a_folder_is_played_by_its_path_under_the_root(make, tmp_path, qtbot):
    tone = Tone(0.2, length=False)
    p = make(tone)
    p.play("Lumen Drift/Glass Harbor/04 Signal Fires.flac")
    qtbot.waitUntil(lambda: p.property("path") != "", timeout=WAIT)
    assert p.property("path") == "Lumen Drift/Glass Harbor/04 Signal Fires.flac"
    assert tone.opened == [os.path.join(str(tmp_path), "Lumen Drift", "Glass Harbor",
                                        "04 Signal Fires.flac")]  # fmt: skip
    assert p.property("length") == 0  # unknown
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)
    assert tone.closed == tone.opened


@pytest.mark.slow
def test_a_paused_song_stays_where_it_is_until_it_resumes(make, qtbot):
    p = make(Tone(1.0))
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("position") > 0.1, timeout=WAIT)
    p.pause()
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    assert p.property("playing") is False and p.property("path") == "a.flac"
    at = p.property("position")
    qtbot.wait(300)  # the one fixed wait: nothing moves while paused
    assert p.property("position") == at and p.last == ""
    p.pause()  # again: nothing more
    p.resume()
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    qtbot.waitUntil(lambda: p.property("position") > at, timeout=WAIT)
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)


@pytest.mark.slow
def test_what_the_device_plays_reaches_the_analyzer_only_while_a_view_wants_it(make, qtbot):
    """A4.3, A5.5: the samples the device took, up to the place it has played, for the
    spectrum; none copied while no view draws it."""
    p = make(Tone(1.0))
    recent = p.analyzer
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("position") > 0.1, timeout=WAIT)
    assert recent.newest(64) is None  # no view: nothing copied
    recent.want("cover", True)

    def sounding():
        got = recent.newest(4096)
        return got is not None and float(np.abs(got).max()) > 0.05

    qtbot.waitUntil(sounding, timeout=WAIT)
    assert recent.newest(4096).shape[0] == 4096 and recent.rate > 0
    recent.want("cover", False)
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)


@pytest.mark.slow
def test_the_volume_reaches_the_samples_the_device_takes_and_the_next_song_keeps_it(make, qtbot):
    p = make(Tone(5.0))
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    p.setVolume(0.5)
    want = player.gain_of(0.5)
    qtbot.waitUntil(lambda: p._engine._volume.now == pytest.approx(want), timeout=WAIT)
    assert p._engine._sink.volume() == 1.0  # the sink's own stays whole: it is applied once
    p.play("b.flac")
    qtbot.waitUntil(lambda: p.property("path") == "b.flac", timeout=WAIT)
    assert p._engine._volume.now == pytest.approx(want)  # from its first sample, no ramp


@pytest.mark.slow
def test_a_song_plays_at_the_replaygain_it_was_asked_with(make, qtbot):
    p = make(Tone(5.0))
    p.play("a.flac")  # not in an index: as a song without tags, at -6 dB
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    assert p._engine._feed.heard.gain == pytest.approx(10 ** (-6 / 20))


@pytest.mark.slow
def test_songs_of_the_queue_join_in_one_stream_the_sink_never_stopped(queued, tmp_path, qtbot):
    tone = Tone(0.6)
    p, ids = queued(tone)
    seen = []  # at each song heard: the sink and stream playing it, and the place before

    def on_now(path):
        e = p._engine
        seen.append((path, e._sink, e._feed.stream if e._feed else None, last[0]))

    last = [0.0]
    p.positionChanged.connect(lambda: last.__setitem__(0, p.property("position")))
    p.nowPlaying.connect(on_now)
    p.play_songs(ids, "")
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)
    assert [s[0] for s in seen] == ["a.flac", "b.flac", "c.flac", ""]
    sinks, streams = {id(s[1]) for s in seen[1:3]}, {id(s[2]) for s in seen[1:3]}
    assert len(sinks) == len(streams) == 1  # the sink and the stream went on from song to song
    assert seen[1][2].short == 0  # and the device never found the ring empty
    assert all(s[3] >= 0.45 for s in seen[1:3])  # each heard when the last had played out
    assert [os.path.basename(x) for x in tone.opened] == ["a.flac", "b.flac", "c.flac"]
    assert tone.closed == tone.opened


def test_a_preview_plays_on_an_engine_of_its_own_while_the_queues_song_waits_paused(
    tmp_path, null_output, qtbot
):
    """R7.11 with real sinks: a preview starting pauses the queue's song where it is, plays to its
    end on a sink of its own, its ring moving, and is forgotten; Play resumes the queue's song from
    its place, and closing ends both threads."""
    from musikata_core import db

    index = db.Index(str(tmp_path / "musikata.db"))
    fill(index, [{"path": f"{n}.flac", "title": n} for n in "ab"])
    a, b = [r[0] for r in index.read().execute("SELECT id FROM song ORDER BY path")]
    song, short = Tone(4.0), Tone(0.6)
    p = bridges.Player(str(tmp_path), player.Engine(song, null_output), read=index.read,
                       preview=lambda: player.Engine(short, null_output))  # fmt: skip
    try:
        p.play_songs([a], "")
        qtbot.waitUntil(lambda: p.property("position") > 0.2, timeout=WAIT)
        previews = p.previews
        rings = []
        previews.changed.connect(
            lambda: rings.append(previews.property("states").get("review:b", {}).get("progress"))
        )
        previews.toggle("review:b", b, "")
        qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
        place = p.property("position")
        qtbot.waitUntil(lambda: previews.property("states") == {} and bool(rings), timeout=WAIT)
        assert [os.path.basename(x) for x in short.opened] == ["b.flac"]
        assert any(r is not None and 0 < r < 1 for r in rings)  # its ring went round
        assert p.property("paused") and p.property("position") == place  # waited where it was
        p.toggle()
        qtbot.waitUntil(lambda: p.property("position") > place + 0.1, timeout=WAIT)
        assert [os.path.basename(x) for x in song.opened] == ["a.flac"]  # resumed, not again
    finally:
        p.close()
        index.close()
    assert previews._thread is None and short.closed == short.opened


@pytest.mark.slow
def test_a_seek_moves_the_sound_and_the_position_follows_from_there(make, qtbot):
    p = make(Tone(4.0))
    log = heard(p)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("position") > 0.1, timeout=WAIT)
    p.seek(3.0)
    assert p.property("position") == 3.0  # at once
    since = len(log["positions"])
    qtbot.waitUntil(lambda: p.property("position") > 3.2, timeout=WAIT)
    assert min(log["positions"][since:]) >= 3.0  # never back to where it was
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)


@pytest.mark.slow
def test_a_queue_kept_across_a_restart_plays_on_from_its_place(queued, qtbot):
    """R1.8: the song cued at its place starts there when play is pressed, never from its start."""
    p, ids = queued(Tone(4.0))
    p.restore(nowplaying.State(((ids[0], False), (ids[1], False)), (0, 1), 0, 3.0, ""))
    assert p.property("position") == 3.0 and not p.property("playing")
    log = heard(p)
    p.toggle()
    qtbot.waitUntil(lambda: p.property("position") > 3.2, timeout=WAIT)
    assert min(log["positions"]) >= 3.0  # never from the start
    qtbot.waitUntil(lambda: p.property("path") == "b.flac", timeout=WAIT)


@pytest.mark.slow
def test_a_seek_into_the_last_seconds_opens_the_next_song_and_joins_it(queued, qtbot):
    tone = Tone(14.0)  # the next is opened ten seconds before the end is decoded, 2 s ahead
    p, ids = queued(tone)
    p.play_songs(ids[:2], "")
    qtbot.waitUntil(lambda: p.property("position") > 0.1, timeout=WAIT)
    assert [os.path.basename(x) for x in tone.opened] == ["a.flac"]
    p.seek(13.6)
    qtbot.waitUntil(lambda: p.property("path") == "b.flac", timeout=WAIT)
    assert [os.path.basename(x) for x in tone.opened] == ["a.flac", "b.flac"]
    assert p.property("position") < 1.0 and p.property("playing")


@pytest.mark.slow
def test_stop_stops_the_song_and_lets_go_of_it(make, qtbot):
    tone = Tone(5.0)
    p = make(tone)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    p.pause()
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    p.stop()
    qtbot.waitUntil(lambda: p.last == "stopped", timeout=WAIT)
    assert p.property("path") == "" and p.property("paused") is False
    assert tone.closed == tone.opened


@pytest.mark.slow
def test_playing_another_song_puts_it_in_place_of_the_one_playing(make, qtbot):
    tone = Tone(5.0)
    p = make(tone)
    log = heard(p)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("path") == "a.flac", timeout=WAIT)
    tone.seconds_ = 0.2
    p.play("b.flac")
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)
    assert log["now"] == ["a.flac", "b.flac", ""]
    assert [os.path.basename(x) for x in tone.closed] == ["a.flac", "b.flac"]


@pytest.mark.slow
def test_a_file_that_cant_be_played_says_why_and_nothing_plays(make, tmp_path, qtbot, caplog):
    (tmp_path / "Undertow.mp3").write_bytes(b"not audio")
    p = make()
    p.play("Undertow.mp3")
    qtbot.waitUntil(lambda: p.last == "failed", timeout=WAIT)
    assert "couldn't open" in p.property("error") and p.property("path") == ""
    assert "couldn't play" in caplog.text and "nothing plays now" in caplog.text


@pytest.mark.slow
def test_a_song_that_fails_halfway_stops_there_and_says_why(make, qtbot):
    tone = Tone(5.0, error=DecodeError("nothing in a.flac decodes"), good=150)
    p = make(tone)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    qtbot.waitUntil(lambda: p.last == "failed", timeout=WAIT)
    assert p.property("error") == "nothing in a.flac decodes" and tone.closed == tone.opened


@pytest.mark.slow
def test_a_decoder_that_breaks_stops_its_song_not_the_thread(make, qtbot, caplog):
    tone = Tone(0.3, error=RuntimeError("a bug"), good=0)
    p = make(tone)
    caplog.set_level(logging.WARNING)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.last == "failed", timeout=WAIT)
    assert p.property("error") == "decoding failed (RuntimeError)"
    assert "decoding" in caplog.text and "a bug" in caplog.text
    tone.error = None
    p.play("b.flac")  # the thread plays on
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)


@pytest.mark.slow
def test_with_no_sound_device_nothing_plays_and_it_says_so(make, qtbot):
    p = make(Tone(), output=QAudioDevice)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.last == "failed", timeout=WAIT)
    assert p.property("error") == "there is no sound device"


@pytest.mark.slow
def test_closing_while_a_song_plays_stops_it_and_ends_the_thread(make, qtbot):
    tone = Tone(5.0)
    p = make(tone)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
    thread, ended = p._thread._thread, []
    thread.finished.connect(lambda: ended.append(1), Qt.ConnectionType.DirectConnection)
    p.close()
    # ended, then deleted with its engine, on this thread (A1.3)
    assert tone.closed == tone.opened and ended == [1] and not Shiboken.isValid(thread)


# ---------- devices (R7.7, A4.6) ----------


@pytest.fixture
def second_output(qtbot, null_output):
    """A second null sink at 22.05 kHz (the first is at PulseAudio's 44.1), loaded for the test
    and unloaded after it unless the test did: (its device, a function that unloads it, and the
    outputs as an engine sees them, the second left out once unloaded).

    Qt 6.12's PulseAudio backend sees a sink come but not go: its list keeps a sink unloaded,
    and says nothing changed. So the engine is given the list with the second left out once it
    is unloaded, and Qt's signal is sent by the test; the rest, the real sink gone from under a
    real QAudioSink, is the engine's. (PulseAudio itself moves the stream whose sink went to the
    default sink, which plays it on at 44.1 kHz: at 48 it would switch to 48 for it.)"""
    if shutil.which("pactl") is None:
        pytest.skip("no pactl: tier 1's container has it")
    r = subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={SECOND.decode()}",
                        "rate=22050", "norewinds=1"], capture_output=True, text=True)  # fmt: skip
    if r.returncode != 0:
        pytest.skip(f"couldn't load a second null sink: {r.stderr.strip()}")
    module = r.stdout.strip()
    gone = []

    def unload():
        if not gone:
            gone.append(subprocess.run(["pactl", "unload-module", module], check=True))

    def found():
        return next((d for d in QMediaDevices.audioOutputs() if bytes(d.id().data()) == SECOND),
                    None)  # fmt: skip

    def outputs():
        return [
            d for d in QMediaDevices.audioOutputs() if not gone or bytes(d.id().data()) != SECOND
        ]

    try:
        qtbot.waitUntil(lambda: found() is not None, timeout=WAIT)
        yield found(), unload, outputs
    finally:
        unload()


# the second sink's name, each pytest-xdist worker's own: the workers share tier 1's PulseAudio, and
# a name two of them loaded at once would fail the second load and be unloaded from under the first
SECOND = f"musikata_second_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}".encode()


def test_the_device_chosen_is_played_on_when_it_is_there_else_the_default(null_output):
    assert player.device_id(player.chosen_output("musikata_null")) == "musikata_null"
    default = player.device_id(QMediaDevices.defaultAudioOutput())
    assert player.device_id(player.chosen_output("not-plugged-in")) == default
    assert player.device_id(player.chosen_output("")) == default


@pytest.mark.slow
def test_the_engine_plays_on_the_device_chosen_in_settings(tmp_path, qtbot, second_output):
    engine = player.Engine(Tone(5.0))
    p = bridges.Player(str(tmp_path), engine, playback=settings.Playback(device=SECOND.decode()))
    try:
        p.play("a.flac")
        qtbot.waitUntil(lambda: p.property("playing"), timeout=WAIT)
        assert player.device_id(engine._device) == SECOND.decode()
        assert engine._feed.stream.rate == 22_050
    finally:
        p.close()


@pytest.mark.slow
def test_a_device_that_goes_away_pauses_and_moves_to_the_default_from_the_same_sample(
    make, qtbot, second_output
):
    device, unload, outputs = second_output
    engine = player.Engine(Tone(3.0), lambda: device, outputs=outputs)
    p = make(engine=engine)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("position") > 0.5, timeout=WAIT)
    old_sink = engine._sink
    assert engine._feed.stream.rate == 22_050
    before = p.property("position")
    unload()
    moved = HeardHere(engine.outputChanged)
    engine._devices.audioOutputsChanged.emit()  # as Qt would
    qtbot.waitUntil(lambda: bool(moved.args), timeout=WAIT)
    qtbot.waitUntil(lambda: p.property("paused"), timeout=WAIT)
    default = QMediaDevices.defaultAudioOutput()
    assert moved.args == [[default.description()]] and engine._sink is not old_sink
    assert player.device_id(engine._device) == player.device_id(default)
    rate = default.preferredFormat().sampleRate()
    assert engine._feed.stream.rate == rate != 22_050  # resampled for it from here on
    at = engine._feed.position(0)
    assert p.property("position") == pytest.approx(at, abs=0.01)
    assert before <= at < before + 0.5  # where the old device had got to, not the ring's end
    assert not engine._started and p.property("playing") is False
    qtbot.wait(200)  # the one fixed wait: nothing plays until play is pressed
    assert engine._feed.stream.taken == 0
    p.toggle()  # play
    qtbot.waitUntil(lambda: p.property("position") > at + 0.1, timeout=WAIT)
    assert p.property("path") == "a.flac" and p.last == ""
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)


@pytest.mark.slow
def test_a_device_chosen_in_settings_takes_what_plays_at_once_from_the_same_sample(
    make, qtbot, second_output
):
    """R7.7, R13.7: the output device changed in Settings while a song plays: it goes on there,
    playing, from where the old device had got to; the default chosen again brings it back."""
    device, _unload, outputs = second_output
    engine = player.Engine(Tone(3.0), outputs=outputs)  # the default (the null sink) first
    p = make(engine=engine)
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("position") > 0.3, timeout=WAIT)
    old_sink = engine._sink
    before = p.property("position")
    moved = HeardHere(engine.outputChanged)
    p.set_playback(device=player.device_id(device))
    qtbot.waitUntil(lambda: bool(moved.args), timeout=WAIT)
    assert moved.args == [[device.description()]] and engine._sink is not old_sink
    assert player.device_id(engine._device) == player.device_id(device)
    at = engine._feed.position(0)
    assert before <= at < before + 0.5  # where the old device had got to
    assert engine._started and p.property("playing")  # still playing: nothing to press
    qtbot.waitUntil(lambda: p.property("position") > at + 0.1, timeout=WAIT)
    back = HeardHere(engine.outputChanged)
    p.set_playback(device=None)
    qtbot.waitUntil(lambda: bool(back.args), timeout=WAIT)
    assert back.args == [[QMediaDevices.defaultAudioOutput().description()]]
    assert p.playback.device is None
    qtbot.waitUntil(lambda: p.last == "ended", timeout=WAIT)


@pytest.mark.slow
def test_another_device_going_away_changes_nothing(make, qtbot, second_output):
    _, unload, outputs = second_output
    p = make(engine=player.Engine(Tone(3.0), outputs=outputs))  # on the null sink, the default
    p.play("a.flac")
    qtbot.waitUntil(lambda: p.property("position") > 0.2, timeout=WAIT)
    sink = p._engine._sink
    said = []
    p._engine.outputChanged.connect(said.append)
    unload()
    p._engine._devices.audioOutputsChanged.emit()
    qtbot.wait(200)  # the one fixed wait: the engine hears the list change, and nothing comes of it
    assert said == [] and p._engine._sink is sink and p.property("playing")


# ---------- --play FILE: the builds' start test ----------


def test_play_once_plays_the_file_and_says_how_it_ended(make, tmp_path, qtbot):
    tone = Tone()
    p = make(tone)
    done = []
    once = app.PlayOnce(p, str(tmp_path / "elsewhere" / "a.flac"), lambda: done.append(1))
    qtbot.waitUntil(lambda: done == [1], timeout=WAIT)
    assert (once.last, once.error) == ("ended", "")
    assert tone.opened == [str(tmp_path / "elsewhere" / "a.flac")]


def test_play_once_of_a_file_that_cant_play_says_why(make, tmp_path, qtbot):
    p = make(Tone())
    done = []
    once = app.PlayOnce(p, str(tmp_path / "missing.flac"), lambda: done.append(1))
    qtbot.waitUntil(lambda: done == [1], timeout=WAIT)
    assert once.last == "failed" and once.error.startswith("couldn't open")


def test_decoding_through_reads_every_block_and_closes_the_song():
    tone = Tone(0.25)
    assert app.decode_through("a.flac", tone) == pytest.approx(0.25, abs=1 / 48_000)
    assert tone.closed == ["a.flac"]
    with pytest.raises(DecodeError):
        app.decode_through("missing.flac", tone)


@pytest.mark.slow
def test_play_once_with_no_sound_device_decodes_the_file_instead(make, qtbot):
    tone = Tone(0.25)
    p = make(tone, output=QAudioDevice)
    done = []
    once = app.PlayOnce(p, "a.flac", lambda: done.append(1), opener=tone)
    qtbot.waitUntil(lambda: done == [1], timeout=WAIT)
    assert (once.last, once.error) == ("failed", player.NO_DEVICE)
    assert once.decoded == pytest.approx(0.25, abs=1 / 48_000)
    once = app.PlayOnce(p, "missing.flac", lambda: done.append(2), opener=tone)
    qtbot.waitUntil(lambda: done == [1, 2], timeout=WAIT)
    assert once.decoded is None and once.error.startswith("there is no sound device, and couldn't")


@pytest.mark.slow
def test_play_starts_musikata_plays_a_file_to_its_end_and_quits(tmp_path, null_output):
    """`python -m musikata --play FILE`, as each build's start test runs it: the window, the scan
    of the root, and the file decoded by PyAV and played to its end; the null sink is the only
    device, so the default."""
    root = tmp_path / "Music"
    root.mkdir()
    song = root / "tone.mp3"
    demo.encode(str(song), "mp3", 0.5, 440)
    path = os.pathsep.join(
        p for p in (os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH")) if p
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path),
               MUSIKATA_DATA=str(tmp_path / "data"), PYTHONPATH=path)  # fmt: skip
    r = subprocess.run([sys.executable, "-m", "musikata", "--root", str(root), "--play", str(song)],
                       env=env, capture_output=True, text=True, timeout=120)  # fmt: skip
    assert (r.returncode, r.stdout) == (0, f"{song}: played to its end\n"), r.stderr
    assert "added=1" in r.stderr  # the scan ran, in the worker processes
    # the App log follows the song to its end and the app through its close (R14.1), each once,
    # so a run that hangs says where it stopped
    said = [line.split(": ", 1)[-1] for line in r.stderr.splitlines()]
    steps = [f"playing {song} on ", f"{song} is decoded and taken to its end",
             f"played {song} to its end", f"--play: {song} ended; quitting", "closing MusiKata",
             "closing the windows", "closing the player", "closing the library",
             "closing the index", "closed"]  # fmt: skip
    found = [next(i for i, line in enumerate(said) if line.startswith(s)) for s in steps]
    assert found == sorted(found), r.stderr
    assert sum(line.startswith(f"playing {song} on ") for line in said) == 1


# MusiKata as `python -m musikata` runs it, its QGuiApplication saying which Python frames are under
# the Quit event Qt sends it as quitting begins, before the windows close
QUIT_SEEN = """
import sys, traceback
from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QGuiApplication
from musikata import app


class Quits(QObject):  # a filter: it has returned before Qt runs what an event asks
    def eventFilter(self, watched, e):
        if e.type() == QEvent.Type.Quit:
            print("quit under", [f.name for f in traceback.extract_stack()[:-1]], flush=True)
        return False


class Seen(QGuiApplication):
    def __init__(self, argv):
        super().__init__(argv)
        self.quits = Quits()
        self.installEventFilter(self.quits)


app.QGuiApplication = Seen
sys.exit(app.main(sys.argv[1:]))
"""


@pytest.mark.slow
def test_play_quits_from_the_event_loop_never_from_inside_the_players_signal(tmp_path):
    """--play's quit is queued to the event loop: made from the Player's signal (`PlayOnce`), the
    GIL held, it froze MusiKata on macOS 1 run in 40, Cocoa's quit waiting on Qt Quick's render
    thread while that waited on the GIL (src/musikata/windows.py)."""
    root = tmp_path / "Music"
    root.mkdir()
    song = root / "tone.mp3"
    demo.encode(str(song), "mp3", 0.3, 440)
    path = os.pathsep.join(
        p for p in (os.path.join(ROOT, "src"), os.environ.get("PYTHONPATH")) if p
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path),
               MUSIKATA_DATA=str(tmp_path / "data"), PYTHONPATH=path)  # fmt: skip
    r = subprocess.run([sys.executable, "-c", QUIT_SEEN, "--root", str(root), "--play", str(song)],
                       env=env, capture_output=True, text=True, timeout=120)  # fmt: skip
    # played into the null sink, or decoded to its end where there is no sound device
    assert r.returncode in (0, app.NO_DEVICE_STATUS), r.stdout + r.stderr
    quits = [line for line in r.stdout.splitlines() if line.startswith("quit under")]
    assert quits == ["quit under ['<module>', 'main']"], r.stdout  # app.exec(), and nothing else


# ---------- the Songs list ----------


def test_the_song_playing_is_marked_in_the_songs_list(tmp_path, qtbot):
    from musikata_core import db

    index = db.Index(str(tmp_path / "musikata.db"))
    fill(index, [{"path": "a.flac", "title": "A"}, {"path": "b.flac", "title": "B"}])
    songs = models.SongsModel(index.read)
    songs.reload()
    role = models.PLAYING
    assert songs.roleNames()[role].data() == b"playing"
    marked = []
    songs.dataChanged.connect(lambda a, b, roles: marked.append((a.row(), b.row(), list(roles))))
    songs.set_playing("b.flac")
    songs.set_playing("b.flac")  # the same again: nothing
    assert marked == [(0, 1, [role])]
    assert [songs.data(songs.index(i), role) for i in (0, 1)] == [False, True]
    assert songs.data(songs.index(5), role) is None
    index.close()


@pytest.mark.slow
def test_double_clicking_a_song_plays_it_and_marks_its_row(tmp_path, qtbot, null_output):
    root = tmp_path / "Music"
    root.mkdir()
    tone = Tone(5.0)
    shell = app.load(str(root), {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)},
                     FakeClock(), playback=lambda: player.Engine(tone, null_output))  # fmt: skip
    try:
        fill(shell.index, [{"path": "a.flac", "title": "A"}, {"path": "b.flac", "title": "B"}])
        shell.library.songs.reload()
        shell.library.show("songs")
        shell.window.show()
        qtbot.waitExposed(shell.window, timeout=WAIT)
        rows = shell.window.findChild(QQuickItem, "songs")

        def drawn():  # the rows' delegates, made as the list is laid out
            return [r.property("path") for r in rows.property("contentItem").childItems()]

        def title_colour(path):
            row = next(r for r in rows.property("contentItem").childItems()
                       if r.property("path") == path)  # fmt: skip
            title = row.property("title")
            return next(t.property("color").name() for t in row.childItems()
                        if t.property("text") == title)  # fmt: skip

        qtbot.waitUntil(lambda: "b.flac" in drawn(), timeout=WAIT)
        at = rows.mapToScene(QPointF(200, 36 + 18)).toPoint()  # the second row's middle
        QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)
        qtbot.waitUntil(lambda: shell.player.property("path") == "b.flac", timeout=WAIT)
        assert tone.opened == [os.path.join(str(root), "b.flac")]
        songs = shell.library.songs
        assert [songs.data(songs.index(i), models.PLAYING) for i in (0, 1)] == [False, True]
        qtbot.waitUntil(
            lambda: title_colour("b.flac") == palettes.of(settings.PALETTE)["dark"]["accentHi"],
            timeout=WAIT,
        )  # accentHi
        assert title_colour("a.flac") == "#eceef4"  # text
    finally:
        shell.close()
    assert tone.closed == tone.opened


# A QAudioSink made takes Qt's connection locks with the GIL held, so the engine has its sinks made
# on the GUI thread (player.Sinks): here the playback thread asks for one while every lock is held
# by a thread that waits on the GIL (tests/locks.py), as the GUI thread may hold one; it waits for
# the GUI thread without the GIL, and the sink comes once the locks are let go. Made on the
# playback thread itself, as it once was, it never came.
SINK = """
from PySide6.QtCore import QCoreApplication, QThread
from PySide6.QtGui import QGuiApplication
from PySide6.QtMultimedia import QMediaDevices
from musikata import player
app = QGuiApplication([])
device = QMediaDevices.defaultAudioOutput()
if device.isNull():
    print("no device")
    raise SystemExit(0)
fmt = player.output_format(device)
sinks = player.Sinks()
made = []
kept, holders = hold(1.0)
def playback():
    sink = sinks.make(device, fmt)
    made.append(sink is not None and sink.thread() is QThread.currentThread())
t = threading.Thread(target=playback)
t.start()
for h in holders:
    h.join()
while t.is_alive():
    QCoreApplication.processEvents()
    t.join(0.01)
print("made" if made == [True] else made)
"""


@pytest.mark.slow
def test_a_sink_is_made_on_the_gui_thread_so_opening_a_song_never_deadlocks():
    import locks

    done = locks.run(SINK)
    assert done is not None, "making a sink deadlocked with a thread holding Qt's lock"
    if done.stdout.strip() == "no device":
        pytest.skip("no sound device: tier 1's container has PulseAudio's null sink")
    assert done.returncode == 0 and done.stdout.strip() == "made", done.stderr


# PySide calls a sender's connectNotify with the GIL held, after Qt has connected without it, and
# QMediaDevices' connects it to Qt's own list of devices, under Qt's connection locks: so the
# engine watches the devices from its making, on the GUI thread. Here engines' threads start, and
# run their setup, while every lock is held over and over by threads that wait on the GIL
# (tests/locks.py, keep_holding); setup's own connects wait without the GIL, and each returns.
# Connected in setup, as they once were, the devices' connectNotify waited on a lock with the GIL
# held and never returned, in about half the engines: six make a pass without the fix unlikely.
SETUP = """
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from musikata import player
app = QGuiApplication([])
engines = [player.Engine() for _ in range(6)]
threads = [player.PlaybackThread(engine) for engine in engines]
ready = []
for engine in engines:
    ready.append(threading.Event())
    after_setup = Qt.ConnectionType.DirectConnection  # on the engine's thread, after its setup
    engine.thread().started.connect(ready[-1].set, after_setup)
stop, holders = keep_holding()
for playback in threads:
    playback.start()
done = all(r.wait(10) for r in ready)
stop.set()
for h in holders:
    h.join()
print("set up" if done else "not set up")
for playback in threads:
    playback.close()
"""


@pytest.mark.slow
def test_the_devices_are_watched_from_the_gui_thread_so_the_engines_setup_never_deadlocks():
    import locks

    done = locks.run(SETUP)
    assert done is not None, "the engine's setup deadlocked with threads holding Qt's locks"
    assert done.returncode == 0 and done.stdout.strip() == "set up", done.stderr


def test_a_sink_asked_for_once_closed_is_none_and_one_asked_on_the_gui_thread_is_made_there(qapp):
    sinks = player.Sinks()
    device, fmt = QAudioDevice(), QAudioFormat()
    made = sinks.make(device, fmt)
    assert made is not None and made.thread() is sinks.thread()
    Shiboken.delete(made)
    sinks.close()
    assert sinks.make(device, fmt) is None
    Shiboken.delete(sinks)
