"""The interface's size (R18.3): Settings' **Text size** (R13.8), 80 % to 200 % in a browser's
steps (80, 90, 100, 110, 125, 150, 175, 200: settings.TEXT_STEPS), and the system's text size
scale the whole interface, its sizes, spacing and icons as well as its text, in one place.

Qt follows the system's display scaling itself: each screen's scale factor becomes its windows'
device pixel ratio, fractional ones (125 %, 150 %, 175 %) included as long as the rounding policy is
`PassThrough` (`follow_display_scaling`, set before the app is made), so a window's sizes stay in
logical pixels and are drawn at the screen's own. On X11 that factor is the desktop's font DPI
(Xft.dpi), which GNOME, Cinnamon, MATE and KDE set from their text scaling too, so there the
system's text size comes with it. What Qt doesn't follow is the text size on its own on Windows
(Settings › Accessibility › Text size, kept as `TextScaleFactor`) and on a Wayland desktop
(GNOME's `text-scaling-factor`, read through the desktop portal): `system_text_of` takes those.
GNOME's is followed as it changes too, from the portal's SettingChanged (`watch_system`,
`Zoom.follow`); Windows' is read as MusiKata starts.

MusiKata's QML is laid out in fixed logical pixels (R6.2's look, as the mockups draw it), so the
interface is scaled where the window draws it: `Zoom` gives each window's content item, the root of
everything the window shows, the window's size divided by the scale, so the layout is made for the
room it has, and scales each item the root holds, from the root's corner: the window's own items
and its overlay with its menus, tooltips and dialogs (each fills the root, from its corner). Not
the root itself: Qt Quick finds what the pointer hovers without the root's own scale, and at 150 %
what was hovered, its highlight, its tooltip and the cursor's shape, lay below and to the right
of the pointer, though clicks went where they were aimed (#143); a scale on the items under the
root is taken into both. QML reads the scale as `Theme.zoom`, Python as `scale_of`. A change of
Text size applies at once (`Zoom.set_text_size`). Ctrl++ (Ctrl+= too, the same key without
Shift) and Ctrl+- step it to the next step up and down, held within its range, and Ctrl+0 sets it
back to 100 % (Cmd on macOS: Qt's Ctrl), in the main window and the first start's (`Zoom.step`,
`stepped`):
kept as a change made in Settings is, and said in the window's short-lived message where it has
one ("Text size 120 %", `size_text`). Qt Quick's shapes and its text are drawn as
vectors, so they stay sharp at any scale; the items drawn in Python as pictures (the waveform, the
analyzer, the disc, the curve) take the scale into their pictures' resolution (`ratio_of`).

Above 150 % the full-size window's smallest size grows with the scale, so that its content is never
laid out in less room than at 150 % in its smallest window (`least_size`; musikata.miniplayer sets
it for the mode).

Everything decided is a plain function of plain data (`factor`, `system_text_of`, `content_size`,
`stepped`, `size_text`, `least_size`); `Zoom` only applies it to the windows."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QPointF, QSizeF, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickWindow

from musikata_core import settings

log = logging.getLogger(__name__)

SYSTEM_TEXT = (0.5, 3.0)  # the system's text size MusiKata takes, at least and at most (GNOME's)
GROWS_ABOVE = 1.5  # the scale above which the full-size window's smallest size grows with it
SCALE = "musikataScale"  # the scale a Zoom draws a window's content at, kept on its content item
NORMAL = settings.Appearance().text_size  # Ctrl+0's: the Text size MusiKata starts with, 100 %


def follow_display_scaling() -> None:
    """Has Qt scale each window by its screen's own factor, a fractional one as it is: 125 % is
    1.25, never rounded to 1 or 2 (R18.3). Called before the QGuiApplication is made."""
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


def factor(text_size: int, system_text: float = 1.0) -> float:
    """The interface's scale: Settings' Text size, in per cent and held within 80 to 200
    (settings.TEXT_SIZES), times the system's text size (1.0 when it says nothing)."""
    least, most = settings.TEXT_SIZES
    size = min(max(int(text_size), least), most)
    return round(size / 100 * system_text, 4)


def stepped(text_size: int, step: int) -> int:
    """The Text size a zoom key sets from `text_size`, in per cent: Ctrl++ (`step` 1) the next
    step up (settings.TEXT_STEPS), Ctrl+- (-1) the next down, held at 80 and 200; Ctrl+0 (0) back
    to 100. A size between two steps (a hand edit) goes to the step beside it."""
    if step == 0:
        return NORMAL
    steps = settings.TEXT_STEPS
    least, most = settings.TEXT_SIZES
    text_size = min(max(int(text_size), least), most)  # a hand edit past the range: from its edge
    if step > 0:
        return next((s for s in steps if s > text_size), steps[-1])
    return next((s for s in reversed(steps) if s < text_size), steps[0])


def size_text(text_size: int) -> str:
    """What the window says after a zoom key: "Text size 120 %"."""
    return f"Text size {text_size} %"


def system_text_of(platform: str, windows: object = None, gnome: object = None) -> float:
    """The system's text size Qt doesn't follow itself, as a factor: on Windows (`platform`
    "windows"), its Text size in per cent (`windows`, the registry's TextScaleFactor, 100 to 225);
    on a Wayland desktop ("wayland"), GNOME's text-scaling-factor (`gnome`). 1.0 elsewhere, where
    Qt follows it or there is none (macOS), and for a value missing or out of bounds."""
    value: float | None = None
    if platform == "windows" and isinstance(windows, int) and not isinstance(windows, bool):
        value = windows / 100
    elif platform == "wayland" and isinstance(gnome, (int, float)) and not isinstance(gnome, bool):
        value = float(gnome)
    if value is None:
        return 1.0
    least, most = SYSTEM_TEXT
    if not least <= value <= most:
        log.info("the system's text size %s is out of bounds; taking 1", value)
        return 1.0
    return value


def windows_text_scale() -> object:  # pragma: no cover - Windows only, read in its suite
    """Windows' Text size (Settings › Accessibility), in per cent, or None when it isn't set."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Accessibility") as key:
            value, _ = winreg.QueryValueEx(key, "TextScaleFactor")
            return value
    except OSError:
        return None


def gnome_text_scale(call: Callable[[str, str], object]) -> object:
    """GNOME's text-scaling-factor through the desktop portal's Settings, `call` reading a
    namespace's key (`portal.read`); None when no portal answers."""
    try:
        return call("org.gnome.desktop.interface", "text-scaling-factor")
    except Exception:  # noqa: BLE001 - no portal, no bus: the system says nothing
        log.info("the desktop portal didn't say the text size", exc_info=True)
        return None


def system_text() -> float:  # pragma: no cover - the platform's own, shown in tier 3
    """The system's text size where Qt doesn't follow it (`system_text_of`), read once."""
    if sys.platform == "win32":
        return system_text_of("windows", windows=windows_text_scale())
    if QGuiApplication.platformName() == "wayland":
        from . import portal  # QtDBus, carried on Linux alone

        return system_text_of("wayland", gnome=gnome_text_scale(portal.read))
    return 1.0


def watch_system(zoom: Zoom) -> None:  # pragma: no cover - the platform's own, shown in tier 3
    """On Wayland, GNOME's text size followed as it changes, through the desktop portal
    (`portal.Watch`, `Zoom.follow`); elsewhere Qt follows it, or it is read at start (Windows)."""
    if QGuiApplication.platformName() == "wayland":
        from . import portal  # QtDBus, carried on Linux alone

        zoom.follow(portal.Watch("org.gnome.desktop.interface", "text-scaling-factor", parent=zoom))


def least_size(least: tuple[int, int], scale: float) -> tuple[int, int]:
    """The full-size window's smallest size at `scale`, in the window's pixels: `least` up to
    150 %, and above it grown with the scale, so its content is never laid out in less room than
    at 150 % (960 x 600 at 200 % is 1280 x 800)."""
    grown = max(1.0, scale / GROWS_ABOVE)
    return round(least[0] * grown), round(least[1] * grown)


def content_size(width: float, height: float, scale: float) -> tuple[float, float]:
    """The logical size a window of `width` by `height` lays its content out in, at `scale`."""
    return width / scale, height / scale


def scale_of(window: QQuickWindow | None) -> float:
    """The interface's scale `window`'s content is drawn at (a Zoom's, SCALE on its content item);
    1 for a window no Zoom scales."""
    root = window.contentItem() if window is not None else None
    scale = root.property(SCALE) if root is not None else None
    return float(scale) if isinstance(scale, (int, float)) and scale > 0 else 1.0


def ratio_of(window: QQuickWindow | None) -> float:
    """The pixels a logical pixel of `window`'s content takes: its screen's ratio times the
    interface's scale, for what is drawn as a picture to stay sharp."""
    if window is None:
        return 1.0
    return window.effectiveDevicePixelRatio() * scale_of(window)


class Zoom(QObject):
    """The interface's scale (`factor`) applied to every window given (`attach`): the main
    window, in either of its modes, and the first start's. `scale` is QML's to read; `set_text_size`
    changes it at once (Settings' Text size, R13.8). `step` is the zoom keys' (`stepped`): the
    size they choose is given to `keep`, which sets it and keeps it as Settings would (the app
    gives it; alone, it is only set), and `say` shows its `size_text` (nothing, unless given)."""

    scaleChanged = Signal()
    scaled = Signal(float)  # the new scale, for Python (the mini player's sizes): no closure kept

    def __init__(self, text_size: int, system: float = 1.0, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._text_size, self._system = text_size, system
        self._scale = factor(text_size, system)
        self._windows: list[QQuickWindow] = []
        self._overlays: list[QQuickItem] = []
        self._watches: list[QObject] = []
        self.keep: Callable[[int], object] = self.set_text_size
        self.say: Callable[[str], object] = lambda _text: None

    @Slot(int)
    def step(self, step: int) -> None:
        """A zoom key (R13.8, R18.3): Ctrl++ (`step` 1), Ctrl+− (-1) or Ctrl+0 (0). At a limit the
        size is only said again, nothing kept."""
        size = stepped(self._text_size, step)
        if size != self._text_size:
            self.keep(size)
        self.say(size_text(size))

    def attach(self, window: QQuickWindow) -> None:
        """Scales `window`'s content now and after each change of its size, or of its content's
        (Qt gives the content the window's size as it resizes), or of what its root holds (its
        overlay comes with the first popup)."""
        root = window.contentItem()
        self._windows.append(window)
        for changed in (window.widthChanged, window.heightChanged, root.widthChanged,
                        root.heightChanged, root.childrenChanged):  # fmt: skip
            changed.connect(self._fit_all)
        self._fit(window)

    def detach(self, keep_watches: bool = False) -> None:
        """Lets go of every window, which is closing; and of the system's text size's watch but
        with `keep_watches` (a window released to be made again, R20.8)."""
        for window in self._windows:
            root = window.contentItem()
            for changed in (window.widthChanged, window.heightChanged, root.widthChanged,
                            root.heightChanged, root.childrenChanged):  # fmt: skip
                changed.disconnect(self._fit_all)
        for overlay in self._overlays:
            for changed in (overlay.xChanged, overlay.yChanged, overlay.widthChanged,
                            overlay.heightChanged):  # fmt: skip
                changed.disconnect(self._fit_all)
        self._windows, self._overlays = [], []
        if keep_watches:
            return
        for watch in self._watches:
            watch.changed.disconnect(self._gnome_said)  # type: ignore[attr-defined]
        self._watches = []

    def set_text_size(self, text_size: int) -> None:
        """Settings' Text size changed: every window takes the new scale at once."""
        self._text_size = text_size
        self._rescale()

    def set_system(self, system: float) -> None:
        """The system's text size changed."""
        self._system = system
        self._rescale()

    def follow(self, watch: QObject) -> None:
        """GNOME's text size followed as it changes (R18.3): each value `watch` gives (its
        `changed`: the portal's, `portal.Watch`) taken as `system_text_of` takes it on Wayland,
        and every window rescaled at once."""
        self._watches.append(watch)
        watch.changed.connect(self._gnome_said)  # type: ignore[attr-defined]

    def _gnome_said(self, value: object) -> None:
        self.set_system(system_text_of("wayland", gnome=value))

    def _rescale(self) -> None:
        scale = factor(self._text_size, self._system)
        if scale == self._scale:
            return
        self._scale = scale
        log.info("the interface at %s %%", round(scale * 100))
        self._fit_all()
        self.scaleChanged.emit()
        self.scaled.emit(scale)  # the title bar's room, the mini player's sizes

    def _fit_all(self, *_: object) -> None:
        for window in self._windows:
            self._fit(window)

    def _fit(self, window: QQuickWindow) -> None:
        root = window.contentItem()
        root.setProperty(SCALE, self._scale)
        width, height = content_size(window.width(), window.height(), self._scale)
        if (root.width(), root.height()) != (width, height):
            root.setSize(QSizeF(width, height))
        for child in root.childItems():
            # each scaled from the root's corner, where each lies; never the root itself, whose
            # own scale Qt Quick leaves out of what the pointer hovers (#143)
            if child.transformOrigin() != QQuickItem.TransformOrigin.TopLeft:
                child.setTransformOrigin(QQuickItem.TransformOrigin.TopLeft)
            if child.scale() != self._scale:
                child.setScale(self._scale)
            if not child.inherits("QQuickOverlay"):
                continue
            # the overlay (popups' layer) takes the window's size and centres itself on it, which
            # no longer is its content's: it is kept at the content's corner, at its size
            if all(child is not o for o in self._overlays):
                self._overlays.append(child)
                for changed in (child.xChanged, child.yChanged, child.widthChanged,
                                child.heightChanged):  # fmt: skip
                    changed.connect(self._fit_all)
            if child.position() != QPointF(0, 0):
                child.setPosition(QPointF(0, 0))
            if (child.width(), child.height()) != (width, height):
                child.setSize(QSizeF(width, height))

    @property
    def text_size(self) -> int:
        """Settings' Text size it applies, in per cent."""
        return self._text_size

    @property
    def factor(self) -> float:
        """The scale now (`scale`, for Python)."""
        return self._scale

    def _get_scale(self) -> float:
        return self._scale

    scale = QtProperty(float, _get_scale, notify=scaleChanged)
