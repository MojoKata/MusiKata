"""Rotate palette (R6.2.4, Settings › Appearance, R13.8): which palette shows now, from the one it
started at, when that was, how often the next takes its turn (hourly, on the hour; daily, at
midnight, both by this computer's clock) and how it is picked (random or cycle).

Worked out from the clock each time, never counted: nothing is written as a palette takes its turn,
and the turns that passed while MusiKata was closed or the computer slept have passed. Cycle goes
through the picker's order. Random deals every palette once before any comes again, in an order
drawn from when the rotation started, so that it is the same each time it is asked.

Plain functions over the appearance settings' values (settings.shared_values) and a time; the
bridge (musikata.preferences) asks `shown` as each hour turns (`wait`) and keeps what `started`
gives when the user changes any of it."""

from __future__ import annotations

import random
from collections.abc import Mapping
from datetime import UTC, datetime, tzinfo

from musikata_core import settings

HOUR = 3600
LONGEST = 60.0  # the seconds between two looks at the clock at most: it may be set, or sleep
KEYS = ("appearance.palette", "appearance.palette_rotate", "appearance.palette_next")


def _hours(when: datetime, zone: tzinfo | None) -> float:
    """The hours from 1970 to `when`, whole as the clock on the wall strikes one: a zone half an
    hour off is too, and an hour the clock goes through twice in autumn is two."""
    offset = when.astimezone(zone).utcoffset()
    assert offset is not None  # an aware time has one
    return (when.timestamp() + offset.total_seconds() % HOUR) / HOUR


def turns(rotate: str, since: datetime, now: datetime, zone: tzinfo | None = None) -> int:
    """How many times the palette has changed from `since` to `now`: the hours struck or the
    midnights passed in `zone` (None: the computer's own); none when the clock was set back
    before `since`."""
    if rotate == "hourly":
        passed = int(_hours(now, zone)) - int(_hours(since, zone))
    elif rotate == "daily":
        days = (w.astimezone(zone).date().toordinal() for w in (now, since))
        passed = next(days) - next(days)
    else:
        return 0
    return max(0, passed)


def _dealt(start: str, seed: str, deal: int) -> list[str]:
    """Random's order for the `deal`th time through the palettes: the first begins with `start`;
    each later one never with the palette the one before it ended with."""

    def shuffled(number: int, names: list[str]) -> list[str]:
        random.Random(f"{seed} {number}").shuffle(names)
        return names

    if deal == 0:
        return [start, *shuffled(0, [p for p in settings.PALETTES if p != start])]
    order = shuffled(deal, list(settings.PALETTES))
    # the one before as dealt: its first two changing places leaves its last where it was
    before = _dealt(start, seed, 0) if deal == 1 else shuffled(deal - 1, list(settings.PALETTES))
    if order[0] == before[-1]:
        order[0], order[1] = order[1], order[0]
    return order


def shown(look: Mapping[str, object], now: datetime, zone: tzinfo | None = None) -> str:
    """The palette that shows `now`, by the appearance settings `look`."""
    start = str(look.get("palette", settings.PALETTE))
    rotate = str(look.get("palette_rotate", settings.PALETTE_ROTATE))
    if rotate not in ("hourly", "daily") or start not in settings.PALETTES:
        return start
    kept = look.get("palette_since")  # none, with a hand-edited file's rotation: from 1970
    since = datetime.fromisoformat(str(kept)) if kept else datetime.fromtimestamp(0, UTC)
    passed, count = turns(rotate, since, now, zone), len(settings.PALETTES)
    if look.get("palette_next", settings.PALETTE_NEXT) == "cycle":
        return settings.PALETTES[(settings.PALETTES.index(start) + passed) % count]
    return _dealt(start, str(kept), passed // count)[passed % count]


def started(
    look: Mapping[str, object], showing: str, fields: Mapping[str, object], now: datetime
) -> dict[str, object]:
    """What is kept when the user changes `fields` (a palette chosen, how often, how the next is
    picked) with `showing` on the screen: that palette stays, or the one chosen shows, until the
    next turn, and the rotation goes on from it."""
    kept = {"palette": showing, **fields}
    if {**look, **fields}.get("palette_rotate", settings.PALETTE_ROTATE) != "never":
        kept["palette_since"] = settings.time_text(now)
    return kept


def wait(now: datetime, zone: tzinfo | None = None) -> float:
    """The seconds until the clock is looked at again: to the next hour, which midnight is one of,
    LONGEST at most."""
    return min(LONGEST, (1 - _hours(now, zone) % 1) * HOUR)
