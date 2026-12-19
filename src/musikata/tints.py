"""The cover's color (R6.2.2): the large views (an album's page, Now Playing) tint their background
with their cover's dominant color, and so do Folders' Cards (R2.9.4). R13.8's **Tint views with the
cover's color** (on by default) turns it off: every tint is then "" (`on`, `set_on`). Picked with
it, and kept whatever the setting, is the cover's shade (R2.6.1): black or white, whichever reads
better over its bottom strip, for the spectrum's bars over the cover of what's playing (`shade`,
`shade_of`).

The color is picked from the cover's thumbnail (covers.py) on a thread of its own ("tints"), never
the GUI thread: the thumbnail read from the cache or made (`Covers.image`, as QML's image threads
make it), its pixels converted and read as an array, and the dominant color worked out by plain
NumPy (`dominant`, `tint_of`). In the light theme the tint is a pale one of the same hue
(`light_of`, `set_dark`), under its dark text. The dark theme's is kept with the thumbnail in the
cover cache, as `<thumbnail>-colour` (covers.CACHED, so the cache's trim takes it with its
thumbnail), and so is worked out once a cover; its shade is kept the same way, as
`<thumbnail>-shade`. What QML asks for (`of`, `shade`) is answered at once from memory or with ""
(no tint yet); the thread's answer comes back by a queued signal, and `revision` moves so the
bindings that asked read again.

QImage's conversion keeps the GIL while Qt works, a millisecond for a thumbnail, and takes no lock
a thread waiting on the GIL can hold once Qt's image threads are there (covers.start_image_threads,
made as the covers' provider is): docs/process/coding.md, "Threads and processes"."""

from __future__ import annotations

import colorsys
import logging
import os
import queue
import tempfile
import threading
from collections.abc import Callable
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import Property as QtProperty
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QImage

from .covers import MOSAIC, mosaic_name
from .models import COVERS

log = logging.getLogger(__name__)

SIDE = 256  # the thumbnail the color is picked from (covers.SIZES' smaller)
STEP = 4  # every STEP-th pixel each way: 4,096 of a 256-pixel thumbnail
HUES = 12  # the color wheel's slices the pixels are counted in
# a color's file in the cache: the thumbnail's name and this, British as in the caches there are
SUFFIX = "-colour"
SHADE_SUFFIX = "-shade"  # a shade's
NONE = "none"  # kept for a cover with no color to speak of (grays): no tint
TINT_LUMINANCE = 0.035  # the lightest a tint may be: muted text (#99a0b2) at 4.5:1 over it
# the darkest a light tint may be: the light theme's faint text (#5c6373) at 4.5:1 over it
LIGHT_LUMINANCE = 0.74
LIGHT_VALUE = 0.97  # how bright a light tint is (HSV's value): under 1, at which a hue glares
STRIP = 0.3  # the cover's bottom share its spectrum's bars stand over (R2.6.1)
# the luminance over which black contrasts more than white (WCAG's ratio: (1 + 0.05) / (L + 0.05)
# against (L + 0.05) / 0.05)
SHADE_SPLIT = (1.05 * 0.05) ** 0.5 - 0.05
SHADES = ("white", "black")

Rgb = tuple[int, int, int]


def pixels_of(image: QImage, step: int = STEP, foot: float = 1.0) -> NDArray[np.uint8]:
    """Every `step`-th pixel of `image` each way, as rows of R, G, B, of its bottom `foot` share
    (all of it by default); none for an empty image."""
    if image.isNull():
        return np.zeros((0, 3), np.uint8)
    rgb = image.convertToFormat(QImage.Format.Format_RGB32)
    width, height, line = rgb.width(), rgb.height(), rgb.bytesPerLine()
    raw = np.frombuffer(rgb.constBits(), np.uint8, count=line * height).reshape(height, line)
    top = height - max(1, int(np.ceil(height * min(max(foot, 0.0), 1.0))))
    bgra = raw[top:, : width * 4].reshape(height - top, width, 4)[::step, ::step]
    return np.ascontiguousarray(bgra[..., 2::-1]).reshape(-1, 3)  # B, G, R, A as R, G, B


def dominant(pixels: NDArray[np.uint8]) -> Rgb | None:
    """The cover's dominant color from its pixels (rows of R, G, B): the hue slice holding the
    most color, each pixel counted by how vivid it is (its saturation, and how far from black),
    and that slice's pixels averaged, weighted the same way. None when the cover has no color
    to speak of: grays, black and white."""
    if not len(pixels):
        return None
    rgb = pixels.astype(np.float32) / 255
    high, low = rgb.max(axis=1), rgb.min(axis=1)
    chroma = high - low
    saturation = np.where(high > 0, chroma / np.maximum(high, 1e-6), 0.0)
    weight = saturation * high
    weight[chroma < 0.08] = 0.0  # grays count for nothing
    if weight.sum() < 0.02 * len(pixels):
        return None
    hue = _hues(rgb, high, chroma)
    slices = np.minimum((hue * HUES).astype(np.intp), HUES - 1)
    totals = np.bincount(slices, weights=weight, minlength=HUES)
    chosen = slices == int(np.argmax(totals))
    mean = (rgb[chosen] * weight[chosen, None]).sum(axis=0) / weight[chosen].sum()
    r, g, b = (int(round(float(v) * 255)) for v in mean)
    return r, g, b


def _hues(rgb: NDArray[Any], high: NDArray[Any], chroma: NDArray[Any]) -> NDArray[np.float32]:
    """Each pixel's hue, 0 to 1 round the wheel (red at 0)."""
    r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    c = np.maximum(chroma, 1e-6)
    hue = np.where(
        high == r, ((g - b) / c) % 6, np.where(high == g, (b - r) / c + 2, (r - g) / c + 4)
    )
    out: NDArray[np.float32] = (hue / 6).astype(np.float32)
    return out


def luminance(rgb: tuple[float, float, float]) -> float:
    """A color's relative luminance (WCAG's, as R18.4 measures contrast), its channels 0 to 1."""

    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def shade_of(pixels: NDArray[np.uint8]) -> str:
    """The shade the spectrum's bars take over these pixels (rows of R, G, B: the cover's bottom
    strip, R2.6.1): "black" where their mean luminance is over SHADE_SPLIT, so black contrasts
    more with it than white, else "white"; "white" for none."""
    if not len(pixels):
        return "white"
    c = pixels.astype(np.float32) / 255
    linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    mean = float((linear @ np.array([0.2126, 0.7152, 0.0722], np.float32)).mean())
    return "black" if mean > SHADE_SPLIT else "white"


def tint_of(color: Rgb | None) -> str:
    """The tint a view draws behind its text from the cover's color: its hue, saturated, and dark
    enough (its luminance at most TINT_LUMINANCE) that the design tokens' muted text keeps 4.5:1
    over it (R18.4), whatever the hue; "" for none."""
    if color is None:
        return ""
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in color))
    s, v = max(0.55, min(s, 0.85)), min(v, 0.42)
    rgb = colorsys.hsv_to_rgb(h, s, v)
    while luminance(rgb) > TINT_LUMINANCE:
        v *= 0.92
        rgb = colorsys.hsv_to_rgb(h, s, v)
    return "#{:02x}{:02x}{:02x}".format(*(int(round(c * 255)) for c in rgb))


def light_of(tint: str) -> str:
    """The light theme's tint from the dark theme's (`tint_of`): its hue, soft, and pale enough
    (its luminance at least LIGHT_LUMINANCE) that the light theme's faint text keeps 4.5:1 over it
    (R18.4), whatever the hue; "" for none."""
    if not tint:
        return ""
    h, s, _ = colorsys.rgb_to_hsv(*(int(tint[i : i + 2], 16) / 255 for i in (1, 3, 5)))
    s = min(s, 0.26)
    rgb = colorsys.hsv_to_rgb(h, s, LIGHT_VALUE)
    while luminance(rgb) < LIGHT_LUMINANCE:
        s *= 0.92
        rgb = colorsys.hsv_to_rgb(h, s, LIGHT_VALUE)
    return "#{:02x}{:02x}{:02x}".format(*(int(round(c * 255)) for c in rgb))


def name_of(url: str) -> str | None:
    """The name a cover's color is kept under, from the address QML shows it from: its
    thumbnail's, or a mosaic's (covers.mosaic_name); None for no cover."""
    if not url.startswith(COVERS) or url == COVERS:
        return None
    name = url[len(COVERS) :]
    if name.startswith(MOSAIC):
        return mosaic_name(name[len(MOSAIC) :].split("+"))
    return name


Picture = Callable[[str, int], QImage]  # (the provider's name, side): Covers.image


class Tints(QObject):
    """Covers' colors and shades as QML asks for them (`of`, `shade`, by a cover's address),
    picked on a thread of its own from `image` (Covers.image: the cover's thumbnail, cached or
    made) and kept in `cache`, the cover cache."""

    changed = Signal()  # a color or shade came: `revision` moved
    _found = Signal(str, str, str)  # (the cover's address, its tint or "", its shade or "")

    def __init__(self, image: Picture, cache: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._image, self._cache = image, cache
        # by address: its tint in the dark theme and in the light ("" for none), and its shade
        self._known: dict[str, tuple[str, str, str]] = {}
        self._asked: set[str] = set()
        self._jobs: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._closed = False
        self._idle = threading.Event()
        self._idle.set()
        self._pending = 0
        self._lock = threading.Lock()
        self._revision = 0
        self.on = True  # Tint views with the cover's color (R6.2.2, R13.8)
        self._dark = True  # the theme shown (R6.2), whose tint `of` gives
        self._found.connect(self._on_found)

    @Slot(str, result=str)
    def of(self, url: str) -> str:
        """The tint of the cover at `url` (image://covers/…) in the theme shown: known, or "" while
        it is picked (`changed` says when it comes) or for none, or with tinting off (R13.8)."""
        if not self.on:
            return ""
        if url in self._known:
            return self._known[url][0 if self._dark else 1]
        self._ask(url)
        return ""

    @Slot(str, result=str)
    def shade(self, url: str) -> str:
        """The shade, "white" or "black", of the spectrum's bars over the cover at `url`
        (image://covers/…, R2.6.1): known, or "" while it is picked (`changed` says when it comes)
        or for no cover. Tinting off (R13.8) doesn't turn it off."""
        if url in self._known:
            return self._known[url][2]
        self._ask(url)
        return ""

    def _ask(self, url: str) -> None:
        """The cover at `url` given to the thread to pick, once."""
        if url and url not in self._asked and not self._closed and name_of(url) is not None:
            self._asked.add(url)
            with self._lock:
                self._pending += 1
                self._idle.clear()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="tints", daemon=True)
                self._thread.start()
            self._jobs.put(url)

    def set_on(self, on: bool) -> None:
        """Tint views with the cover's color (R13.8) turned on or off: every binding that asked
        reads again at once."""
        if on != self.on:
            self.on = on
            self._revision += 1
            self.changed.emit()

    def set_dark(self, dark: bool) -> None:
        """The theme shown (R6.2), dark or light: every binding that asked reads its tint again."""
        if dark != self._dark:
            self._dark = dark
            self._revision += 1
            self.changed.emit()

    @property
    def busy(self) -> bool:
        """A color asked for is still being picked (the tour waits for it)."""
        return not self._idle.is_set()

    def wait(self) -> None:
        """Until the thread has picked every color asked for (a test's, the tour's)."""
        self._idle.wait()

    def close(self) -> None:
        """Ends the thread after the color it is picking: for closing."""
        self._closed = True
        if self._thread is not None:
            self._jobs.put(None)
            self._thread.join()
            self._thread = None

    # ---------- the thread ----------

    def _run(self) -> None:
        while True:
            url = self._jobs.get()
            if url is None or self._closed:
                return
            try:
                tint, shade = self._pick(url)
            except Exception:  # noqa: BLE001  (logged: the view stays untinted)
                log.exception("couldn't pick the color of %s", url)
                tint, shade = "", ""
            self._found.emit(url, tint, shade)
            with self._lock:
                self._pending -= 1
                if not self._pending:
                    self._idle.set()

    def _pick(self, url: str) -> tuple[str, str]:
        """The cover's tint and shade: kept in the cache, else picked from its thumbnail and
        kept."""
        name = name_of(url)
        assert name is not None  # `of` and `shade` ask for none other
        path = os.path.join(self._cache, name + SUFFIX)
        shade_path = os.path.join(self._cache, name + SHADE_SUFFIX)
        kept, kept_shade = _read(path), _read_shade(shade_path)
        if kept is not None and kept_shade is not None:
            return ("" if kept == NONE else kept), kept_shade
        image = self._image(url[len(COVERS) :], SIDE)
        if image.isNull():
            return "", ""  # no cover to show: nothing kept, so a cover found later is picked
        if kept is None:
            tint = tint_of(dominant(pixels_of(image)))
            _keep(path, tint or NONE)
        else:
            tint = "" if kept == NONE else kept
        if kept_shade is None:
            kept_shade = shade_of(pixels_of(image, foot=STRIP))
            _keep(shade_path, kept_shade)
        return tint, kept_shade

    # ---------- back on the GUI thread ----------

    @Slot(str, str, str)
    def _on_found(self, url: str, tint: str, shade: str) -> None:
        self._known[url] = (tint, light_of(tint), shade)
        if tint or shade:
            self._revision += 1
            self.changed.emit()

    def _get_revision(self) -> int:
        return self._revision

    # read in a binding beside `of` or `shade`, so the binding reads it again when it comes
    revision = QtProperty(int, _get_revision, notify=changed)


def _read(path: str) -> str | None:
    """A kept color (#rrggbb, or NONE); None when none is kept or it isn't one."""
    try:
        with open(path, encoding="ascii") as f:
            text = f.read().strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        log.warning("the cover color %s couldn't be read: %s; picked again", path, e)
        return None
    if text == NONE or (len(text) == 7 and text[0] == "#" and _hex(text[1:])):
        return text
    log.warning("the cover color %s isn't a color (%r): picked again", path, text[:20])
    return None


def _read_shade(path: str) -> str | None:
    """A kept shade ("white" or "black"); None when none is kept or it isn't one."""
    try:
        with open(path, encoding="ascii") as f:
            text = f.read().strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        log.warning("the cover shade %s couldn't be read: %s; picked again", path, e)
        return None
    if text in SHADES:
        return text
    log.warning("the cover shade %s isn't a shade (%r): picked again", path, text[:20])
    return None


def _hex(text: str) -> bool:
    try:
        int(text, 16)
    except ValueError:
        return False
    return True


def _keep(path: str, text: str) -> None:
    """Writes a color or shade beside its thumbnail, whole or not at all; a failure costs only
    time."""
    folder = os.path.dirname(path)
    tmp = ""
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".tmp", dir=folder)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(text + "\n")
        os.replace(tmp, path)
    except OSError as e:
        log.warning("the cover's color or shade %s couldn't be kept: %s", path, e)
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
