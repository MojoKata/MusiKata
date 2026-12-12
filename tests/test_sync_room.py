"""The room rule (src/musikata_core/sync/room.py; A8.16, R20.19): the floor on disks of 10 GB, 50 GB
(where 10 % and 5 GB meet) and 2 TB; free space at, just above and just below it; a size exactly
the room left, and a byte more; one larger than all the room there is; the texts "212 GB needed,
180 GB free", sizes written as the root card writes them.

Why: pairing an empty folder, and later each file sync takes, stops before the disk is filled
past what the system needs; a floor off by one fills a disk to the last byte (testing.md,
"Shapes": `sync.room`)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from musikata.models import size_text as card_size_text
from musikata_core.sync import room

GB = room.GB


@pytest.mark.parametrize(
    ("disk", "floor"),
    [
        (10 * GB, 1 * GB),  # 10 %
        (50 * GB, 5 * GB),  # where 10 % and 5 GB meet
        (50 * GB - 10, 5 * GB - 1),  # just below: 10 %, rounded down
        (50 * GB + 10, 5 * GB),  # just above: 5 GB
        (2000 * GB, 5 * GB),  # 5 GB, as 10 % would be 200 GB
        (0, 0),
        (9, 0),
    ],
)
def test_the_floor_is_the_lesser_of_10_percent_and_5_gb(disk, floor):
    assert room.floor(disk) == floor


@pytest.mark.parametrize("disk", [10 * GB, 50 * GB, 2000 * GB])
@pytest.mark.parametrize(("above", "fits"), [(0, True), (1, True), (-1, False)])
def test_free_space_at_just_above_and_just_below_the_floor(disk, above, fits):
    """Shapes: free space at, just above and just below the floor; a size exactly the room left
    (fits), and a byte more (doesn't)."""
    size = 3 * GB
    free = size + room.floor(disk) + above
    assert room.fits(size, disk, free) is fits
    assert room.short_by(size, disk, free) == (0 if fits else 1)
    left = free - room.floor(disk)
    assert room.fits(left, disk, free) is (left >= 0)
    assert not room.fits(left + 1, disk, free)


def test_a_size_larger_than_all_the_room_there_is():
    disk = 50 * GB
    assert not room.fits(60 * GB, disk, disk)
    assert room.short_by(60 * GB, disk, disk) == 60 * GB - (disk - 5 * GB)
    assert room.fits(0, disk, 5 * GB) and not room.fits(0, disk, 5 * GB - 1)
    assert room.short_by(0, disk, 0) == 5 * GB  # a disk under its floor: short by the gap
    assert room.short_by(0, disk, 5 * GB) == 0


@pytest.mark.parametrize("bad", [-1, 1.5, "1", None, True])
def test_a_size_that_isnt_bytes_is_refused(bad):
    """Shapes: sizes negative or not whole numbers (MusiKata's own mistake: refused)."""
    for call in (
        lambda: room.floor(bad),
        lambda: room.fits(bad, GB, GB),
        lambda: room.fits(0, bad, GB),
        lambda: room.short_by(0, GB, bad),
    ):
        with pytest.raises(ValueError):
            call()


def test_the_texts():
    """R20.11: the size needed beside the free space, in the card's units."""
    assert room.needed_text(212 * GB, 180 * GB) == "212 GB needed, 180 GB free"
    assert room.needed_text(212 * GB, 640 * GB) == "212 GB needed, 640 GB free"
    assert room.needed_text(9_800_000_000, 412_000_000) == "9.8 GB needed, 412 MB free"
    assert room.needed_text(0, 3_000) == "0 bytes needed, 3.0 KB free"


@given(st.integers(0, 2**53))
def test_sizes_are_written_as_the_root_card_writes_them(n):
    """The app's package keeps its own `size_text` (musikata.models); room's says the same."""
    assert room.size_text(n) == card_size_text(n)
