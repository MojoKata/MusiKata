"""Rotate palette's turns (src/musikata/rotation.py; R6.2.4): which palette shows at a time, by how
often, how the next is picked, and the palette and time the rotation started from.

Why: nothing is written as a palette takes its turn, so what shows after a restart, a night's sleep
or an autumn's extra hour is this arithmetic's alone, and a slip in it shows once a year or only
past midnight."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from musikata import rotation
from musikata_core import settings

CHICAGO = ZoneInfo("America/Chicago")
KOLKATA = ZoneInfo("Asia/Kolkata")  # UTC+5:30: its hours strike on UTC's half hours
NOON = datetime(2026, 12, 19, 12, 10, tzinfo=CHICAGO)
EVERY = settings.PALETTES


def look(rotate="hourly", pick="cycle", palette="ember", since=NOON):
    return {"palette": palette, "palette_rotate": rotate, "palette_next": pick,
            "palette_since": settings.time_text(since) if since else None}  # fmt: skip


def shown(minutes, zone=CHICAGO, **more):
    return rotation.shown(look(**more), NOON + timedelta(minutes=minutes), zone)


def test_never_shows_the_palette_kept_however_long_it_has_been():
    assert shown(60 * 24 * 400, rotate="never") == "ember"
    assert rotation.shown({}, NOON) == "ember"  # an older MusiKata's file


def test_hourly_turns_as_the_clock_strikes_not_an_hour_after_it_was_chosen():
    assert [shown(m) for m in (0, 49, 50, 109, 110)] == ["ember", "ember", "neon", "neon", "ocean"]


def test_daily_turns_at_the_computers_midnight():
    evening = NOON.replace(hour=23, minute=59)  # Dec 20 in UTC already
    late = look("daily", since=evening)
    assert rotation.shown(late, evening, CHICAGO) == "ember"
    assert rotation.shown(late, evening + timedelta(minutes=1), CHICAGO) == "neon"
    assert rotation.shown(late, evening + timedelta(hours=23), CHICAGO) == "neon"
    assert rotation.shown(late, evening + timedelta(days=7), CHICAGO) == EVERY[7]


def test_cycle_goes_through_the_pickers_order_from_the_one_chosen_and_round_again():
    assert shown(60, palette="mono") == "ember"
    hours = [shown(60 * h, palette="cobalt") for h in range(len(EVERY) + 1)]
    at = EVERY.index("cobalt")
    assert hours == [*EVERY[at:], *EVERY[:at], "cobalt"]


@pytest.mark.parametrize("start", EVERY)
def test_random_shows_every_palette_before_any_comes_again_and_never_one_twice_running(start):
    n = len(EVERY)
    hours = [shown(60 * h, pick="random", palette=start) for h in range(n * 40)]
    assert hours[0] == start
    for deal in range(40):
        assert sorted(hours[deal * n : (deal + 1) * n]) == sorted(EVERY), deal
    assert all(a != b for a, b in zip(hours, hours[1:], strict=False))
    assert hours[:n] != hours[n : 2 * n] and tuple(hours[n : 2 * n]) != EVERY


def test_random_is_the_same_each_time_it_is_asked_and_another_when_started_at_another_time():
    def day(since):
        return [rotation.shown(look(pick="random", since=since), since + timedelta(hours=h), UTC)
                for h in range(len(EVERY))]  # fmt: skip

    assert day(NOON) == day(NOON)
    assert day(NOON) != day(NOON + timedelta(hours=1))


def test_the_hour_the_clock_goes_through_twice_is_two_turns_and_the_one_it_skips_none():
    autumn = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)  # 12:30 AM in Chicago, daylight time
    passed = [rotation.turns("hourly", autumn, autumn + timedelta(hours=h), CHICAGO)
              for h in range(4)]  # fmt: skip
    assert passed == [0, 1, 2, 3]
    spring = datetime(2026, 3, 8, 7, 30, tzinfo=UTC)  # 1:30 AM, half an hour before 3 AM
    assert rotation.turns("hourly", spring, spring + timedelta(hours=1), CHICAGO) == 1
    assert rotation.turns("daily", autumn, autumn + timedelta(hours=24), CHICAGO) == 0  # 25 hours
    assert rotation.turns("daily", autumn, autumn + timedelta(hours=25), CHICAGO) == 1


def test_a_zone_half_an_hour_off_turns_as_its_own_clock_strikes():
    start = datetime(2026, 12, 19, 10, 20, tzinfo=KOLKATA)
    assert rotation.turns("hourly", start, start + timedelta(minutes=39), KOLKATA) == 0
    assert rotation.turns("hourly", start, start + timedelta(minutes=40), KOLKATA) == 1
    assert rotation.wait(start.replace(minute=59, second=30), KOLKATA) == pytest.approx(30)


def test_a_clock_set_back_before_the_start_shows_the_palette_it_started_from():
    assert shown(-60 * 24 * 3) == "ember"
    assert rotation.turns("daily", NOON, NOON - timedelta(days=3), CHICAGO) == 0


def test_a_rotation_typed_into_the_file_with_no_start_still_turns():
    typed = look(since=None)
    first, second = (rotation.shown(typed, NOON + timedelta(hours=h), CHICAGO) for h in (0, 1))
    assert EVERY.index(second) == (EVERY.index(first) + 1) % len(EVERY)


def test_a_change_goes_on_from_what_shows_and_keeps_when_it_was():
    now, when = NOON + timedelta(hours=3), settings.time_text(NOON + timedelta(hours=3))
    turning, still = look(), look("never", since=None)
    assert rotation.started(still, "ember", {"palette": "volt"}, now) == {"palette": "volt"}
    assert rotation.started(still, "ember", {"palette_rotate": "daily"}, now) == {
        "palette": "ember", "palette_rotate": "daily", "palette_since": when}  # fmt: skip
    assert rotation.started(turning, "twilight", {"palette": "volt"}, now) == {
        "palette": "volt", "palette_since": when}  # fmt: skip
    assert rotation.started(turning, "twilight", {"palette_next": "random"}, now) == {
        "palette": "twilight", "palette_next": "random", "palette_since": when}  # fmt: skip
    assert rotation.started(turning, "twilight", {"palette_rotate": "never"}, now) == {
        "palette": "twilight", "palette_rotate": "never"}  # fmt: skip


def test_the_clock_is_looked_at_again_on_the_hour_and_within_a_minute():
    assert rotation.wait(NOON, CHICAGO) == 60
    assert rotation.wait(NOON.replace(minute=59, second=45), CHICAGO) == pytest.approx(15)
    assert rotation.wait(NOON.replace(minute=0), CHICAGO) == 60
