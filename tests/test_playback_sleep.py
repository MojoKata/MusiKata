"""The sleep timer's arithmetic (src/musikata_core/audio/sleep.py; R7.10): a number of minutes
counted down on a clock the test moves, the fade's curve over the last 30 seconds, Custom…'s
minutes, and where the end of a song or an album is in what plays.

Why: the sleep timer is used by someone falling asleep, who won't see it fail. One that ends late
plays all night; one whose fade jumps or doesn't reach silence wakes them; one that misreads the
album's end stops mid-album or never."""

import pytest
from fakes import FakeClock
from hypothesis import given
from hypothesis import strategies as st

from musikata_core.audio import sleep
from musikata_core.audio.sleep import ALBUM, FADE, SONG, TIMED, Choice, SleepTimer


def test_the_fade_is_whole_until_its_last_30_seconds_then_falls_to_nothing_at_the_end():
    assert sleep.fade_gain(None) == 1.0  # the time not known: no fade
    assert sleep.fade_gain(3600.0) == sleep.fade_gain(FADE) == 1.0
    assert sleep.fade_gain(0.0) == sleep.fade_gain(-1.0) == 0.0
    assert sleep.fade_gain(FADE / 2) == pytest.approx(10 ** (sleep.FLOOR_DB / 2 / 20))  # -30 dB
    assert sleep.fade_gain(0.001) < 10 ** (sleep.FLOOR_DB / 20) * 1.01  # at the floor by the end


@given(st.floats(min_value=0.0, max_value=FADE), st.floats(min_value=0.0, max_value=FADE))
def test_the_fade_only_ever_falls_as_the_end_nears(a, b):
    near, far = sorted((a, b))
    assert 0.0 <= sleep.fade_gain(near) <= sleep.fade_gain(far) <= 1.0


def test_the_fade_falls_evenly_in_decibels_so_no_step_of_it_is_a_jump():
    import math

    steps = [sleep.fade_gain(FADE - i * sleep.STEP) for i in range(1, int(FADE / sleep.STEP))]
    falls = [20 * math.log10(b / a) for a, b in zip(steps, steps[1:], strict=False)]
    assert all(f == pytest.approx(falls[0]) for f in falls)  # each step the same in dB
    assert -0.25 < falls[0] < 0  # a fifth of a dB a step: no zipper, no jump


@pytest.mark.parametrize(
    "text, minutes",
    [
        ("90", 90), (" 45 ", 45), ("1", 1), ("720", 720), ("007", 7),
        ("0", None), ("721", None), ("", None), ("  ", None), ("1.5", None), ("-5", None),
        ("+5", None), ("ninety", None), ("٩٠", None), ("90 min", None),
    ],
)  # fmt: skip
def test_custom_takes_whole_minutes_from_one_to_twelve_hours(text, minutes):
    assert sleep.custom_minutes(text) == minutes


@given(st.text())
def test_custom_never_fails_whatever_is_typed(text):
    minutes = sleep.custom_minutes(text)
    assert minutes is None or sleep.LEAST <= minutes <= sleep.MOST


def test_minutes_count_down_on_the_clock_and_are_due_at_their_end():
    clock = FakeClock()
    timer = SleepTimer(clock)
    assert not timer.running and timer.left() is None and timer.gain() == 1.0
    assert not timer.due()
    timer.start(Choice(TIMED, 15))
    assert timer.running and timer.left() == 900.0 and timer.gain() == 1.0
    clock.advance(seconds=870)
    assert timer.left() == FADE and timer.gain() == 1.0 and not timer.due()
    clock.advance(seconds=15)
    assert timer.gain() == pytest.approx(sleep.fade_gain(15.0))
    clock.advance(seconds=15)
    assert timer.due() and timer.left() == 0.0 and timer.gain() == 0.0
    clock.advance(seconds=60)
    assert timer.left() == 0.0  # never below


def test_a_timer_started_again_runs_from_then_and_off_stops_it():
    clock = FakeClock()
    timer = SleepTimer(clock)
    timer.start(Choice(TIMED, 30))
    clock.advance(minutes=20)
    timer.start(Choice(TIMED, 30))
    assert timer.left() == 1800.0
    timer.start(Choice(TIMED, 30), left=1420.0)  # shown part way (the tour's)
    assert timer.left() == 1420.0
    timer.cancel()
    assert not timer.running and timer.left() is None and not timer.due()


def test_a_song_or_album_timer_has_the_time_left_in_what_plays_and_is_never_due_on_the_clock():
    clock = FakeClock()
    timer = SleepTimer(clock)
    timer.start(Choice(SONG))
    assert timer.left(200.0) == 200.0 and timer.left(None) is None and timer.left(-3.0) == 0.0
    assert timer.gain(10.0) == sleep.fade_gain(10.0)
    clock.advance(hours=5)
    assert not timer.due() and timer.wait() == 1.0
    timer.start(Choice(ALBUM))
    assert timer.left(42.0) == 42.0


def test_a_timer_of_minutes_is_looked_at_again_as_its_shown_second_changes_and_while_it_fades():
    clock = FakeClock()
    timer = SleepTimer(clock)
    assert timer.wait() == 1.0  # none runs
    timer.start(Choice(TIMED, 15))
    assert timer.wait() == 1.0  # 900 s: 15:00 until 899
    clock.advance(seconds=0.25)
    assert timer.wait() == pytest.approx(0.75)  # 899.75 shows 15:00 until 899
    timer.start(Choice(TIMED, 1), left=30.5)
    assert timer.wait() == pytest.approx(0.5)  # the fade starts in half a second
    clock.advance(seconds=0.5)
    assert timer.wait() == sleep.STEP


def test_an_albums_end_is_the_run_of_its_songs_from_the_one_playing():
    assert sleep.album_run(7, [7, 7, 8, 7]) == 2  # the album's last songs, then another
    assert sleep.album_run(7, [7, 7]) == 2  # to the queue's end
    assert sleep.album_run(7, [8, 7]) == 0  # a shuffled queue's: its song alone
    assert sleep.album_run(7, []) == 0
    assert sleep.album_run(None, [None, None]) == 0  # a song on no album: an album of one


def test_the_time_left_in_what_plays_is_the_song_left_and_the_songs_after_it():
    assert sleep.play_left(200.0, 50.0, []) == 150.0
    assert sleep.play_left(200.0, 50.0, [100.0, 60.0]) == 310.0
    assert sleep.play_left(200.0, 250.0, []) == 0.0  # past its length as the index has it
    assert sleep.play_left(0.0, 0.0, []) is None  # a length not known
    assert sleep.play_left(200.0, 0.0, [None]) is None
    assert sleep.play_left(200.0, 0.0, [0.0]) is None
