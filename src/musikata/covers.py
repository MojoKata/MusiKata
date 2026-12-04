"""Covers as the views show them (R5.1, A2.1): the image provider QML loads `image://covers/<name>`
from, on QML's image threads (each view's Image is asynchronous), never the GUI thread (A1.3).

A thumbnail is made once, from the cover the album's row names (a picture embedded in a song, or an
image in its folder), scaled so its shorter side is one of SIZES, and kept in the root's cache
folder (R1.5) under its name, a hash of the cover's path, size and modification time
(musikata_core.art.thumb_id): a changed cover is a new name. A cover that can't be read, or isn't
an image Qt can decode, gives an empty image, which the views show as no cover (R5.7), and the App
log says which. A thumbnail's cover is found by its name in the album rows, else in the folder rows
(a folder's own cover, R5.8), else among the songs on no album whose covers make a folder's mosaic
(folders.loose_cover).

A folder's mosaic (R5.8, A2.7) is `image://covers/mosaic/<name>+<name>…`, its pieces' thumbnails by
name: drawn with QPainter from those thumbnails at the size asked for, each a centre crop in R5.8's
layout with a gap between, and kept in the cache under a hash of its pieces' names, which are
hashes of their covers' paths, sizes and modification times; so a changed cover makes a new
mosaic, drawn when next shown.

The mini player (R15.2) asks for a cover with its corners rounded, `image://covers/<name>?round=
<share>`: the thumbnail with what lies outside a rounded square transparent, its corners' radius
that share of its side (0.5: a disc, the Disc layout's), drawn as it is asked for and never kept,
since a frameless window's corners have nothing behind them to hide a square cover's in; `?top=
<share>` rounds only its top corners (the Card's cover, edge to edge at the card's top). Either
can add `&wide=<ratio>`: the thumbnail cut first from its middle to that ratio of its width to its
height, so a cover shown in a box of another shape than its own (Cover's, the Card's, #150) keeps
the corners the box asks for, which a crop by the view would cut off; the radius is then that
share of the cut image's shorter side.

A song's own embedded cover, which Folders sets in its tile when the song isn't on an album whose
cover is embedded (R2.9.4, #148), is `image://covers/song/<id>/<name>`: the song by its id, and the
name its thumbnail is kept under (art.thumb_id of its path, size and modification time), so a song
changed is a new address.

After each scan the cache is trimmed (A2.7, `trim`): a thumbnail or mosaic that no album or folder
row points at any more is removed, with the colour and shade kept beside it (R6.2.2, R2.6.1,
tints.py), on the scan's thread; a file of any other name is left."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import tempfile
from collections.abc import Callable, Collection

from PySide6.QtCore import QByteArray, QDataStream, QRect, QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QBrush, QImage, QImageReader, QPainter
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickImageProvider
from shiboken6 import Shiboken

from musikata_core import art, folders, tags

from .models import COVERS

log = logging.getLogger(__name__)

SIZES = (256, 512)  # a thumbnail's shorter side, in pixels: the grids', the album page's
MOSAIC = "mosaic/"  # a mosaic's address under the provider, before its pieces' names
SONG = "song/"  # a song's own embedded cover's: its id and its thumbnail's name after it
NAME = re.compile(r"[0-9a-f]{32}")  # a thumbnail's name (art.thumb_id)
ROUND = (
    "round="  # a cover's corners rounded (R15.2): after the name and a "?", their radius's share
)
TOP = "top="  # only its top corners rounded, as ROUND's
WIDE = "wide="  # after ROUND's or TOP's and a "&": the width over the height it is cut to first
READY = "ready"  # the image `serve` asks a provider for first, on the GUI thread: `pixel()`
# a cached thumbnail's or mosaic's file: its name (art.thumb_id, mosaic_name), its side, its kind;
# or its colour (R6.2.2) or the shade its spectrum's bars take (R2.6.1), tints.py
CACHED = re.compile(r"(m?[0-9a-f]{32})-(?:[0-9]+\.(?:jpg|png)|colour|shade)")


def mosaic_id(thumbs: list[str]) -> str:
    """The provider's name for a mosaic of these thumbnails (R5.8), in order."""
    return MOSAIC + "+".join(thumbs)


def mosaic_name(thumbs: list[str]) -> str:
    """The name a mosaic is cached under: a hash of its pieces' names (A2.7)."""
    return "m" + hashlib.sha256("+".join(thumbs).encode()).hexdigest()[:32]


def cached_name(file: str) -> str | None:
    """The name of the thumbnail or mosaic a file of the cache holds (or its colour or shade,
    tints.py), from the file's name; None for a file that isn't one (a thumbnail still being
    saved, or anything else)."""
    found = CACHED.fullmatch(file)
    return found.group(1) if found else None


def live(c: sqlite3.Connection) -> set[str]:
    """The thumbnails and mosaics the index's rows point at (R5.1, R5.8): each album's and each
    folder's own cover's, each piece of a folder's mosaic, and the mosaic, by their names; and
    each song's own embedded cover's that Folders shows (`song_cover`)."""
    names = {str(t) for (t,) in c.execute("SELECT thumb FROM album WHERE thumb IS NOT NULL")}
    for path, size, mtime_ns in c.execute(
        "SELECT song.path, song.size, song.mtime_ns FROM song LEFT JOIN album ON album.id ="
        " song.album_id WHERE song.has_cover AND (album.thumb IS NULL OR album.cover_kind IS NOT"
        " 'embedded')"
    ):
        names.add(art.thumb_id(path, size, mtime_ns))
    names |= {str(t) for (t,) in c.execute("SELECT thumb FROM folder WHERE thumb IS NOT NULL")}
    for (mosaic,) in c.execute("SELECT mosaic FROM folder WHERE mosaic IS NOT NULL"):
        pieces = str(mosaic).split()
        names.update(pieces)
        if len(pieces) > 1:  # one piece shows whole, as itself (folders.picture_url)
            names.add(mosaic_name(pieces))
    return names


def song_cover(
    song: int, path: str, size: int, mtime_ns: int, has_cover: bool, album_thumb: str | None
) -> str:
    """The address of the cover embedded in a song, as Folders sets it in the song's tile (R2.9.4,
    #148): its album's cover when that is embedded (the songs of an album share it, as a folder's
    mosaic takes it: folders.embedded_covers), else its own (`SONG`); "" when it has none."""
    if not has_cover:
        return ""
    if album_thumb:
        return COVERS + album_thumb
    return f"{COVERS}{SONG}{song}/{art.thumb_id(path, size, mtime_ns)}"


def trim(cache: str, kept: Collection[str]) -> list[str]:
    """Removes from the cache folder `cache` each thumbnail and mosaic whose name isn't in `kept`
    (A2.7); every other file stays. The files removed, by name; a cache that isn't there, or a file
    that can't be removed, costs only room, and the log says which."""
    try:
        files = sorted(os.listdir(cache))
    except FileNotFoundError:
        return []
    except OSError as e:
        log.warning("the cover cache %s couldn't be trimmed: %s", cache, e)
        return []
    removed = []
    for file in files:
        name = cached_name(file)
        if name is None or name in kept:
            continue
        try:
            os.remove(os.path.join(cache, file))
        except FileNotFoundError:
            continue
        except OSError as e:
            log.warning("the stale thumbnail %s couldn't be removed from %s: %s", file, cache, e)
            continue
        removed.append(file)
    if removed:
        log.info("removed %d stale thumbnails and mosaics from %s", len(removed), cache)
    return removed


def trim_cache(cache: str, c: sqlite3.Connection) -> list[str]:
    """After a scan (A2.7): the thumbnails and mosaics no row of the index at `c` points at any
    more, removed from `cache` (`trim`)."""
    return trim(cache, live(c))


def gap_for(side: int) -> int:
    """The gap between a mosaic's pieces at `side` pixels: R5.8's 2 px where a tile is drawn,
    about 160 px wide from a 256 px image."""
    return max(2, round(side * 2 / 160))


def draw_mosaic(pieces: list[QImage], side: int) -> QImage:
    """A square mosaic `side` pixels wide of up to four pictures in R5.8's layout, each a centre
    crop with a transparent gap between them; a piece that is empty leaves its place empty, and
    with none to draw the image is empty. Scaling and painting hold the GIL while Qt works (a few
    milliseconds at most), but take no lock a thread waiting on the GIL can hold (coding.md,
    "Threads and processes")."""
    if not any(not p.isNull() for p in pieces):
        return QImage()
    image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    gap = gap_for(side)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for piece, (fx, fy, fw, fh) in zip(pieces, folders.layout(len(pieces)), strict=False):
        x, y = round(fx * (side + gap)), round(fy * (side + gap))
        w, h = round(fw * (side + gap)) - gap, round(fh * (side + gap)) - gap
        if piece.isNull() or w <= 0 or h <= 0:
            continue
        scaled = piece.scaled(
            w,
            h,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        crop = QRect((scaled.width() - w) // 2, (scaled.height() - h) // 2, w, h)
        painter.drawImage(QRect(x, y, w, h), scaled, crop)
    painter.end()
    return image


def rounded(image: QImage, share: float, top: bool = False) -> QImage:
    """`image` with its corners rounded, their radius `share` of its shorter side (0.5 and over: a
    disc), or with `top` only its top two, what lies outside them transparent; an empty image stays
    empty. Painting holds the GIL as draw_mosaic's does (coding.md, "Threads and processes")."""
    if image.isNull():
        return image
    side = min(image.width(), image.height())
    radius = max(0.0, min(0.5, share)) * side
    out = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(image))
    painter.drawRoundedRect(QRectF(0, 0, image.width(), image.height()), radius, radius)
    if top:  # the bottom half square again
        half = image.height() / 2
        painter.drawRect(QRectF(0, half, image.width(), image.height() - half))
    painter.end()
    return out


def share_of(shape: str) -> float | None:
    """The radius's share a cover's address asks for (`?round=0.05`, `?top=0.06`, either with
    `&wide=` after it); None when it asks for none, or for what isn't a share."""
    kind = next((k for k in (ROUND, TOP) if shape.startswith(k)), None)
    if kind is None:
        return None
    return _positive(shape[len(kind) :].partition("&")[0])


def wide_of(shape: str) -> float | None:
    """The ratio of width to height a cover's address asks it cut to (`?top=0.06&wide=1.21`);
    None when it asks for none, or for what isn't a ratio."""
    _, amp, rest = shape.partition("&")
    return _positive(rest[len(WIDE) :]) if amp and rest.startswith(WIDE) else None


def _positive(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if 0 < value < float("inf") else None


def cut(image: QImage, wide: float) -> QImage:
    """`image` cut from its middle to `wide`, its width over its height, as large as it holds;
    as it is when it is that shape already, or empty."""
    if image.isNull():
        return image
    w, h = image.width(), image.height()
    width, height = min(w, round(h * wide)), min(h, round(w / wide))
    if (width, height) == (w, h):
        return image
    return image.copy((w - width) // 2, (h - height) // 2, max(1, width), max(1, height))


def side_for(requested: QSize) -> int:
    """The thumbnail size for an Image asking for `requested` (its sourceSize): the smallest of
    SIZES at least as large, else the largest."""
    want = max(requested.width(), requested.height(), 0)
    return next((s for s in SIZES if s >= want), SIZES[-1])


def decoded(data: bytes, scaled: QSize | None = None) -> QImage:
    """`data`, an image in any format Qt reads, decoded (at `scaled` when given, smoothly); an
    empty image when it can't be. Safe on any thread: Qt decodes, and scales, inside
    QImageReader.read, which PySide runs with the GIL released, from a buffer Qt made itself
    (QDataStream's), so nothing in it calls into Python (coding.md, "Threads and processes")."""
    stream = QDataStream(QByteArray(data))  # its QBuffer is Qt's own: no call on it runs Python
    reader = QImageReader(stream.device())
    if scaled is not None:
        reader.setScaledSize(scaled)
    image = reader.read()
    del reader  # before the stream, whose buffer it reads
    return image


def thumbnail(data: bytes, side: int) -> QImage:
    """`data`, an image in any format Qt reads, scaled so its shorter side is `side` (never up);
    an empty image when it can't be decoded. Scaled as it is decoded (`decoded`), to the size its
    header gives (art.sniff); an image of another kind (GIF, BMP…) is decoded whole first for its
    size."""
    info = art.sniff(data)
    if info is not None:
        size = QSize(info.width, info.height)
    else:
        whole = decoded(data)
        if whole.isNull() or min(whole.width(), whole.height()) <= side:
            return whole
        size = whole.size()
    if min(size.width(), size.height()) <= side:
        return decoded(data)
    return decoded(data, size.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding))


def start_image_threads() -> None:
    """Qt's GUI thread pool, which QImage's smooth scaling and its conversions share their work
    with, made here, on the GUI thread, as the window loads (A1.3). Qt makes it at its first use:
    made there by a cover's thread, holding the GIL, its making takes Qt's connection locks, which
    the GUI thread may hold while it waits on the GIL, and the app freezes
    (docs/process/coding.md, "Threads and processes"). An image of four of the conversion's
    segments of 65,536 pixels, converted, is what makes Qt start it."""
    image = QImage(512, 512, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    image.convertToFormat(QImage.Format.Format_RGB32)


def pixel() -> QImage:
    """A provider's answer to READY: one transparent pixel."""
    image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    return image


def serve(engine: QQmlEngine, name: str, provider: QQuickImageProvider) -> None:
    """`provider` served to QML as `image://<name>/`, its first image (READY) asked for here, on
    the GUI thread, before QML's image thread asks for one (A1.3). That thread asks a provider its
    image type holding the lock the GUI thread takes to ask for an image; for a provider made in
    Python, PySide looks for an `imageType` of Python's there, taking the GIL, the first time it is
    asked, and remembers after. The GUI thread asking for a second image with the GIL held (as a
    component made from Python loads, as the tour's grabWindow draws, as a test's QTest click is
    handled) then waits on the lock while the image thread waits on the GIL, and the app freezes.
    Asked here first, by an image loaded at once, the image thread never wants the GIL under its
    lock: it asks for the image itself after letting go of it. Setting a callable on the provider
    after this (`provider.x = f`) has PySide look again (PYSIDE-803), so none is
    (docs/process/coding.md, "Threads and processes")."""
    engine.addImageProvider(name, provider)
    component = QQmlComponent(engine)
    component.setData(
        b"import QtQuick\nImage { property bool ready: status === Image.Ready; cache: false;"
        + f' source: "image://{name}/{READY}" }}'.encode(),
        QUrl(),
    )
    image = component.create()  # loaded at once: Image's `asynchronous` is false
    ready = image is not None and image.property("ready") is True
    if image is not None:
        Shiboken.delete(image)
    Shiboken.delete(component)
    if not ready:
        raise RuntimeError(f"image://{name}/ didn't answer {READY} on the GUI thread")


class Covers(QQuickImageProvider):
    """`image://covers/<name>`: an album's cover's thumbnail, from the cache or made and kept
    there. `read` is this thread's connection to the index (db.Index.read), `pictures` reads a
    song's embedded pictures (tags.pictures; a test's fake)."""

    def __init__(
        self,
        root: str,
        read: Callable[[], sqlite3.Connection],
        cache: str,
        pictures: Callable[[str], list[tags.Picture]] = tags.pictures,
    ) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        start_image_threads()  # here, on the GUI thread, before a cover's thread scales one
        self._root, self._read, self._cache, self._pictures = root, read, cache, pictures

    def requestImage(self, id: str, size: QSize, requestedSize: QSize) -> QImage:  # noqa: A002, N803
        if id == READY:
            return pixel()
        name, _, shape = id.partition("?")
        image = self.image(name, side_for(requestedSize))
        share, wide = share_of(shape), wide_of(shape)
        if wide is not None:
            image = cut(image, wide)
        return rounded(image, share, shape.startswith(TOP)) if share is not None else image

    def image(self, name: str, side: int) -> QImage:
        """The thumbnail `name` at `side`, or a mosaic's (`mosaic_id`): the cached one, else made
        from the cover, or drawn from its pieces, and kept."""
        if name.startswith(MOSAIC):
            return self.mosaic(name[len(MOSAIC) :].split("+"), side)
        if name.startswith(SONG):
            return self.song(name[len(SONG) :], side)
        cached = self._cached(name, side)
        if cached is not None:
            return cached
        c = self._read()
        row = (
            c.execute(
                "SELECT cover_kind, cover FROM album WHERE thumb = ? LIMIT 1", (name,)
            ).fetchone()
            or c.execute(
                "SELECT cover_kind, cover FROM folder WHERE thumb = ? LIMIT 1", (name,)
            ).fetchone()
        )
        if row is None and (song := folders.loose_cover(c, name)) is not None:
            row = ("embedded", song)  # a mosaic's piece from a song on no album (R5.8)
        if row is None:
            return QImage()
        data = self._source(*row)
        image = thumbnail(data, side) if data else QImage()
        if image.isNull():
            if data:
                log.warning("the cover %s couldn't be shown: not an image Qt reads", row[1])
            return image
        self._keep(image, name, side)
        return image

    def song(self, address: str, side: int) -> QImage:
        """A song's own embedded cover at `side` (`song_cover`): `address` is its id and its
        thumbnail's name, which it is kept under; empty when the song is gone or has none."""
        song, _, name = address.partition("/")
        if not song.isdigit() or not NAME.fullmatch(name):
            return QImage()
        cached = self._cached(name, side)
        if cached is not None:
            return cached
        row = (
            self._read()
            .execute("SELECT path FROM song WHERE id = ? AND has_cover", (int(song),))
            .fetchone()
        )
        data = self._source("embedded", row[0]) if row else None
        image = thumbnail(data, side) if data else QImage()
        if not image.isNull():
            self._keep(image, name, side)
        return image

    def mosaic(self, thumbs: list[str], side: int) -> QImage:
        """The mosaic of these thumbnails at `side`: the cached one, else drawn from them (each
        from the cache, or made) and kept; empty when none of them can be shown."""
        name = mosaic_name(thumbs)
        cached = self._cached(name, side)
        if cached is not None:
            return cached
        image = draw_mosaic([self.image(t, side) for t in thumbs[: folders.MOSAIC]], side)
        if not image.isNull():
            self._keep(image, name, side)
        return image

    def file(self, name: str, side: int = SIZES[0]) -> str | None:
        """The file of the thumbnail `name` at `side` in the cache, made first when it isn't there
        (the system's media controls show it, A4.5); None when the cover can't be shown. Called off
        the GUI thread."""
        if self.image(name, side).isNull():
            return None
        return self._cached_path(name, side)

    def _cached_path(self, name: str, side: int) -> str | None:
        for ext in (".jpg", ".png"):
            path = os.path.join(self._cache, f"{name}-{side}{ext}")
            if os.path.exists(path):
                return path
        return None

    def _cached(self, name: str, side: int) -> QImage | None:
        for ext in (".jpg", ".png"):
            path = os.path.join(self._cache, f"{name}-{side}{ext}")
            if os.path.exists(path):
                cached = QImage(path)  # Qt's own file, with the GIL released
                if not cached.isNull():
                    return cached
        return None

    def _source(self, kind: str, path: str) -> bytes | None:
        """The cover's bytes: the front picture embedded in the song at `path`, or the image file
        at `path`, under the root; None, logged, when it can't be read."""
        full = os.path.join(self._root, *path.split("/"))
        try:
            if kind == "embedded":
                picture = art.front(self._pictures(full))
                return picture.data if picture else None
            with open(full, "rb") as f:
                return f.read()
        except (OSError, tags.TagReadError) as e:
            log.warning("the cover in %s couldn't be read: %s", path, e)
            return None

    def _keep(self, image: QImage, name: str, side: int) -> None:
        """Saves a thumbnail into the cache, whole or not at all; a failure costs only time."""
        ext, fmt = (".png", "PNG") if image.hasAlphaChannel() else (".jpg", "JPEG")
        try:
            os.makedirs(self._cache, exist_ok=True)
            fd, tmp = tempfile.mkstemp(suffix=ext, dir=self._cache)
            os.close(fd)
            # to a path: Qt's own file, with the GIL released. PySide6 takes the format as str,
            # though its stubs say bytes (bytes raise ValueError)
            if image.save(tmp, fmt, 88):  # type: ignore[call-overload]
                os.replace(tmp, os.path.join(self._cache, f"{name}-{side}{ext}"))
            else:
                os.remove(tmp)
                log.warning("the thumbnail %s couldn't be saved in %s", name, self._cache)
        except OSError as e:
            log.warning("the thumbnail %s couldn't be saved in %s: %s", name, self._cache, e)
