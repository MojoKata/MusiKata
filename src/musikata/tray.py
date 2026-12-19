"""Running without a window (R20.8, R1.8, A8.19): **Keep running when no window is open**, the
tray icon (Windows, Linux) or menu bar icon (macOS) that shows while it is on, and what closing
the window then does.

What the icon shows and what closing does are plain functions (`shown`, `items`, `tooltip`,
`on_close`); `Tray` is the bridge Tray.qml binds Qt Labs Platform's SystemTrayIcon and its Menu to
(native on each platform, StatusNotifierItem over D-Bus on Linux, so MusiKata stays a
QGuiApplication with no Qt Widgets); `Running` ties the switch, the icon and the window together
with what it is given (release the window, open it again, quit), so it is tested without a window.

- The icon shows while Keep running is on, window open or not, and only then (R1.8, R20.8).
- Its menu: **Open**, **Play** / **Pause**, **Pause sync** / **Resume**, and **Quit**. Pause sync
  is hidden until sync runs (#178): a native menu's item has no tooltip to say why it is disabled.
- Its tooltip: the song while one plays ("Signal Fires · Lumen Drift"); else MusiKata and the
  music folder, the card's sync state (R20.7) once sync runs.
- Closing the window with the switch on releases the window and its views, and the music plays on:
  the player, the queue and the system's media controls stay (app.Shell.release_window), and Open
  makes the window again over them, showing what plays. With it off, closing quits.
- Where the desktop shows no tray (GNOME without AppIndicator), starting MusiKata again brings the
  window back (musikata.instance, R1.6)."""

from __future__ import annotations

import base64
import logging
import os
import sys
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QObject,
    QPointF,
    QRectF,
    Qt,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtQml import QQmlApplicationEngine

from .palettes import SYSTEM_ICON

log = logging.getLogger(__name__)

QML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qml", "Tray.qml")
OPEN, PLAY, PAUSE, QUIT = "open", "play", "pause", "quit"
RELEASE = "release"  # what closing the window does with Keep running on; QUIT with it off
NAME = "MusiKata"


def shown(keep_running: bool) -> bool:
    """Whether the icon shows: while Keep running is on, window open or not, and only then
    (R20.8)."""
    return keep_running


def at_login(background: bool, keep_running: bool) -> bool:
    """Whether MusiKata starts without its window: started at login (`--background`, R20.8) with
    Keep running on, to its icon; with it off, started at login opens the window, as any start
    does."""
    return background and keep_running


def on_close(keep_running: bool) -> str:
    """What closing the last window does: RELEASE with Keep running on, else QUIT (R1.8)."""
    return RELEASE if keep_running else QUIT


def items(
    playing: bool = False, syncing: bool = False, paused: bool = False
) -> list[dict[str, Any]]:
    """The icon's menu, in R20.8's order: Open, Play (Pause while a song plays), Pause sync
    (Resume while paused), Quit. Pause sync is shown only once sync runs (`syncing`)."""
    return [
        {"key": OPEN, "text": "Open", "visible": True},
        {"key": PLAY, "text": "Pause" if playing else "Play", "visible": True},
        {"key": PAUSE, "text": "Resume" if paused else "Pause sync", "visible": syncing},
        {"key": QUIT, "text": "Quit", "visible": True},
    ]


# QPlatformSystemTrayIcon::ActivationReason's: the click (Trigger) and the double click
TRIGGER, DOUBLE_CLICK = 3, 2


def opens_on(reason: int, platform: str) -> bool:
    """Whether a click on the icon opens the window, as Open does: a click or a double click on
    Windows and Linux; never on macOS, where a click on the menu bar icon opens its menu."""
    return platform != "darwin" and reason in (TRIGGER, DOUBLE_CLICK)


def song_text(title: str, artist: str) -> str:
    """A song as the tooltip names it: its title, then its artist when it has one."""
    return " · ".join(t for t in (title, artist) if t)


def tooltip(state: str, song: str = "") -> str:
    """The icon's tooltip: the song while one plays (`song`, `song_text`); else MusiKata, then
    what it says of itself (`state`: the music folder for now, the card's sync state, R20.7, once
    sync runs)."""
    if song:
        return song
    return f"{NAME} · {state}" if state else NAME


def icon_png(size: int = 64) -> bytes:
    """The icon, `size` pixels square: the system icon's gradient (R6.2.3) under sync's two
    turning arrows, in white, which shows on a dark panel and a light one."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 20, size / 20)
    gradient = QLinearGradient(QPointF(0, 0), QPointF(20, 0))
    for at, colour in zip((0.0, 0.55, 1.0), SYSTEM_ICON, strict=True):
        gradient.setColorAt(at, QColor(colour))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawRoundedRect(QRectF(0, 0, 20, 20), 6, 6)
    p.setPen(QPen(QColor("white"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))  # fmt: skip
    p.setBrush(Qt.BrushStyle.NoBrush)
    ring = QRectF(5, 5, 10, 10)
    for start in (30, 210):  # two arcs, each with its arrowhead
        arc = QPainterPath()
        arc.arcMoveTo(ring, start)
        arc.arcTo(ring, start, 130)
        p.drawPath(arc)
    p.drawPolyline([QPointF(12.2, 4.2), QPointF(14.6, 5.2), QPointF(14.3, 7.8)])
    p.drawPolyline([QPointF(7.8, 15.8), QPointF(5.4, 14.8), QPointF(5.7, 12.2)])
    p.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")  # type: ignore[call-overload]  # the stubs take bytes; Qt, a str
    return bytes(data.data())


class Tray(QObject):
    """The icon's bridge: whether it shows (`shown`), its tooltip and menu, the image, and
    whether the desktop has a tray at all (`available`, which Tray.qml sets from the
    SystemTrayIcon's own). `act` is a menu item or a click on the icon: Open asks `opened`, Play /
    Pause `playAsked`, Quit `quitAsked`, Pause sync / Resume `pauseAsked`. `set_song` is the song
    playing ("" when none plays)."""

    changed = Signal()
    opened = Signal()
    playAsked = Signal()  # noqa: N815
    quitAsked = Signal()  # noqa: N815
    pauseAsked = Signal()  # noqa: N815

    def __init__(self, platform: str = sys.platform, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._platform = platform
        self._keep, self._state, self._song = False, "", ""
        self._syncing = self._paused = False
        self._available = False
        self._icon = "data:image/png;base64," + base64.b64encode(icon_png()).decode("ascii")

    def set_keep_running(self, on: bool) -> None:
        if on != self._keep:
            self._keep = on
            self.changed.emit()

    def set_song(self, song: str) -> None:
        """The song playing, as `song_text` names it; "" when none plays (paused, stopped)."""
        if song != self._song:
            self._song = song
            self.changed.emit()

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.changed.emit()

    def set_sync(self, syncing: bool, paused: bool) -> None:
        """Whether sync runs (Pause sync / Resume shown, R20.8) and is paused (R20.19)."""
        if (syncing, paused) != (self._syncing, self._paused):
            self._syncing, self._paused = syncing, paused
            self.changed.emit()

    def _shown(self) -> bool:
        return shown(self._keep)

    def _tooltip(self) -> str:
        return tooltip(self._state, self._song)

    def _items(self) -> list[dict[str, Any]]:
        return items(bool(self._song), self._syncing, self._paused)

    def _icon_source(self) -> str:
        return self._icon

    def _get_available(self) -> bool:
        return self._available

    def _set_available(self, available: bool) -> None:
        """Tray.qml's say, as it loads: logged, as starting MusiKata again is then the way back
        to a window closed (R20.8)."""
        log.info("the desktop %s", "has a tray" if available else "has no tray")
        if available != self._available:
            self._available = available
            self.changed.emit()

    shownNow = QtProperty(bool, _shown, notify=changed)  # noqa: N815
    tip = QtProperty(str, _tooltip, notify=changed)
    menu = QtProperty(list, _items, notify=changed)
    icon = QtProperty(str, _icon_source, constant=True)
    available = QtProperty(bool, _get_available, _set_available, notify=changed)

    @Slot(str)
    def act(self, key: str) -> None:
        """A menu item chosen, or the icon clicked (OPEN)."""
        if key == OPEN:
            self.opened.emit()
        elif key == PLAY:
            self.playAsked.emit()
        elif key == QUIT:
            self.quitAsked.emit()
        elif key == PAUSE and self._syncing:
            self.pauseAsked.emit()

    @Slot(int)
    def activated(self, reason: int) -> None:
        """The icon clicked (`opens_on`)."""
        if opens_on(reason, self._platform):
            self.act(OPEN)


class Running:
    """Keep running when no window is open, at work: the switch (`set_keep_running`), the last
    window closed (`closed`), and the window asked for again (`open`: the icon's Open, or MusiKata
    started again, R1.6). `release` lets go of the window and its views, the music playing on;
    `reopen` makes and shows it again; `show` brings an open one to the front; `quit` quits; and
    `quit_on_close` sets whether Qt quits as the last window closes (A1.3: Qt's own, while the
    switch is off). `window_open` is False when MusiKata started at login to its icon."""

    def __init__(
        self,
        tray: Tray,
        release: Callable[[], object],
        reopen: Callable[[], object],
        show: Callable[[], object],
        quit_: Callable[[], object],
        quit_on_close: Callable[[bool], object],
        keep_running: bool = False,
        window_open: bool = True,
    ) -> None:
        self.tray = tray
        self._release, self._reopen, self._show = release, reopen, show
        self._quit, self._quit_on_close = quit_, quit_on_close
        self.keep_running, self.window_open = keep_running, window_open
        tray.opened.connect(self.open)
        tray.quitAsked.connect(self._quit)
        self._follow()

    def detach(self) -> None:
        """MusiKata closing: the icon's Open and Quit no longer reach it."""
        self.tray.opened.disconnect(self.open)
        self.tray.quitAsked.disconnect(self._quit)

    def _follow(self) -> None:
        self.tray.set_keep_running(self.keep_running)
        self._quit_on_close(not self.keep_running)  # Qt quits as the last window closes

    def set_keep_running(self, on: bool) -> None:
        """The switch turned on or off in Settings › General (R13.2)."""
        self.keep_running = on
        log.info("keep running when no window is open: %s", "on" if on else "off")
        self._follow()

    def closed(self) -> None:
        """The last window closed: released with the switch on, the music playing on, else
        MusiKata quits (R1.8)."""
        if not self.window_open:
            return
        if on_close(self.keep_running) == QUIT:
            self._quit()
            return
        log.info("the window closed: MusiKata keeps running and playing, its window released")
        self.window_open = False
        self._release()

    def open(self) -> None:
        """Open, or MusiKata started again (R1.6): the window made and shown, or brought to the
        front when it is open."""
        if self.window_open:
            self._show()
            return
        log.info("the window opens again")
        self.window_open = True
        self._reopen()


def load_icon(tray: Tray) -> QQmlApplicationEngine:
    """Tray.qml in a QML engine of its own, which lives as long as MusiKata does, the window's
    engine made and released apart from it (A8.19)."""
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"tray": tray})
    engine.load(QUrl.fromLocalFile(QML))
    if not engine.rootObjects():
        log.warning("%s didn't load: no tray icon", QML)
    return engine
