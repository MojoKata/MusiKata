"""The first start (R2.1, X01-first-run): with no root configured and none given for the run, the
window asks for the folder the music lives in: dropped onto the window, chosen in the platform's
folder dialog, or the platform's music folder (~/Music, %USERPROFILE%\\Music). `FirstRun` is what
that window binds to; the folder it settles on is said with `chosen`, and app.Session makes it the
configured root and opens it behind the window.

Its last step (R20.10, X10-first-run-pair) then asks "Have MusiKata on another computer?", the
folder chosen shown at its top with a tick: it is the Sync page's pairing, on the root's own Sync
bridge (`offer`). **Find computers** turns sync on and lists what it finds under the question; a
row picked opens the pairing panel over the step; a request from another computer comes up over it
too. **Not now** ends the first start, and so does **Done** once paired (`finished`, which the
session follows by showing the library); a pairing that ends, closed, leaves the step as it was.
Whether a dialog's closing ends the step is a plain function of what it showed before and after
(`paired_then_closed`)."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Mapping
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QStandardPaths, QUrl, Signal, Slot

from .bridges import local_folder, shown_path
from .sync import Sync

log = logging.getLogger(__name__)


def music_folder(home: str) -> str:
    """The platform's music folder: the system's own (the XDG user folder on Linux, the known
    folder on Windows and macOS), or the home's Music."""
    found = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)
    return found or os.path.join(home, "Music")


def _text(item: object) -> str:
    """A dropped item as text: a QUrl (QML's drop.urls) or a string."""
    return item.toString() if isinstance(item, QUrl) else str(item)


def dropped_folder(items: Iterable[object]) -> str | None:
    """The first folder among what was dropped onto the window (QML's drop.urls); None when none
    is a folder."""
    for item in items:
        path = local_folder(_text(item))
        if path is not None:
            return path
    return None


NOT_A_FOLDER = "That isn't a folder. Drop the folder your music is in."
FOLDER, PAIR = "folder", "pair"  # the first start's steps: the music folder (X01), pairing (X10)


def paired_then_closed(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """Whether a pairing dialog (the panel or the request, as `sync.panel_of` shows it) was
    closed once paired: its Done, which ends the first start and opens the library (R20.10). One
    that ended, closed, goes back to the step."""
    return before.get("open") is True and before.get("status") == "paired" and not after.get("open")


class FirstRun(QObject):
    """The first start's window, as QML sees it (X01-first-run): the music folder its second
    button offers (`musicText`, Use ~/Music), and what went wrong (`error`: a drop that held no
    folder, a music folder that can't be made). `chosen` gives the folder settled on, a whole
    path. Then its last step (`step`, X10-first-run-pair): the folder chosen as shown
    (`folderText`), the root's Sync bridge (`sync`) and the row picked in Find's list
    (`picked`); `finished` says the first start is over."""

    chosen = Signal(str)
    changed = Signal()
    finished = Signal()  # Not now, or Done once paired: the library opens (R2.1, R20.10)

    def __init__(self, music: str, home: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._music, self._home = music, home
        self._error = ""
        self._step = FOLDER
        self._folder = ""
        self._sync: Sync | None = None  # the root's Sync bridge, on the last step
        self._picked = ""
        self._dialogs: tuple[dict[str, Any], dict[str, Any]] = ({}, {})
        self._over = False

    def _fail(self, error: str) -> None:
        self._error = error
        self.changed.emit()

    @Slot(list, result=bool)
    def accepts(self, items: list[object]) -> bool:
        """Whether a drag over the window holds a folder: the drop box lights up for it."""
        return dropped_folder(items) is not None

    @Slot(list)
    def drop(self, items: list[object]) -> None:
        """Something dropped onto the window: its first folder is the root; else the window says
        it wants a folder."""
        path = dropped_folder(items)
        if path is None:
            log.info("dropped onto the first start's window, not a folder: %s", items)
            self._fail(NOT_A_FOLDER)
            return
        self.chosen.emit(path)

    @Slot(str)
    def choose(self, folder: str) -> None:
        """Choose folder…: the folder the platform's dialog gave (a file: URL), or a path."""
        path = local_folder(folder)
        if path is None:
            self._fail(NOT_A_FOLDER)
            return
        self.chosen.emit(path)

    @Slot()
    def useMusic(self) -> None:  # noqa: N802
        """Use ~/Music: the platform's music folder, made when it isn't there yet."""
        try:
            os.makedirs(self._music, exist_ok=True)
        except OSError as e:
            log.warning("couldn't make %s: %s", self._music, e)
            self._fail(f"{self._get_music_shown()} can't be made: {e.strerror or e}")
            return
        self.chosen.emit(os.path.abspath(self._music))

    # ---------- the last step: pairing (X10)

    def offer(self, sync: Sync | None, folder: str) -> None:
        """The folder chosen opened behind the window: the last step asks whether MusiKata is on
        another computer, over `sync`, the root's Sync bridge (None: a root that has none)."""
        self._step, self._folder, self._error, self._picked = PAIR, folder, "", ""
        self._sync = sync
        if sync is not None:
            self._dialogs = (sync.panel(), sync.request())
            sync.changed.connect(self._followed)
        self.changed.emit()

    def _followed(self) -> None:
        """The pairing's dialogs changed: one closed once paired ends the first start."""
        sync = self._sync
        if sync is None:
            return
        before, self._dialogs = self._dialogs, (sync.panel(), sync.request())
        if not self._dialogs[0].get("open") and self._picked:
            self._picked = ""
            self.changed.emit()
        if any(paired_then_closed(b, a) for b, a in zip(before, self._dialogs, strict=True)):
            self._finish()

    def _finish(self) -> None:
        if self._over:
            return
        self._over = True
        if self._sync is not None:
            self._sync.stopFinding()
        self.finished.emit()

    @Slot()
    def findComputers(self) -> None:  # noqa: N802
        """Find computers (R20.10): sync turned on, and what it finds listed under the question."""
        if self._sync is not None:
            self._sync.find()

    @Slot(str)
    def pick(self, key: str) -> None:
        """A row of Find's list picked: the pairing panel opens on it, over the step."""
        if self._sync is None or not key:
            return
        self._picked = key
        self.changed.emit()
        self._sync.pick(key)

    @Slot()
    def notNow(self) -> None:  # noqa: N802
        """Not now: the first start ends, and the library opens."""
        if self._step == PAIR:
            self._finish()

    def go(self, sync: Sync | None, folder: str = "", picked: str = "") -> None:
        """A tour's step (A1.6): the last step over `sync`, a bridge the tour drives, the folder
        `folder` (the platform's music folder when none) shown at its top and the row of `picked`
        picked (X10); with None, the music folder's step (X01). Nothing is followed or kept."""
        self._sync, self._picked = sync, picked
        self._step, self._folder = (
            (PAIR, folder or self._music) if sync is not None else (FOLDER, "")
        )
        self.changed.emit()

    def _get_step(self) -> str:
        return self._step

    def _get_folder_text(self) -> str:
        return shown_path(self._folder, self._home) if self._folder else ""

    def _get_sync(self) -> QObject | None:
        return self._sync

    def _get_picked(self) -> str:
        return self._picked

    def _get_music_shown(self) -> str:
        return shown_path(self._music, self._home)

    def _get_music_text(self) -> str:
        return f"Use {self._get_music_shown()}"

    def _get_error(self) -> str:
        return self._error

    musicText = QtProperty(str, _get_music_text, constant=True)  # Use ~/Music
    error = QtProperty(str, _get_error, notify=changed)  # "" when nothing went wrong
    step = QtProperty(str, _get_step, notify=changed)  # "folder" (X01) or "pair" (X10)
    folderText = QtProperty(str, _get_folder_text, notify=changed)  # noqa: N815  # ~/Music
    sync = QtProperty(QObject, _get_sync, notify=changed)  # the root's Sync bridge, or None
    picked = QtProperty(str, _get_picked, notify=changed)  # the key of the row picked, or ""
