"""The interface's size (R18.3): Settings' **Text size** (R13.8), 90 % to 150 %, and the system's
text size scale the whole interface, its sizes, spacing and icons as well as its text, in one place.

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
interface is scaled where the window draws it: `Zoom` scales each window's content item, the root
of everything the window shows, its overlay with its menus, tooltips and dialogs included, and
gives it the window's size divided by the scale, so the layout is made for the room it has. A change
of Text size applies at once (`Zoom.set_text_size`). Qt Quick's shapes and its text are drawn as
vectors, so they stay sharp at any scale; the items drawn in Python as pictures (the waveform, the
analyzer, the disc, the curve) take the scale into their pictures' resolution (`ratio_of`).

Everything decided is a plain function of plain data (`factor`, `system_text_of`, `content_size`);
`Zoom` only applies it to the windows."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, QPointF, QSizeF, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickWindow

from musikata_core import settings

log = logging.getLogger(__name__)

SYSTEM_TEXT = (0.5, 3.0)  # the system's text size MusiKata takes, at least and at most (GNOME's)


def follow_display_scaling() -> None:
    """Has Qt scale each window by its screen's own factor, a fractional one as it is: 125 % is
    1.25, never rounded to 1 or 2 (R18.3). Called before the QGuiApplication is made."""
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


def factor(text_size: int, system_text: float = 1.0) -> float:
    """The interface's scale: Settings' Text size, in per cent and held within 90 to 150
    (settings.TEXT_SIZES), times the system's text size (1.0 when it says nothing)."""
    least, most = settings.TEXT_SIZES
    size = min(max(int(text_size), least), most)
    return round(size / 100 * system_text, 4)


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


def content_size(width: float, height: float, scale: float) -> tuple[float, float]:
    """The logical size a window of `width` by `height` lays its content out in, at `scale`."""
    return width / scale, height / scale


def ratio_of(window: QQuickWindow | None) -> float:
    """The pixels a logical pixel of `window`'s content takes: its screen's ratio times the
    interface's scale, for what is drawn as a picture to stay sharp."""
    if window is None:
        return 1.0
    root = window.contentItem()
    scale = root.scale() if root is not None else 1.0
    return window.effectiveDevicePixelRatio() * (scale if scale > 0 else 1.0)


class Zoom(QObject):
    """The interface's scale (`factor`) applied to every window given (`attach`): the main
    window, the mini player's, the first start's. `scale` is QML's to read; `set_text_size`
    changes it at once (Settings' Text size, R13.8)."""

    scaleChanged = Signal()
    scaled = Signal(float)  # the new scale, for Python (the mini player's sizes): no closure kept

    def __init__(self, text_size: int, system: float = 1.0, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._text_size, self._system = text_size, system
        self._scale = factor(text_size, system)
        self._windows: list[QQuickWindow] = []
        self._overlays: list[QQuickItem] = []
        self._watches: list[QObject] = []

    def attach(self, window: QQuickWindow) -> None:
        """Scales `window`'s content now and after each change of its size, or of its content's
        (Qt gives the content the window's size as it resizes), or of what its root holds (its
        overlay comes with the first popup)."""
        root = window.contentItem()
        self._windows.append(window)
        root.setTransformOrigin(QQuickItem.TransformOrigin.TopLeft)
        for changed in (window.widthChanged, window.heightChanged, root.widthChanged,
                        root.heightChanged, root.childrenChanged):  # fmt: skip
            changed.connect(self._fit_all)
        self._fit(window)

    def detach(self) -> None:
        """Lets go of every window, which is closing."""
        for window in self._windows:
            root = window.contentItem()
            for changed in (window.widthChanged, window.heightChanged, root.widthChanged,
                            root.heightChanged, root.childrenChanged):  # fmt: skip
                changed.disconnect(self._fit_all)
        for overlay in self._overlays:
            overlay.xChanged.disconnect(self._fit_all)
            overlay.yChanged.disconnect(self._fit_all)
        for watch in self._watches:
            watch.changed.disconnect(self._gnome_said)  # type: ignore[attr-defined]
        self._windows, self._overlays, self._watches = [], [], []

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
        self.scaled.emit(scale)

    def _fit_all(self, *_: object) -> None:
        for window in self._windows:
            self._fit(window)

    def _fit(self, window: QQuickWindow) -> None:
        root = window.contentItem()
        if root.scale() != self._scale:
            root.setScale(self._scale)
        width, height = content_size(window.width(), window.height(), self._scale)
        if (root.width(), root.height()) != (width, height):
            root.setSize(QSizeF(width, height))
        for child in root.childItems():
            # the overlay (popups' layer) centres itself on the window's size, which no longer
            # is its content's: it is kept at the content's corner, where the content is
            if not child.inherits("QQuickOverlay"):
                continue
            if all(child is not o for o in self._overlays):
                self._overlays.append(child)
                child.xChanged.connect(self._fit_all)
                child.yChanged.connect(self._fit_all)
            if child.position() != QPointF(0, 0):
                child.setPosition(QPointF(0, 0))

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
