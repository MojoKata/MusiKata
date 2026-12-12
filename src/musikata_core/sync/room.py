"""The room rule (A8.16, R20.19): the free space a disk keeps, the smaller of 10 % of the disk and
5 GB, and whether a size fits above it. Plain numbers in bytes, no disk asked: the edge asks the
system for a disk's size and free space and passes them in.

    floor(2_000_000_000_000)             # 5_000_000_000: 5 GB, as 10 % would be 200 GB
    fits(212e9, disk, free)              # the free space less the size stays at or above the floor
    short_by(212e9, disk, free)          # how much more room the size needs (0 when it fits)
    needed_text(212e9, 180e9)            # "212 GB needed, 180 GB free"

Pairing an empty folder (A8.8) asks `fits` of the whole library's size on the newcomer's disk; a
file taken by sync asks it of the file's size (#179 builds that part). Sizes are written as the root
card writes them (`musikata.models.size_text`: powers of 1000, "9.8 GB", "212 GB"), and a gigabyte
here is 10^9 bytes, as there."""

from __future__ import annotations

GB = 1_000_000_000
MOST_FLOOR = 5 * GB  # the floor never asks more than 5 GB to stay free
SHARE = 10  # ... nor more than a tenth of the disk


def _sizes(*sizes: int) -> None:
    for n in sizes:
        if type(n) is not int or n < 0:
            raise ValueError(f"a size in bytes, 0 or more: {n!r}")


def floor(disk: int) -> int:
    """The free space a disk of `disk` bytes keeps: the smaller of 10 % of it and 5 GB (A8.16).
    ValueError for a size that isn't a whole number of bytes, 0 or more."""
    _sizes(disk)
    return min(disk // SHARE, MOST_FLOOR)


def fits(size: int, disk: int, free: int) -> bool:
    """Whether `size` bytes fit a disk of `disk` bytes with `free` free: the free space less the
    size stays at or above the floor."""
    _sizes(size, disk, free)
    return free - size >= floor(disk)


def short_by(size: int, disk: int, free: int) -> int:
    """How many more bytes of room `size` needs: the size less the free space above the floor
    (what the card says while sync is stopped for room, A8.16); 0 when it fits."""
    _sizes(size, disk, free)
    return max(0, size - (free - floor(disk)))


def size_text(n: int) -> str:
    """Bytes as the root's card gives them: 9.8 GB, 412 MB, 3 KB (powers of 1000, as the
    systems' file managers mostly do); the same words as `musikata.models.size_text`, which the
    app's package keeps for itself, a test holding the two to one."""
    for unit, size in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= size:
            v = n / size
            return f"{v:.1f} {unit}" if v < 100 else f"{v:.0f} {unit}"
    return f"{n} bytes"


def needed_text(size: int, free: int) -> str:
    """The size needed beside the free space (R20.11): "212 GB needed, 180 GB free"."""
    return f"{size_text(size)} needed, {size_text(free)} free"
