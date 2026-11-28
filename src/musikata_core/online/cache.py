"""The lookup cache (A7.7, R16.8): each answer a service gave, kept for 30 days so reopening a
dialog doesn't ask again, keyed by the request (its URL, which is all a request sends besides
MusiKata's name, http.Request). An answer's bytes are kept in the index's `lookup` table (A2.1); a
fetched image's in a file of its own in the root's cache folder beside the thumbnails
(`<caches>/<key>/lookup`, beside `covers`), named by a hash of its request, its row naming the
file. Settings' Clear lookup cache shows its size and empties it (R13.10). Nothing here is ever
sent anywhere: the client reads an answer from it instead of asking.

Reads are through the calling thread's own connection, writes through the index's writer thread
(A1.3), both given, so a test hands in a plain connection."""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from collections.abc import Callable
from datetime import timedelta

from musikata_core.clock import Clock

log = logging.getLogger(__name__)

DAYS = 30  # R16.8
STAMP = "%Y-%m-%dT%H:%M:%SZ"  # `fetched`, in UTC, so text sorts by time


class Cache:
    """The lookup cache of one root's index: `read` gives this thread's connection, `write` runs
    a function on the writer's (and waits for it), `folder` holds the images; the clock says when
    an answer was fetched and when it is too old."""

    def __init__(
        self,
        read: Callable[[], sqlite3.Connection],
        write: Callable[[Callable[[sqlite3.Connection], object]], object],
        folder: str,
        clock: Clock,
    ) -> None:
        self._read, self._write, self.folder, self._clock = read, write, folder, clock

    def _cutoff(self) -> str:
        return (self._clock.now() - timedelta(days=DAYS)).strftime(STAMP)

    def get(self, key: str) -> bytes | None:
        """The answer kept for `key` in the last 30 days, or None (none, too old, or its image's
        file gone or unreadable)."""
        row = (
            self._read()
            .execute(
                "SELECT body, file FROM lookup WHERE request = ? AND fetched > ?",
                (key, self._cutoff()),
            )
            .fetchone()
        )
        if row is None:
            return None
        body, name = row
        if name is None:
            return bytes(body) if body is not None else None
        try:
            with open(os.path.join(self.folder, name), "rb") as f:
                return f.read()
        except OSError as e:
            log.warning("a cached image, %s, can't be read (%s): asking again", name, e)
            return None

    def put(self, key: str, body: bytes, image: bool) -> None:
        """Keeps `body` as the answer to `key`, fetched now; an image in a file of the folder.
        Answers past 30 days are let go of as it does."""
        name = None
        if image:
            name = hashlib.sha256(key.encode()).hexdigest()
            os.makedirs(self.folder, exist_ok=True)
            part = os.path.join(self.folder, f"{name}.part")
            with open(part, "wb") as f:
                f.write(body)
            os.replace(part, os.path.join(self.folder, name))
        fetched, cutoff = self._clock.now().strftime(STAMP), self._cutoff()

        def keep(c: sqlite3.Connection) -> list[str]:
            c.execute(
                "INSERT OR REPLACE INTO lookup (request, fetched, body, file, size)"
                " VALUES (?, ?, ?, ?, ?)",
                (key, fetched, None if image else body, name, len(body)),
            )
            return _expire(c, cutoff)

        self._remove(self._write(keep))

    def size(self) -> int:
        """The bytes the cache holds, its answers and its images (R13.10)."""
        (total,) = self._read().execute("SELECT coalesce(sum(size), 0) FROM lookup").fetchone()
        return int(total)

    def clear(self) -> int:
        """Empties the cache, every image file of its folder included (R13.10, R16.8); the bytes
        it held."""
        held = self.size()

        def empty(c: sqlite3.Connection) -> None:
            c.execute("DELETE FROM lookup")

        self._write(empty)
        try:
            names = os.listdir(self.folder)
        except FileNotFoundError:
            names = []
        self._remove(names)
        log.info("cleared the lookup cache: %d bytes", held)
        return held

    def _remove(self, names: object) -> None:
        for name in names if isinstance(names, list) else ():
            try:
                os.remove(os.path.join(self.folder, name))
            except FileNotFoundError:
                pass
            except OSError as e:
                log.warning("a cached image, %s, can't be removed (%s): left", name, e)


def _expire(c: sqlite3.Connection, cutoff: str) -> list[str]:
    """Lets go of the answers fetched before `cutoff`; the image files they named."""
    names = [n for (n,) in c.execute(
        "SELECT file FROM lookup WHERE fetched <= ? AND file IS NOT NULL", (cutoff,))]  # fmt: skip
    c.execute("DELETE FROM lookup WHERE fetched <= ?", (cutoff,))
    return names
