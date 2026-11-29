"""Updates in the running app (R1.9, R13.10, R6.6, R16.7): ⋮ › Check for updates… and the weekly
check at start, the dialog that says what they found, and Update.

The dialog (`Updates`, UpdateDialog.qml) says "MusiKata is up to date (0.1.0)", or the newer
version with its release notes (GitHub's Markdown shown as rich text, made safe: Qt's own reading
of it, its HTML shown as text and its images as their words, `notes_html`), with **Later** and
**Update**. Update downloads this computer's file with its progress and Cancel, checks it
(musikata_core.update: its SHA-256, and the AppImage's signature by gpgv), and then has it started
once MusiKata has closed (`Then`): the AppImage, replaced, restarts; the installer runs; the `.dmg`
opens. Nothing is installed without Update pressed. A failure is said in R16.7's plain words, with
the release's page, where the file can be had by hand. The footer says what is sent and to whom
(R16.3).

With Check for updates weekly on (R13.10), MusiKata asks at start, at most once a week since GitHub
last answered (`weekly`), and shows the dialog only when there is a newer release; it fails quietly,
in the App log. When GitHub last answered is kept in the shared settings (`keep`,
settings.Online.updates_checked, A2.10). The check and the download run on a thread of their own;
what the dialog says is plain functions (`title_text`, `progress_text`, …), tested without a
window."""

from __future__ import annotations

import logging
import platform as platforms
import re
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)

from musikata_core import __version__, update
from musikata_core.clock import Clock, SystemClock
from musikata_core.online import http
from musikata_core.settings import time_text

from .models import size_text

log = logging.getLogger(__name__)

# the dialog's states
CHECKING, CURRENT, NEWER, DOWNLOADING, FAILED, CLOSING = (
    "checking", "current", "newer", "downloading", "failed", "closing",
)  # fmt: skip
CHECK_TITLE = "Check for updates"
FAILED_CHECK = "The check failed: the app log says why"


# ---------- what it says (plain) ----------


def title_text(state: str, release: update.Release | None, running: str) -> str:
    """The dialog's title: the newer release's version once one is found, MusiKata up to date, or
    the check."""
    if release is not None and state in (NEWER, DOWNLOADING, FAILED, CLOSING):
        return f"MusiKata {release.version} is out"
    if state == CURRENT:
        return f"MusiKata is up to date ({running})"
    return CHECK_TITLE


def about_text(state: str, release: update.Release | None, running: str) -> str:
    """The line under the title: the version this MusiKata is, or what the check does."""
    if release is not None:
        return f"You have {running}."
    if state == CURRENT:
        return f"{update.HOST} has no newer release of MusiKata."
    return ""


def progress_text(done: int, total: int, name: str) -> str:
    """A download's progress: Downloading MusiKata-0.2.0-x86_64.AppImage: 34 MB of 120 MB."""
    if total > 0:
        return f"Downloading {name}: {size_text(done)} of {size_text(total)}"
    return f"Downloading {name}: {size_text(done)}"


def failure_text(failure: http.Failure) -> str:
    """A failure as the dialog says it (R16.7): GitHub's limit for this network said in plain words,
    the rest as the client or the update says them."""
    if failure.kind == http.LIMITED:
        return (f"{update.HOST} is limiting how often it is asked from this network. "
                "Try again in an hour.")  # fmt: skip
    return failure.text


_BODY = re.compile(r'<body style="[^"]*">')
# a bare https address outside a link or code: GitHub links it whole, Qt's reader stops it at a
# "." inside it (a compare's `v0.1.0...v0.2.0`), so it is given as an autolink, its trailing
# punctuation left out
_BARE = re.compile(r"(?<![(<\[\w/])https://[^\s<>()\[\]`]+")


def _autolinked(markdown: str) -> str:
    """`markdown` with each bare https address outside code made an autolink (`<https://…>`), so
    it is linked whole, as GitHub links it."""
    out, fenced = [], False
    for line in markdown.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if fenced or line.lstrip().startswith(("```", "~~~")) or line.startswith("    "):
            out.append(line)
            continue
        parts = line.split("`")
        for i in range(0, len(parts), 2):  # outside code spans
            parts[i] = _BARE.sub(_link, parts[i])
        out.append("`".join(parts))
    return "\n".join(out)


def _link(m: re.Match[str]) -> str:
    url = m.group(0)
    kept = url.rstrip(".,;:!?'\"*_")
    return f"<{kept}>{url[len(kept) :]}"


def notes_html(markdown: str, link: str = "") -> str:
    """A release's notes (GitHub's Markdown) as the rich text the dialog shows, made safe: read by
    Qt's own Markdown reader with HTML shown as text, every image replaced by its words (nothing is
    fetched: no remote images), colours and fonts left to the dialog, links underlined and in
    `link` (a colour's name: the theme's, as rich text takes no link colour from its Text); plain
    text when what Qt makes would still hold an image."""
    doc = QTextDocument()
    features = (QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                | QTextDocument.MarkdownFeature.MarkdownNoHTML)  # fmt: skip
    doc.setMarkdown(_autolinked(markdown), features)
    images: list[tuple[int, int, str]] = []
    plain = QTextCharFormat()
    block = doc.begin()
    while block.isValid():
        at = block.begin()
        while not at.atEnd():
            fragment = at.fragment()
            form = fragment.charFormat()
            if form.isImageFormat():
                alt = form.property(QTextFormat.Property.ImageAltText)
                images.append((fragment.position(), fragment.length(), str(alt or "")))
            at += 1
        block = block.next()
    cursor = QTextCursor(doc)
    for position, length, alt in reversed(images):
        cursor.setPosition(position)
        cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(alt, plain)
    _uncolour(doc, link)
    html = _BODY.sub("<body>", doc.toHtml())
    if "<img" in html or "background-image" in html:  # never reached: Qt made an image
        log.warning("a release's notes held an image after it was taken out; shown as text")
        doc.setPlainText(markdown)
        html = _BODY.sub("<body>", doc.toHtml())
    return html


def _uncolour(doc: QTextDocument, link: str) -> None:
    """Every colour Qt gave the notes' text taken off (a link's blue), so the dialog's own shows;
    links underlined, in `link` when it is a colour."""
    block = doc.begin()
    spans: list[tuple[int, int, bool]] = []
    while block.isValid():
        at = block.begin()
        while not at.atEnd():
            fragment = at.fragment()
            form = fragment.charFormat()
            spans.append((fragment.position(), fragment.length(), form.isAnchor()))
            at += 1
        block = block.next()
    cursor = QTextCursor(doc)
    for position, length, anchor in spans:
        cursor.setPosition(position)
        cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
        form = cursor.charFormat()
        form.clearForeground()
        if anchor:
            form.setFontUnderline(True)
            if QColor(link).isValid():
                form.setForeground(QColor(link))
        cursor.setCharFormat(form)


def safe_link(url: str) -> bool:
    """Whether a link of the notes may be opened: an https one only."""
    return QUrl(url).scheme() == "https"


# ---------- after Update ----------


class Then:
    """What starts once MusiKata has closed, after Update (R1.9): set by the dialog (`set`), run
    by main once the session is closed (`run`), so the new MusiKata never meets this one."""

    def __init__(self, start: Callable[[Sequence[str]], None] = update.start_detached) -> None:
        self.argv: list[str] = []
        self._start = start

    def set(self, argv: Sequence[str]) -> None:
        self.argv = list(argv)

    def run(self) -> bool:
        """Starts what was set, if anything; whether it started (a failure logged)."""
        if not self.argv:
            return False
        log.info("starting %s after the update", self.argv)
        try:
            self._start(self.argv)
        except OSError as e:
            log.error("couldn't start %s after the update: %s", self.argv, e)
            return False
        return True


# ---------- the bridge ----------


def _open_url(url: str) -> object:
    return QDesktopServices.openUrl(QUrl(url))


class Updates(QObject):
    """⋮ › Check for updates… and its dialog, and the weekly check (R1.9). `client` asks GitHub
    (its gate lets only GitHub through: the check's own asking, never Allow online lookups');
    `where` finds where an update goes (update.where_of: it reads the key the build carries and
    looks for gpgv, so it is called on the work's thread, once); `keep` is told the time GitHub
    answered a check, to be kept in the shared settings; `finish` is given what to start once
    MusiKata has closed, and quits it; `open_url` opens the release's page. The work runs on
    `executor`, a thread of its own when None. The AppImage is renamed over on the GUI thread, as
    the download's end is taken there, so a Cancel can't come between."""

    changed = Signal()
    _checked = Signal(object)  # (ticket, weekly, Result[Checked])
    _progressed = Signal(object)  # (ticket, done, total)
    _downloaded = Signal(object)  # (ticket, Result[str])

    def __init__(
        self,
        client: http.Client | None,
        where: Callable[[], update.Where] = update.Where,
        keep: Callable[[str], None] = lambda _t: None,
        finish: Callable[[Sequence[str]], None] = lambda _a: None,
        clock: Clock | None = None,
        running: str = __version__,
        open_url: Callable[[str], object] = _open_url,
        platform: str = sys.platform,
        machine: str = platforms.machine(),
        run: update.Run = update.run_process,
        replace: Callable[[str, str], str] = update.replace_appimage,
        executor: Executor | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._client, self._where_of, self._keep, self._finish = client, where, keep, finish
        self._where: update.Where | None = None
        self._clock = clock or SystemClock()
        self._running, self._open_url = running, open_url
        self._platform, self._machine, self._run, self._replace = platform, machine, run, replace
        self._executor = executor
        self._open = self._closed = False
        self._state = ""
        self._release: update.Release | None = None
        self._notes = ""
        self._link = ""  # the theme's link colour, QML's (`setLinkColour`)
        self._html = ""
        self._message = ""
        self._progress = (0, 0)
        self._ticket = 0
        self._cancel = http.Cancel()
        self._checked.connect(self._on_checked)
        self._progressed.connect(self._on_progressed)
        self._downloaded.connect(self._on_downloaded)

    def _submit(self, work: Callable[[], None]) -> None:
        if self._closed:
            return
        if self._executor is None:
            self._executor = ThreadPoolExecutor(1, thread_name_prefix="updates")
        self._executor.submit(work)

    def _place(self) -> update.Where:
        """Where an update goes, found once, on the work's thread."""
        if self._where is None:
            self._where = self._where_of()
        return self._where

    def _next(self) -> tuple[int, http.Cancel]:
        self._ticket += 1
        self._cancel = http.Cancel()
        return self._ticket, self._cancel

    # ---------- the check ----------

    @Slot()
    def check(self) -> None:
        """⋮ › Check for updates…: the dialog opens and GitHub is asked (R1.9)."""
        if self._state in (DOWNLOADING, CLOSING):
            self._open = True
            self.changed.emit()
            return
        self._open, self._state, self._message = True, CHECKING, ""
        self._release, self._notes, self._html = None, "", ""
        self._ask(weekly=False)
        self.changed.emit()

    def weekly(self, on: bool, checked: str | None) -> bool:
        """At start (R1.9, R13.10): with Check for updates weekly `on` and a week or more since
        GitHub last answered (`checked`, update.due), GitHub asked quietly; the dialog opens only
        when there is a newer release. The downloads an earlier Update left are tidied away first.
        Whether it asked."""

        def tidy() -> None:
            folder = self._place().folder
            if folder:
                update.tidy(folder)

        self._submit(tidy)
        if not on or not update.due(checked, self._clock.now()):
            return False
        log.info("the weekly check for updates: last answered %s", checked or "never")
        self._ask(weekly=True)
        return True

    def _ask(self, weekly: bool) -> None:
        ticket, cancel = self._next()
        client, running = self._client, self._running

        def work() -> None:
            if client is None:
                got: http.Result[update.Checked] = http.failed(http.OFF, update.HOST)
            else:
                got = update.check(client, running, cancel)
            self._checked.emit((ticket, weekly, got))

        self._submit(work)

    @Slot(object)
    def _on_checked(self, got: tuple[int, bool, http.Result[update.Checked]]) -> None:
        ticket, weekly, result = got
        if ticket != self._ticket or self._closed:
            return
        if result.failure is None:
            self._keep(time_text(self._clock.now()))  # GitHub answered (A2.10)
        if weekly:
            if result.failure is not None:
                log.info("the weekly check for updates failed: %s", result.failure.text)
                return
            assert result.value is not None
            found = result.value.release
            if found is None or self._open:
                return
            self._open = True
            self._show(found)
            self.changed.emit()
            return
        if result.failure is not None:
            self._state = FAILED if result.failure.kind != http.CANCELLED else ""
            self._message = failure_text(result.failure)
            if not self._state:
                self._open = False
        else:
            assert result.value is not None
            found = result.value.release
            if found is None:
                self._state = CURRENT
            else:
                self._show(found)
        self.changed.emit()

    def _show(self, release: update.Release) -> None:
        self._state, self._release, self._message = NEWER, release, ""
        self._notes, self._html = release.notes, ""

    # ---------- Update ----------

    @Slot()
    def update(self) -> None:
        """Update (R1.9): this computer's file downloaded and checked, then started once MusiKata
        has closed; why not, said, when it can't be here (update.ready)."""
        release = self._release
        if release is None or self._state not in (NEWER, FAILED):
            return
        build = update.build_for(release, self._platform, self._machine)
        if self._client is None:
            self._state, self._message = FAILED, FAILED_CHECK
            self.changed.emit()
            return
        ticket, cancel = self._next()
        size = build.file.size if build is not None else 0
        self._state, self._message, self._progress = DOWNLOADING, "", (0, size)
        client, run = self._client, self._run

        def progress(done: int, total: int) -> None:
            self._progressed.emit((ticket, done, total))

        def work() -> None:
            try:
                where = self._place()
                problem = update.ready(build, release, where)
                if problem or build is None:
                    got: http.Result[str] = http.failed(update.NO_BUILD, update.HOST, problem)
                else:
                    got = update.download(client, release, build, where, progress, cancel, run)
            except Exception:  # noqa: BLE001  (an update that breaks says so, and is logged)
                log.exception("the update's download failed")
                got = http.failed(update.UNCHECKED, update.HOST, FAILED_CHECK)
            self._downloaded.emit((ticket, got))

        self._submit(work)
        self.changed.emit()

    @Slot(object)
    def _on_progressed(self, got: tuple[int, int, int]) -> None:
        ticket, done, total = got
        if ticket == self._ticket and self._state == DOWNLOADING:
            self._progress = (done, total)
            self.changed.emit()

    @Slot(object)
    def _on_downloaded(self, got: tuple[int, http.Result[str]]) -> None:
        ticket, result = got
        if ticket != self._ticket or self._closed or self._state != DOWNLOADING:
            return
        release = self._release
        assert release is not None
        if result.failure is not None:
            if result.failure.kind == http.CANCELLED:
                self._state = NEWER
            else:
                self._state, self._message = FAILED, failure_text(result.failure)
            self.changed.emit()
            return
        assert result.value is not None
        build = update.build_for(release, self._platform, self._machine)
        where = self._where
        assert build is not None and where is not None
        if build.kind == update.APPIMAGE:
            problem = self._replace(result.value, where.appimage)
            if problem:
                self._state, self._message = FAILED, problem
                self.changed.emit()
                return
        argv = update.then(build.kind, result.value, where.appimage, self._platform)
        log.info("MusiKata %s downloaded and checked; %s once MusiKata has closed",
                 release.version, argv)  # fmt: skip
        self._state = CLOSING
        self.changed.emit()
        self._finish(argv)

    # ---------- the rest ----------

    @Slot()
    def cancel(self) -> None:
        """Cancel: a check or a download stops at once (what was downloaded removed); the newer
        release is shown again after a download."""
        if self._state in (CHECKING, DOWNLOADING):
            self._cancel.set()
            self._ticket += 1
            if self._state == DOWNLOADING:
                self._state = NEWER
            else:
                self._open, self._state = False, ""
            self.changed.emit()

    @Slot()
    def later(self) -> None:
        """Later, Close, ×, Esc: the dialog closes; nothing is installed. A download goes on
        stopping, as Cancel."""
        if self._state == CLOSING:
            return
        self.cancel()
        if self._open:
            self._open = False
            self._state, self._message = "", ""
            self.changed.emit()

    @Slot()
    def tryAgain(self) -> None:  # noqa: N802
        """Try again, after a failure: Update again once a release is known, else the check."""
        if self._state != FAILED:
            return
        if self._release is not None:
            self._state = NEWER
            self.update()
        else:
            self.check()

    @Slot()
    def openPage(self) -> None:  # noqa: N802
        """The release's page on github.com, or MusiKata's releases while none is known."""
        self._open_url(self._release.page if self._release is not None else update.RELEASES)

    @Slot(str)
    def openLink(self, url: str) -> None:  # noqa: N802
        """A link of the notes, opened in the browser when it is an https one."""
        if safe_link(url):
            self._open_url(url)
        else:
            log.info("a release's notes' link that isn't https was left: %s", url)

    def go(self, step: dict[str, Any]) -> None:
        """A tour's step (A1.6): {"updates": True} checks for updates as ⋮ › Check for updates…
        does, the services played back; the dialog closes on a step that doesn't name it."""
        if step.get("updates"):
            self.check()
        elif self._open:
            self.later()

    def shut(self) -> None:
        """For closing the window: a check or a download stops; nothing starts after."""
        self._closed = True
        self._cancel.set()
        self._ticket += 1
        if self._executor is not None:
            self._executor.shutdown(wait=True)
        self._executor = None
        self._client = None

    # ---------- what QML reads ----------

    def _get_progress(self) -> dict[str, Any]:
        if self._state == CHECKING:
            return {"text": f"Asking {update.HOST}…", "fraction": 0}
        if self._state == DOWNLOADING and self._release is not None:
            done, total = self._progress
            build = update.build_for(self._release, self._platform, self._machine)
            name = build.file.name if build is not None else ""
            return {"text": progress_text(done, total, name),
                    "fraction": min(1.0, done / total) if total else 0}  # fmt: skip
        if self._state == CLOSING:
            return {"text": "Closing MusiKata to finish the update…", "fraction": 1}
        return {}

    opened = QtProperty(bool, lambda self: self._open, notify=changed)
    state = QtProperty(str, lambda self: self._state, notify=changed)
    busy = QtProperty(bool, lambda self: self._state in (CHECKING, DOWNLOADING), notify=changed)
    newer = QtProperty(bool, lambda self: self._state == NEWER, notify=changed)
    title = QtProperty(
        str, lambda self: title_text(self._state, self._release, self._running), notify=changed
    )
    about = QtProperty(
        str, lambda self: about_text(self._state, self._release, self._running), notify=changed
    )

    def _get_notes(self) -> str:
        """The release's notes as the dialog shows them (`notes_html`), made once per release
        and theme."""
        if self._notes.strip() and not self._html:
            self._html = notes_html(self._notes, self._link)
        return self._html if self._notes.strip() else ""

    def _set_link(self, colour: str) -> None:
        if colour != self._link:
            self._link, self._html = colour, ""
            self.changed.emit()

    notes = QtProperty(str, _get_notes, notify=changed)
    linkColour = QtProperty(str, lambda self: self._link, _set_link, notify=changed)
    message = QtProperty(str, lambda self: self._message, notify=changed)
    progress = QtProperty(dict, _get_progress, notify=changed)
    sent = QtProperty(str, lambda self: update.SENDS + ".", notify=changed)
    known = QtProperty(bool, lambda self: self._release is not None, notify=changed)
