"""About MusiKata and Quit MusiKata, the last items of the ⋮ menu (R6.6).

About MusiKata is a dialog over the window (X05-about): the app's icon and name, its version
(`__version__`), its licence (LICENSE's: the GPL, version 3 or later), the project's page, the
release key's fingerprint once the key is made (read from the public key the build carries,
`update.release_key`; nothing is shown without it), and the third-party notices. The notices are
the file each build carries, made by scripts/third_party_notices.py from what the build installed
(A6.6): THIRD-PARTY-NOTICES.txt in the AppImage's usr/share/licenses/musikata, beside musikata.exe
on Windows, and in the macOS bundle beside the packages (`notices_file`). About opens it in the
system's viewer for text files rather than showing it: it runs to thousands of lines, every
licence of every package, which a viewer can search and the dialog would read on the GUI thread
to show. Run from source, there is no such file, and its button says so.

Quit MusiKata (Ctrl+Q, ⌘Q on macOS) quits as closing the window does, in either of its modes (the
mini player's too, R15.1): from the event loop (`windows.quit_later`, A1.3), never from inside the
slot.

What the dialog shows is worked out here (`facts_of`, `Facts`), tested without Qt; the bridge
(`About`) gives it to QML and opens what its buttons open (`open_url`, given in)."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from musikata_core import MUSIKATA_REPO, __version__, update

from . import windows

log = logging.getLogger(__name__)

# LICENSE's licence, as pyproject.toml's `license` (GPL-3.0-or-later) names it
LICENCE = "GNU General Public License, version 3 or later"
NOTICES = "THIRD-PARTY-NOTICES.txt"
# the notices' button's tooltip where there are none to open
NO_NOTICES = "Only a build carries them; run from source, there are none to open"


def notices_file(packages: str, exists: Callable[[str], bool] = os.path.isfile) -> str:
    """The third-party notices this build carries (A6.6), given the folder its packages are in
    (`update.packages_folder`): beside them (the macOS bundle's, PyInstaller's folder), beside the
    folder they are in (Windows: beside musikata.exe, the packages in its `_internal`), or the
    AppImage's `usr/share/licenses/musikata` (its packages in `usr/lib/musikata`); "" when there
    are none, as run from source."""
    usr = os.path.dirname(os.path.dirname(packages))
    for path in (
        os.path.join(packages, NOTICES),
        os.path.join(os.path.dirname(packages), NOTICES),
        os.path.join(usr, "share", "licenses", "musikata", NOTICES),
    ):
        if exists(path):
            return path
    return ""


@dataclass(frozen=True)
class Facts:
    """What About MusiKata shows: the version, the licence, the project's page (its address), the
    release key's fingerprint ("" before the key is made), and the notices' file ("" without)."""

    version: str
    licence: str
    page: str
    fingerprint: str
    notices: str


def facts_of(packages: str | None = None) -> Facts:
    """About MusiKata's facts for this build, its packages in `packages` (this run's by default):
    the fingerprint of the release key it carries, if any, and its notices, if any. A key that
    can't be read shows no fingerprint, and the App log says why."""
    packages = packages or update.packages_folder()
    key, fingerprint = update.release_key(packages), ""
    if key is not None:
        try:
            fingerprint = update.fingerprint(key)
        except ValueError as e:
            log.warning("the release key this build carries can't be read: %s", e)
    return Facts(__version__, LICENCE, MUSIKATA_REPO, fingerprint, notices_file(packages))


def shown_address(url: str) -> str:
    """An address as the dialog shows it: without its scheme or a trailing slash."""
    return url.split("://", 1)[-1].rstrip("/")


def _open_url(url: QUrl) -> object:
    return QDesktopServices.openUrl(url)


class About(QObject):
    """About MusiKata's dialog and Quit MusiKata, as QML sees them: `open` and `close` the dialog,
    `openPage` the project's page and `openNotices` the notices' file through `open_url`; `quit`
    asks MusiKata to quit (`quit`, windows.quit_later by default)."""

    changed = Signal()

    def __init__(
        self,
        facts: Facts,
        open_url: Callable[[QUrl], object] = _open_url,
        quit: Callable[[], None] = windows.quit_later,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._facts, self._open_url, self._quit = facts, open_url, quit
        self._open = False

    @property
    def facts(self) -> Facts:
        return self._facts

    @Slot()
    def open(self) -> None:
        """⋮ › About MusiKata."""
        if not self._open:
            self._open = True
            self.changed.emit()

    @Slot()
    def close(self) -> None:
        """Close, ×, or Escape."""
        if self._open:
            self._open = False
            self.changed.emit()

    @Slot()
    def openPage(self) -> None:  # noqa: N802  (QML's name)
        """The project's page, in the browser."""
        self._open_url(QUrl(self._facts.page))

    @Slot()
    def openNotices(self) -> None:  # noqa: N802  (QML's name)
        """The third-party notices, in the system's viewer; nothing without them."""
        if self._facts.notices:
            self._open_url(QUrl.fromLocalFile(self._facts.notices))

    @Slot()
    def quit(self) -> None:
        """Quit MusiKata (R6.6): from the event loop, after this slot returns."""
        log.info("Quit MusiKata")
        self._quit()

    def go(self, step: dict[str, Any]) -> None:
        """The tour's step (A1.6): the dialog open on X05, closed elsewhere."""
        if step.get("about"):
            self.open()
        else:
            self.close()

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    version = QtProperty(str, lambda self: f"Version {self._facts.version}", constant=True)
    licence = QtProperty(str, lambda self: self._facts.licence, constant=True)
    page = QtProperty(str, lambda self: shown_address(self._facts.page), constant=True)
    fingerprint = QtProperty(str, lambda self: self._facts.fingerprint, constant=True)
    # the notices' button: "" when it opens them, else why it can't (Btn.qml's `later`)
    noticesLater = QtProperty(  # noqa: N815  (QML's name)
        str, lambda self: "" if self._facts.notices else NO_NOTICES, constant=True
    )
