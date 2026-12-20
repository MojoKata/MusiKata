"""Starting MusiKata: the options, the root (R2.1: given for the run, or the configured one, or
chosen at the first start), its index (A2.9), the window, the first scan; `--tour DIR` drives it
through the screens instead (A1.6), and `--play FILE` plays one file to its end and quits, which is
how each build is started once to test it (build-and-release.md, "The builds"), as `--fingerprint
FILE` shows the fpcalc it carries is found and runs (A7.3), and `--keys-check` that sync's keys work
with the PyNaCl and OpenSSL it carries (A8.4) and its mDNS with python-zeroconf (A8.3), without a
window. One MusiKata at a
time and opening files (R1.6, R1.7) come with the slices that need them (DEVELOP.md).

A run is a `Session`: the first start's window (firstrun.py) until a root is chosen and its last
step, pairing, is done (the root open behind it meanwhile), then the window over the root; a root
chosen again (Choose another folder…, R2.10) opens in its place. The
first root opened starts the cleanup of A2.9 on a thread of its own. Each root opens with what was
playing when it last closed, cued (R1.8), but for the tour, whose screens are the same every run."""

from __future__ import annotations

import argparse
import functools
import gc
import logging
import os
import platform
import sqlite3
import sys
import threading
import weakref
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import QObject, Qt, QUrl, Signal, qVersion
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from shiboken6 import Shiboken

from musikata_core import (
    __version__,
    albums,
    art,
    db,
    history,
    nowplaying,
    organize,
    patterns,
    rootfiles,
    roots,
    scanner,
    settings,
    update,
    workers,
)
from musikata_core import folders as index_folders
from musikata_core import genres as index_genres
from musikata_core import playlists as index_playlists
from musikata_core.audio.decode import DecodeError
from musikata_core.clock import Clock, SystemClock
from musikata_core.online import fingerprint
from musikata_core.online import http as online_http
from musikata_core.online.cache import Cache as LookupCache
from musikata_core.ratings import Writing, set_everything
from musikata_core.sync import engine as sync_engine
from musikata_core.sync import folder as sync_folder
from musikata_core.sync import journal as sync_journal
from musikata_core.sync import log as sync_log
from musikata_core.tags import Job, Written
from musikata_core.tags import save as save_tags

from . import (
    analyzeritem,
    applog,
    curveitem,
    cymaticitem,
    discitem,
    garbage,
    instance,
    lastinput,
    login,
    media,
    radialitem,
    scaling,
    spectrumitem,
    waveitem,
    windows,
)
from .about import About, facts_of
from .albumart import AlbumArt, ArtImages, Lookups
from .attention import Attention, NameMerge
from .bridges import Library, Player, shown_path
from .covers import Covers, serve, trim_cache
from .coversonline import FindCovers
from .dragging import Dragging
from .duplicates import Duplicates, plays_back, remover
from .edittags import EditTags
from .encodings import FixEncoding
from .equalizer import EqualizerPanel
from .firstrun import FirstRun, music_folder
from .folders import Remembered
from .genres import Genres
from .history import ChangeHistory
from .identify import IdentifyBySound
from .infer import InferFromPath
from .lyrics import Lyrics
from .lyricsonline import AlbumLyrics, FindLyrics
from .miniplayer import MiniPlayer
from .navigation import Navigation
from .nowplayingview import NowPlayingView
from .organize import OrganizeFiles
from .player import FALLBACK_RATE, NO_DEVICE, DecodedSong, Engine, Opener, outputs_of
from .playingcovers import PlayingCovers
from .playlists import Playlists
from .plays import PlayCounts
from .preferences import MISSING_LOCKED, Change, Hooks, Preferences, State, example_of, locked_text
from .problems import ProblemsPanel
from .ratings import Ratings, file_writer
from .removing import Removing
from .renaming import Renamer
from .scaling import Zoom
from .shortcuts import Sheet
from .smart import SmartPlaylists
from .sync import EngineLike, Sync, blocked_text, engine_maker, holds_cluster, tray_state
from .syncpanel import SyncPanel
from .tagsonline import LookUpTags
from .tints import Tints
from .titlebar import TitleBar
from .tray import Running, Tray, at_login, load_icon, song_text
from .updates import Then, Updates
from .waveforms import Waveforms

QML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qml", "Main.qml")
FIRST_QML = os.path.join(os.path.dirname(QML), "FirstRun.qml")
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Options:
    root: str | None = None  # --root: the root for this run only (R2.1.2)
    tour: str | None = None
    tour_only: str = ""
    play: str | None = None
    fingerprint: str | None = None  # --fingerprint: the file fpcalc is run on, and nothing else
    keys_check: bool = False  # --keys-check: sync's keys made, used and loaded, and nothing else
    background: bool = False  # --background: started at login, without its window (R20.8)


def home_of(env: Mapping[str, str]) -> str:
    return env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")


def computer_name() -> str:
    """This computer's name, for display beside its id (A2.8)."""
    return platform.node() or "this computer"


def options(argv: Sequence[str], env: Mapping[str, str]) -> Options:
    """The command line: --root, the music root for this run only (R2.1.2), else None, the
    configured root (`root_for`)."""
    ap = argparse.ArgumentParser(prog="musikata", description="A music player and organizer")
    ap.add_argument(
        "--root", help="the music root for this run only, the one configured left as it is"
    )
    ap.add_argument("--tour", metavar="DIR", help="save each screen to DIR and check its layout")
    ap.add_argument("--tour-only", metavar="NAMES", default="", help="those screens, by name")
    ap.add_argument(
        "--play",
        metavar="FILE",
        help="play FILE to its end and quit: 0 when it played and the scan went well, 3 when"
        " there was no sound device and it decoded instead",
    )
    ap.add_argument(
        "--fingerprint",
        metavar="FILE",
        help="fingerprint FILE with the fpcalc this MusiKata carries (A7.3), say how it went and"
        " quit: 0 when it could",
    )
    ap.add_argument(
        "--keys-check",
        action="store_true",
        help="make a sync key, sign and check with it, make its certificate and load both into"
        " TLS (A8.4), make an mDNS responder on loopback (A8.3), say how it went and quit: 0 when"
        " it could",
    )
    ap.add_argument(
        "--background",
        action="store_true",
        help="start without the window, as Start at login does; the tray icon or a second start"
        " opens it",
    )
    ap.add_argument("--version", action="version", version=f"MusiKata {__version__}")
    a = ap.parse_args(list(argv))
    root = os.path.abspath(os.path.expanduser(a.root)) if a.root else None
    play = os.path.abspath(os.path.expanduser(a.play)) if a.play else None
    heard = os.path.abspath(os.path.expanduser(a.fingerprint)) if a.fingerprint else None
    return Options(root, a.tour, a.tour_only, play, heard, a.keys_check, a.background)


def fingerprint_check(
    path: str,
    fpcalc: str | None,
    run: fingerprint.Runner = fingerprint.run_process,
    say: Callable[[str], object] = print,
) -> int:
    """`--fingerprint FILE`: the file fingerprinted by the fpcalc found (`fpcalc`: a build's own,
    beside its packages), and a line saying so, or why not; 0 when it was."""
    made = fingerprint.made(path, fpcalc, run)
    name = os.path.basename(path)
    if made.value is None:
        say(f"{name}: not fingerprinted: {made.why}")
        return 1
    say(f"{name}: fingerprinted by {fpcalc}, {made.value.length:g} s,"
        f" {len(made.value.fingerprint):,} characters")  # fmt: skip
    return 0


def keys_check(say: Callable[[str], object] = print) -> int:
    """`--keys-check`, a build's test that the PyNaCl, cffi, OpenSSL and python-zeroconf it carries
    work for sync (A8.3, A8.4): a key made, a signature made and checked and one over other bytes
    refused, the key's certificate read back, and the key file and certificate loaded by Python's
    `ssl` from a private temporary folder, as a listener loads them; and python-zeroconf imported
    (its asyncio part, and sync's network edge with it), pure Python as built (A8.3), and a Zeroconf
    made on loopback and closed; a line saying so, or what failed; 0 when all did."""
    try:
        import ssl
        import tempfile

        import nacl
        import zeroconf
        import zeroconf.asyncio  # what sync.net uses, which a frozen build must carry too

        import musikata_core.sync.net  # noqa: F401
        from musikata_core.sync import keys

        key = keys.new_key()
        sig = keys.sign(key, keys.PROOF, b"MusiKata")
        checks = keys.verify(key.public, keys.PROOF, b"MusiKata", sig)
        if not checks or keys.verify(key.public, keys.PROOF, b"-", sig):
            raise ValueError("a signature didn't check as it should")
        if keys.peer_public_key(keys.certificate(key)) != key.public:
            raise ValueError("the certificate didn't give its key back")
        with tempfile.TemporaryDirectory() as folder:
            cert, pem = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
            with open(cert, "wb") as f:
                f.write(keys.certificate_pem(key))
            with open(os.open(pem, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(keys.private_pem(key))
            listener = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            listener.minimum_version = ssl.TLSVersion.TLSv1_3
            listener.load_cert_chain(cert, pem)
        if _compiled(zeroconf.__file__ or ""):
            raise ValueError("python-zeroconf isn't the pure Python it is built as")
        zeroconf.Zeroconf(interfaces=["127.0.0.1"], ip_version=zeroconf.IPVersion.V4Only).close()
    except Exception as e:  # what failed is the answer: an import, PyNaCl, OpenSSL, zeroconf
        say(f"keys: failed: {type(e).__name__}: {e}")
        return 1
    say(f"keys: signed and checked with PyNaCl {nacl.__version__}, the certificate loaded by"
        f" {ssl.OPENSSL_VERSION}, mDNS by python-zeroconf {zeroconf.__version__}")  # fmt: skip
    return 0


def _compiled(package_file: str) -> bool:
    """Whether a package's folder holds a compiled module (a Cython build's)."""
    folder = os.path.dirname(package_file)
    return any(name.endswith((".so", ".pyd")) for _, _, names in os.walk(folder) for name in names)


def root_for(opts: Options, configured: str | None) -> tuple[str | None, bool]:
    """The root a run opens, and whether it is for this run only (R2.1.2): --root, else the
    configured root (R2.1), else for --play the file's own folder (a build's start test needs no
    first start), else None: the first start asks for one."""
    if opts.root is not None:
        return opts.root, True
    if configured is not None:
        return configured, False
    if opts.play is not None:
        return os.path.dirname(opts.play), True
    return None, False


def key_of(index: db.Index) -> str:
    """The key the root's index and caches are kept under (A2.9): its index's folder's name."""
    return os.path.basename(os.path.dirname(index.path))


def cache_of(index: db.Index, env: Mapping[str, str]) -> str:
    """Where the root's cover thumbnails are kept: its caches (R1.5), under its index's key."""
    return os.path.join(roots.caches_dir(env), key_of(index), "covers")


Services = Callable[[Callable[[], sqlite3.Connection]], online_http.Transport]


def lookups_of(
    index: db.Index,
    env: Mapping[str, str],
    shared: settings.Shared,
    clock: Clock,
    services: Services | None = None,
) -> tuple[online_http.Gate, LookupCache, online_http.Client]:
    """The online client every lookup goes through (A7.1), on the thread pool's threads: its gate
    Settings' Online switches as read (R16.2, R13.10), which Settings changes as they change
    (`preferences_of`); its cache the index's `lookup` table and the root's cache folder beside
    the thumbnails (A7.7). `services`, the tour's, plays the services back over the index instead
    of the network (tour.Services, A7.8), lookups allowed."""
    online = replace(shared.online, allowed=True) if services is not None else shared.online
    gate = online_http.Gate(online)
    folder = os.path.join(roots.caches_dir(env), key_of(index), "lookup")
    store = LookupCache(index.read, lambda fn: index.write(fn).result(), folder, clock)
    transport = services(index.read) if services is not None else online_http.urllib_transport
    return gate, store, online_http.Client(gate, transport, store=store, clock=clock)


def remove_stale(env: Mapping[str, str], clock: Clock, keep: str) -> list[str]:
    """Removes the index and caches of every root not opened for 180 days but the one under
    `keep`, the root being opened (A2.9; roots.remove_stale, which logs each)."""
    return roots.remove_stale(roots.roots_dir(env), clock, keep, roots.caches_dir(env))


def open_index(root: str, env: Mapping[str, str], clock: Clock) -> db.Index:
    """The root's index, found or made where A2.9 says. A root that isn't there (R2.10) is shown
    from the index that last opened it, found by its path, and nothing is made in its place; one
    never opened gets an empty index under a hash of its path."""
    base = roots.roots_dir(env)
    if os.path.isdir(root):
        found = roots.find_index(root, base, clock)
    else:
        found = roots.recorded(root, base) or roots.Found(
            os.path.join(base, roots.path_key(root)), roots.path_key(root), False
        )
        os.makedirs(found.folder, exist_ok=True)
    return db.Index(os.path.join(found.folder, "musikata.db"))


@dataclass
class Shell:
    """What a running MusiKata holds: the engine, its window, the bridges and the system's media
    controls."""

    engine: QQmlApplicationEngine
    window: QQuickWindow | None  # None while released, the music playing on (R20.8)
    library: Library
    player: Player
    index: db.Index
    controls: media.MediaControls
    counts: PlayCounts | None = None
    changes: ChangeHistory | None = None
    edit: EditTags | None = None
    ratings: Ratings | None = None
    art: AlbumArt | None = None
    genres: Genres | None = None
    attention: Attention | None = None
    names: NameMerge | None = None
    copies: Duplicates | None = None
    encodings: FixEncoding | None = None
    infer: InferFromPath | None = None
    playlists: Playlists | None = None
    dragging: Dragging | None = None
    smart: SmartPlaylists | None = None
    organize: OrganizeFiles | None = None
    removing: Removing | None = None
    waveforms: Waveforms | None = None
    now: NowPlayingView | None = None
    tints: Tints | None = None
    lyrics: Lyrics | None = None
    mini: MiniPlayer | None = None
    equalizer: EqualizerPanel | None = None
    app_log: applog.AppLog | None = None
    prefs: Preferences | None = None
    lookups: online_http.Client | None = None
    covers_online: FindCovers | None = None
    tags_online: LookUpTags | None = None
    identify: IdentifyBySound | None = None
    find_lyrics: FindLyrics | None = None
    album_lyrics: AlbumLyrics | None = None
    updates: Updates | None = None
    zoom: Zoom | None = None
    title_bar: TitleBar | None = None
    about: About | None = None  # deleted with the engine, its parent
    shortcuts: Sheet | None = None  # the Keyboard shortcuts sheet (R6.9), the engine's too
    navigation: Navigation | None = None  # Back and Forward (R6.11), the engine's too
    sync: Sync | None = None  # Settings › Sync and the card's sync icon (A8.19), and the engine

    sync_panel: SyncPanel | None = None  # a sync problem's panel (R20.23), the engine's too
    anchor: QWindow | None = None  # Windows' media controls' window while it is released

    def unwatch(self, keep_watches: bool = False) -> None:
        """What follows the window lets go of it (`attach_window`'s), the mini player's (R15)
        included; `keep_watches`: the zoom's watch of the system's text size kept, for the window
        made again."""
        if self.mini is not None:
            self.mini.detach()
        if self.now is not None:
            self.now.unwatch()
        if self.navigation is not None:
            self.navigation.unwatch()
        if self.zoom is not None:
            self.zoom.detach(keep_watches)
        if self.title_bar is not None:
            self.title_bar.detach()
        self.library.narrowing.unwatch()

    def release_window(self) -> None:
        """Keep running when no window is open (R20.8): the window closed and deleted, with its
        views, and the music plays on: the engine (its compiled QML and the image providers), the
        player, the queue, the bridges and the system's media controls stay, the controls' Raise
        making the window again (`MediaControls.lift`). On Windows the controls are a window's
        own, and move to a small window of their own, never shown."""
        if self.window is None:
            return
        closing("the window and its views; the music plays on")
        self.unwatch(keep_watches=True)
        window, self.window = self.window, None
        if sys.platform == "win32":  # pragma: no cover - Windows' controls, shown in tier 3
            if self.anchor is None:
                self.anchor = QWindow()
                self.anchor.winId()  # its handle made, for the controls
            self.controls.rebind(self.anchor, windowed=True)
        else:
            self.controls.rebind(None)
        windows.close(window)  # the GIL let go: Qt waits on the render thread (A1.3)
        Shiboken.delete(window)

    def open_window(self) -> QQuickWindow:
        """The window made again after `release_window`, over the same engine and bridges, not
        yet shown: what plays shown as it is."""
        if self.window is not None:
            return self.window
        self.engine.load(QUrl.fromLocalFile(QML))
        made = [o for o in self.engine.rootObjects() if isinstance(o, QQuickWindow)]
        if not made:
            raise RuntimeError(f"{QML} didn't load again")
        window = made[-1]
        assert self.title_bar is not None and self.zoom is not None and self.mini is not None
        assert self.now is not None and self.navigation is not None
        attach_window(window, self.library, self.title_bar, self.zoom, self.mini, self.now,
                      self.navigation)  # fmt: skip
        self.controls.rebind(window)
        self.window = window
        return window

    def close(self) -> None:
        """The windows and their engine first, the mini player's (R15) hidden and let go of, while
        what they bind to is still there; then the system's media controls and the bridges
        (`close_bridges`)."""
        if self.sync is not None:  # sync off: its port closed, its announcement taken back
            closing("sync")
            self.sync.close()
        closing("the windows and their QML engine")
        if self.window is not None:
            self.unwatch()
            windows.close(self.window)  # the GIL let go: Qt waits on the render thread (A1.3)
        elif self.zoom is not None:
            self.zoom.detach()  # its watches, kept for a window never made again
        Shiboken.delete(self.engine)
        close_bridges(
            self.player, self.counts, self.library, self.index, self.controls, self.changes,
            self.edit, self.ratings, self.art, self.genres, self.attention, self.names,
            self.copies, self.encodings, self.infer, self.playlists, self.dragging, self.smart,
            self.organize, self.removing, self.waveforms, self.now, self.tints, self.lyrics,
            self.mini, self.equalizer, self.app_log, self.prefs, self.covers_online,
            self.tags_online, self.identify, self.find_lyrics, self.album_lyrics, self.updates,
            self.sync_panel,
        )  # fmt: skip
        if self.anchor is not None:  # pragma: no cover - Windows' only
            self.anchor.destroy()


def close_bridges(
    player: Player,
    counts: PlayCounts | None,
    library: Library,
    index: db.Index,
    controls: media.MediaControls | None = None,
    changes: ChangeHistory | None = None,
    edit: EditTags | None = None,
    ratings: Ratings | None = None,
    art: AlbumArt | None = None,
    genres: Genres | None = None,
    attention: Attention | None = None,
    names: NameMerge | None = None,
    copies: Duplicates | None = None,
    encodings: FixEncoding | None = None,
    infer: InferFromPath | None = None,
    playlists: Playlists | None = None,
    dragging: Dragging | None = None,
    smart: SmartPlaylists | None = None,
    organize: OrganizeFiles | None = None,
    removing: Removing | None = None,
    waveforms: Waveforms | None = None,
    now: NowPlayingView | None = None,
    tints: Tints | None = None,
    lyrics: Lyrics | None = None,
    mini: MiniPlayer | None = None,
    equalizer: EqualizerPanel | None = None,
    app_log: applog.AppLog | None = None,
    prefs: Preferences | None = None,
    covers_online: FindCovers | None = None,
    tags_online: LookUpTags | None = None,
    identify: IdentifyBySound | None = None,
    find_lyrics: FindLyrics | None = None,
    album_lyrics: AlbumLyrics | None = None,
    updates: Updates | None = None,
    sync_panel: SyncPanel | None = None,
) -> None:
    """Closes what a window bound to, once it has gone: the system's media controls, the playback
    thread, the waveforms' thread (before the worker processes end), the cover colors' thread
    (before the index closes), the Edit tags panel's, Album
    art's, the merges', Fix encoding…'s and Infer from path's saves and Organize files' moves
    (stopped before their next file) and threads, the playlists' changes (an export stopped) and the
    smart playlists' checks, Needs attention's dismissals and watching, the ratings' save and
    watching, the play counts (their file written), the change history's thread, the watcher, the
    scan's thread and the worker processes, and the index; then deletes them (`release`)."""
    if controls is not None:
        controls.close()
    closing("the player: what's playing kept, the playback thread ended")
    player.close()
    closing("the threads of the waveforms, the cover colors and the tools")
    if waveforms is not None:
        waveforms.close()
    if tints is not None:
        tints.close()
    if lyrics is not None:
        lyrics.close()
    if equalizer is not None:
        equalizer.shut()
    if app_log is not None:
        app_log.close()
    if prefs is not None:
        prefs.shut()
    if edit is not None:
        edit.close()
    if art is not None:
        art.shut()
    if covers_online is not None:
        covers_online.shut()
    if tags_online is not None:
        tags_online.shut()
    if identify is not None:
        identify.shut()
    for found_lyrics in (find_lyrics, album_lyrics):
        if found_lyrics is not None:
            found_lyrics.shut()
    if updates is not None:
        updates.shut()
    if sync_panel is not None:
        sync_panel.close()  # a choice being saved waited for
    if genres is not None:
        genres.shut()
    if names is not None:
        names.shut()
    if copies is not None:
        copies.shut()
    if encodings is not None:
        encodings.shut()
    if infer is not None:
        infer.shut()
    if playlists is not None:
        playlists.shut()
    if smart is not None:
        smart.shut()
    if organize is not None:
        organize.shut()
    if removing is not None:
        removing.shut()
    if dragging is not None:
        dragging.close()
    if attention is not None:
        attention.close()
    if ratings is not None:
        ratings.close()
    closing("the play counts and the change history, their files written")
    if counts is not None:
        counts.close()
    if changes is not None:
        changes.close()
    closing("the library: its watcher, its scan's thread and the worker processes")
    library.close()
    closing("the index")
    index.close()
    release(
        controls, counts, edit, art, genres, names, copies, encodings, infer, playlists, dragging,
        smart, organize, removing, attention, ratings, changes, lyrics, now, mini, equalizer,
        app_log, prefs, player, waveforms, tints, library, covers_online, tags_online, identify,
        find_lyrics, album_lyrics, updates,
    )  # fmt: skip


def closing(what: str) -> None:
    """A step of closing a window, in the App log (R14.1), before it is taken: a close that never
    ends names the step it stopped in."""
    log.info("closing %s", what)


def release(*objects: QObject | None) -> None:
    """Deletes a closed window's QObjects (each with its children: the models, the pages, the
    watchers and their timers) here, on the GUI thread, at once, whatever still refers to them:
    never by a garbage collection on another thread while this one delivers them an event (A1.3).
    At once, not later (deleteLater): each has closed, its threads ended, and it is deleted from
    a queued call or after the event loop has ended, never from inside its own signal."""
    for o in objects:
        if o is not None and Shiboken.isValid(o):
            Shiboken.delete(o)


def load(
    root: str,
    env: Mapping[str, str],
    clock: Clock,
    pool: Callable[[], Executor] = workers.pool,
    playback: Callable[[], Engine] = Engine,
    given: bool = False,
    controls: Callable[[Player, QQuickWindow, media.Art], media.MediaControls] = media.start,
    keep: bool = True,
    services: Services | None = None,
    then: Then | None = None,
) -> Shell:
    """The window over the root's index, not yet shown, the root watched once scanned (A2.4).
    `playback` makes the playback thread's engine (a test's plays generated audio on a device it
    chooses). `given`: the root is for this run only, and the window's title names it (R2.1.2).
    A root that isn't there opens with its library as it was (R2.10). `controls` starts the
    system's media controls over the player, the window and the cover cache (A4.5). `keep`: what
    was playing comes back, cued, and is kept from now on (R1.8, `keep_playing`). `services` plays
    the online services back for the tour (`lookups_of`), GitHub's answer to the update check
    among them (`updates_of`); `then` is what starts once MusiKata has closed, after Update
    (R1.9)."""
    index = open_index(root, env, clock)
    missing = not os.path.isdir(root)
    shared = settings.load(settings.shared_path(env), home_of(env))  # Playback's (R13.7)
    # the root's own settings (R13.9), a new root's copied from the configured root's (R13.9.1)
    found = root_settings(root, shared.root, missing)
    live = Live(found, root)
    # the root's Tags settings (R13.3): the history's, and what a save writes with (R4.7.1, R4.7.2)
    tags_settings = found.tags
    # the user's own path patterns (R3.3), which tags match path is worked out with (R3.9), and
    # the articles the sort keys skip (R2.13)
    user = tags_settings.patterns
    refuse_patterns(root, user)
    index.write(lambda c: index_folders.set_user_patterns(c, user)).result()
    index.write(lambda c: albums.set_articles(c, tags_settings.articles)).result()
    cache = cache_of(index, env)
    gate, lookup_cache, lookups = lookups_of(index, env, shared, clock, services)
    # what Find online… and Find covers online look up with (R16.4, R16.2); R16.2's buttons are
    # Settings', given once it is made
    looking = Lookups(lookups, online=lambda: gate.online)
    library = Library(
        root, index, home_of(env), pool, clock=clock, watching=shared.watch, missing=missing,
        given=given, trim=functools.partial(trim_cache, cache), remembered=remembered_in(index),
    )  # fmt: skip
    library.set_skip(found.skip, rescan=False)  # the folders to skip (R2.3.1, R13.2)
    # a root whose .musikata can't be written is read-only, whatever the history's setting: no
    # Undo could be kept for a change to its files (R1.5.2)
    library.set_read_only(not missing and not root_writable(root))
    player = Player(
        root,
        playback(),
        refuse=library.unplayable,
        read=index.read,
        playback=shared.playback,
        clock=clock,
        equalizer=shared.equalizer,
        preview=playback,  # the preview players' own engine (R7.11)
    )
    player.nowPlaying.connect(library.show_playing)
    # the waveforms of the song shown and the next, on the worker processes (R11.1.1, A5.1)
    waveforms = Waveforms(root, index, library.workers, broken=library.workers_broken)
    player.nowPlaying.connect(waveforms.show)
    player.nextSong.connect(waveforms.ahead)
    library.reachChanged.connect(
        player.reach_changed
    )  # the song playing ends, nothing after (R2.10)
    library.property("folders").play.connect(player.play_songs)
    counts = None
    make = Once(
        functools.partial(
            settings.computer_id, settings.shared_path(env), home_of(env), computer_name()
        )
    )
    if keep:
        keep_playing(player, root, index, shared, env, clock, make)
        counts = count_plays(player, library, root, index, shared, clock, make)
    # where each rating goes (R10.3, R10.4): its file, or ratings.json, as the root's settings say
    index.write(lambda c: set_everything(c, not tags_settings.write_ratings))
    writing = Writing(root, index, file_writer(tags_settings), tags_settings.write_ratings, clock)
    live.writing = writing
    changes = keep_history(
        library, root, index, shared, clock, make, missing, tags_settings, writing
    )
    # the sync log's logging edge (A8.10, R20.13): every save, and every value kept beside the
    # files, logs through it once sync's engine attaches this folder's log, while it is paired
    journal = sync_journal.Journal(
        now_ms=lambda: int(clock.now().timestamp() * 1000),
        name=lambda: shared.computer_name or computer_name(),
    )
    changes.journal = journal
    # a save refused for want of its entry: the root read-only from then on (R4.9, R1.5.2); an
    # undo, which changes the files as a save does, waits while it is
    changes.refused = functools.partial(library.set_read_only, True)
    changes.read_only = lambda: library.read_only
    library.writableChanged.connect(changes.changed)
    library.writableChanged.connect(changes.messageChanged)
    # Fix encoding… (R4.10), from Needs attention and the Edit tags panel
    fix = FixEncoding(
        root, index.read, writing, changes, saved=library.saved, undoable=tags_settings.history,
        available=lambda: bool(library.property("available")), model=library.property("attention"),
    )  # fmt: skip
    # Infer from path (R3): from Folders, the selection bars, an album, the panel, Needs attention
    infer = InferFromPath(
        root, index.read, writing, changes, saved=library.saved, undoable=tags_settings.history,
        available=lambda: bool(library.property("available")), home=home_of(env),
    )  # fmt: skip
    # Look up tags (R16.5): from an album's page, the panel and Needs attention's album entries
    tags_online = LookUpTags(
        root, index.read, writing, changes, lookups=looking, saved=library.saved,
        undoable=tags_settings.history, available=lambda: bool(library.property("available")),
    )  # fmt: skip
    # Identify by sound (R16.6): from Needs attention and the panel, on any selection of songs
    identify = IdentifyBySound(
        root, index.read, writing, changes, lookups=looking, saved=library.saved,
        undoable=tags_settings.history, available=lambda: bool(library.property("available")),
    )  # fmt: skip
    edit = EditTags(
        root, index.read, tags_settings, changes, saved=library.saved, write=writing,
        home=home_of(env), available=lambda: bool(library.property("available")), encodings=fix,
        infer=infer, lookup=tags_online, identify=identify,
    )  # fmt: skip
    library.reloaded.connect(edit.refresh)  # a scan, a save or an undo changed the rows
    rating = rate_songs(library, player, root, index, writing, changes, clock, missing)
    engine = QQmlApplicationEngine()
    covers = Covers(root, index.read, cache)
    serve(engine, "covers", covers)  # its first image asked for here, on the GUI thread (A1.3)
    # the covers' colors (R6.2.2), picked off the GUI thread and kept beside their thumbnails
    tints = Tints(covers.image, cache)
    tints.set_on(shared.appearance.tint)  # Tint views with the cover's color (R13.8)
    # Now Playing (R11.4), its visualization (R11.4.5) and the analyzer's bands and speed (R11.3.1)
    # as the shared settings keep them
    look = shared.appearance
    now = NowPlayingView(
        player, index.read, shared.playback.replaygain, look.visualization,
        keep=player.remember_appearance, bands=look.analyzer_bands, seconds=look.analyzer_seconds,
        sand=look.cymatic_sand, cycle=look.cymatic_cycle, every=look.cymatic_cycle_seconds,
        motion=look.reduce_motion,
    )  # fmt: skip
    # the lyrics of the song shown (R17), the switch kept as the visualization is, saved where the
    # root's settings say (R13.11) through the batch and the change history
    words = Lyrics(
        player, root, writing, changes, saved=library.saved, on=look.lyrics,
        keep=player.remember_appearance, setting=lambda: live.root.lyrics,
        available=lambda: bool(library.property("available")),
        legacy=index_playlists.legacy_encoding(),
    )  # fmt: skip
    words.read_only = lambda: library.read_only  # Add… and Edit… wait (R1.5.2)
    library.writableChanged.connect(words.changed)
    # Find online… of the lyrics shown and an album's Find lyrics (R17.4): looked up as covers are
    # (`looking`), saved where the root's settings say as Edit… saves (R13.11, R4.9)
    find_lyrics = FindLyrics(
        root, writing, changes, looking, saved=library.saved, setting=lambda: live.root.lyrics,
        available=lambda: bool(library.property("available")),
        legacy=index_playlists.legacy_encoding(),
    )  # fmt: skip
    words.find_online = find_lyrics.open
    album_lyrics = AlbumLyrics(
        root, index.read, writing, changes, looking, saved=library.saved,
        setting=lambda: live.root.lyrics, available=lambda: bool(library.property("available")),
        legacy=index_playlists.legacy_encoding(),
    )  # fmt: skip
    # the mini player (R15), a mode of the one window: its layout, Stay on top and places as kept,
    # the mode the window closed in, its full-size place and full size's own Stay on top, what
    # changes kept on the thread that keeps the rest
    mini = MiniPlayer(
        player, index.read, shared.mini_player, shared.window, keep=player.remember_mini,
        keep_window=functools.partial(keep_window, player, env), motion=look.reduce_motion,
    )  # fmt: skip
    # the Equalizer panel (R19.2), over the player's equalizer, its genre table offering the
    # library's genres and the genre list (R9.6)
    panel = EqualizerPanel(
        player, index.read,
        tags_settings.genres if tags_settings.genres is not None else index_genres.BUILT_IN,
    )  # fmt: skip
    # ⋮ › Show app log (R14.4)
    app_log = applog.AppLog(applog.file_of(env))
    thumbs = ArtImages()
    serve(engine, "albumart", thumbs)
    album_art = AlbumArt(
        root, index.read, writing, changes, saved=library.saved, images=thumbs,
        available=lambda: bool(library.property("available")), cover=lambda: live.root.art,
        lookups=looking,
    )  # fmt: skip
    # Needs attention's Find covers online (R16.4.1), its covers found served to QML
    found_covers = ArtImages()
    serve(engine, "foundcovers", found_covers)
    covers_online = FindCovers(
        root, index.read, writing, changes, lookups=looking, saved=library.saved,
        images=found_covers, available=lambda: bool(library.property("available")),
        cover=lambda: live.root.art,
    )  # fmt: skip
    genre_tools = Genres(
        root, index.read, writing, changes, saved=library.saved, same=tags_settings.same_genres,
        undoable=tags_settings.history, available=lambda: bool(library.property("available")),
    )  # fmt: skip
    library.reloaded.connect(genre_tools.refresh)  # R9.5's banner, after a scan or a save
    genre_tools.refresh()
    changes.plays = plays_back(counts.change if counts is not None else None, make)  # R2.12
    # playlists (R8): made in the root's playlists folder (R13.6), changed through the store
    lists_settings = found.playlists
    store = index_playlists.Store(
        root, index, lists_settings.folder, relative=lists_settings.relative,
        kind=lists_settings.encoding,
    )  # fmt: skip
    store.journal = journal  # each change logged in a paired library (A8.10)
    lists = Playlists(
        store, library, index.read, say=changes.say, offer=changes.offer,
        available=lambda: bool(library.property("available")), home=home_of(env),
    )  # fmt: skip
    library.writableChanged.connect(lists.changed)  # its editNote (R1.5.2)
    # smart playlists (R8.9): made and edited through the store, and kept current after a scan,
    # a save or a rating (the library read again) and after plays
    smart = SmartPlaylists(
        store, library, index.read, clock, say=changes.say, rename=lists.startRename,
        available=lambda: bool(library.property("available")),
    )  # fmt: skip
    library.writableChanged.connect(smart.changed)  # its saveLater (R1.5.2)
    library.reloaded.connect(smart.poke)
    if counts is not None:
        counts.changed.connect(smart.pokePlays)
    # drag and drop (R6.10, R8.5): onto playlists through `lists`, onto the queue through `player`
    dragging = Dragging(root, index.read, library, lists, player, say=changes.say)
    files = organize_files(root, index, library, changes, store, lists, dragging, live,
                           home_of(env), clock)  # fmt: skip
    # Move to trash and Ignore this folder (R2.11, R2.11.1), between the library's scans
    removing = Removing(root, index, library, changes,
                        available=lambda: bool(library.property("available")))  # fmt: skip
    needs, names, copies = attend(
        library, root, index, clock, edit, album_art, genre_tools, writing, changes, tags_settings,
        missing, counts, fix, infer, store, found.art.attention_min, covers_online,
        tags_online, identify,
    )  # fmt: skip
    # the Problems panel (R2.8.1): docked where Edit tags opens, its fixes Needs attention's
    problems_panel = ProblemsPanel(library, index.read, edit=edit, needs=needs, removing=removing,
                                   parent=engine)  # fmt: skip
    # the Settings dialog (R13), its changes given to what they change (`Live`)
    live.parts = Parts(library, index, changes, edit, fix, infer, names, genre_tools, panel, files,
                       store, tags_online, identify)  # fmt: skip
    # Review…'s folders show the file in Folders, and Ignore dismisses the group (R2.12); its ▶
    # previews a copy (R7.11)
    copies.show = library.showFile
    copies.dismiss = needs.ignore
    # Text size (R13.8) and the system's text size scale the whole interface (R18.3)
    zoom = Zoom(shared.appearance.text_size, scaling.system_text())
    # the cover of what's playing in the lists (R2.6.1): its bars' shape, and Reduce motion's
    playing_covers = PlayingCovers(look.reduce_motion, parent=engine)
    # Settings › Sync and the card's sync icon (R13.12, R20.7, A8.19): the engine made once sync
    # is on with this root open, and kept off while the root can't be written (R20.1)
    sync = sync_of(env, shared, player, missing, library, root, key_of(index), found.skip,
                   journal, live, clock, index)  # fmt: skip
    follow_sync(sync, library, player, changes, needs)
    # a sync problem's panel (R20.23), docked where the other two are
    sync_panel = SyncPanel(
        root, library.property("attention"), index.read, sync, changes, writing, art.to_trash,
        others=(edit, problems_panel), library=library, saved=library.saved, moved=library.rescan,
        available=lambda: bool(library.property("available")), parent=engine,
    )  # fmt: skip
    problems_panel.settle.connect(sync_panel.settle)
    prefs = preferences_of(root, env, found, shared, live, player, now, tints, mini, library,
                           panel, index.read, gate, lookup_cache, zoom, playing_covers,
                           sync)  # fmt: skip
    # the zoom keys (R13.8, R18.3): a size set and kept as Settings' Text size row's, and said
    zoom.keep = lambda size: prefs.set("appearance.text_size", size)
    zoom.say = changes.say
    looking.allow = lambda: prefs.set("online.allowed", True)  # R16.2's Allow online lookups
    looking.settings = functools.partial(open_settings, prefs, "online")
    # ⋮ › Check for updates… and the weekly check (R1.9), when GitHub answered kept as Settings'
    # changes are (A2.10)
    updates = updates_of(index, env, clock, player, services, then)
    # ⋮ › About MusiKata and Quit MusiKata (R6.6): what this build carries, read once
    about = About(facts_of(), parent=engine)
    shortcuts = Sheet(parent=engine)  # F1 and ⋮ › Keyboard shortcuts (R6.9)
    # Back and Forward (R6.11): the window's one history of the places opened in it
    navigation = Navigation(library, now, parent=engine)
    title_bar = TitleBar()
    engine.setInitialProperties(
        {
            "library": library,
            "player": player,
            "history": changes,
            "edit": edit,
            "ratings": rating,
            "art": album_art,
            "genres": genre_tools,
            "attention": needs,
            "problems": problems_panel,
            "syncPanel": sync_panel,
            "names": names,
            "copies": copies,
            "encodings": fix,
            "infer": infer,
            "playlists": lists,
            "dragging": dragging,
            "smart": smart,
            "organize": files,
            "removing": removing,
            "waveforms": waveforms,
            "nowPlaying": now,
            "tints": tints,
            "playingCovers": playing_covers,
            "lyrics": words,
            "mini": mini,
            "equalizer": panel,
            "appLog": app_log,
            "settings": prefs,
            "coversOnline": covers_online,
            "tagsOnline": tags_online,
            "identify": identify,
            "findLyrics": find_lyrics,
            "albumLyrics": album_lyrics,
            "updates": updates,
            "about": about,
            "shortcuts": shortcuts,
            "navigation": navigation,
            # whether the keyboard is the input in use: the app's one filter (R18.2)
            "input": lastinput.installed(),
            "titleBar": title_bar,  # the window's own header and buttons (R6.4)
            "zoom": zoom,  # the interface's scale and the zoom keys' (R18.3)
        }  # fmt: skip
    )
    waveitem.register()
    spectrumitem.register()
    analyzeritem.register()
    discitem.register()
    radialitem.register()
    cymaticitem.register()
    curveitem.register()
    engine.load(QUrl.fromLocalFile(QML))
    objects = engine.rootObjects()
    if not objects or not isinstance(objects[0], QQuickWindow):
        Shiboken.delete(engine)
        # none left for a collection (A1.3)
        close_bridges(player, counts, library, index, changes=changes, edit=edit, ratings=rating,
                      art=album_art, genres=genre_tools, attention=needs, names=names,
                      copies=copies, encodings=fix, infer=infer, playlists=lists,
                      dragging=dragging, smart=smart, organize=files,
                      removing=removing, waveforms=waveforms, now=now,
                      tints=tints, lyrics=words, mini=mini, equalizer=panel,
                      app_log=app_log, prefs=prefs, covers_online=covers_online,
                      tags_online=tags_online, identify=identify, find_lyrics=find_lyrics,
                      album_lyrics=album_lyrics, updates=updates,
                      sync_panel=sync_panel)  # fmt: skip
        raise RuntimeError(f"{QML} didn't load")
    window = objects[0]
    zoom.scaled.connect(title_bar.rescaled)  # macOS's buttons' room in the content's pixels
    scaling.watch_system(zoom)  # GNOME's text size followed on Wayland (R18.3)
    # the window's mode (R15.1): its flags and limits before it shows; the title bar's edges and
    # macOS's title only in full size
    mini.modeChanged.connect(title_bar.set_mini)
    mini.set_scale(zoom.factor)
    zoom.scaled.connect(mini.set_scale)
    attach_window(window, library, title_bar, zoom, mini, now, navigation)
    return Shell(
        engine, window, library, player, index, controls(player, window, covers.file), counts,
        changes, edit, rating, album_art, genre_tools, needs, names, copies, fix, infer, lists,
        dragging, smart, files, removing, waveforms, now, tints, words, mini, panel, app_log,
        prefs, lookups, covers_online, tags_online, identify, find_lyrics, album_lyrics, updates,
        zoom, title_bar, about, shortcuts, navigation, sync, sync_panel,
    )  # fmt: skip


def sync_of(
    env: Mapping[str, str],
    shared: settings.Shared,
    player: Player,
    missing: bool,
    library: Library,
    root: str = "",
    index: str = "",
    skip: Iterable[str] = (),
    journal: sync_journal.Journal | None = None,
    live: Live | None = None,
    clock: Clock | None = None,
    db_index: db.Index | None = None,
) -> Sync:
    """Sync's bridge for this root (A8.19): its fields and this computer's name kept in the shared
    settings on the player's keeping thread, as Settings' are; its engine, made the first time
    sync is on, or at once when the root holds a cluster (it was paired: its copies, the card's
    icon and the notice show while sync is off), with this computer's key from the shared settings
    folder (R20.2) and its id (A2.8), on the root, its index's key (`index`, A2.9), the folders
    the scan skips (`skip`, R2.3.1: what an empty folder may still hold, R20.11) and whether its
    first scan has ended (the size a pairing tells, `RootFolder`); kept off while
    the root isn't there or can't be written (R20.1), followed as a refused save finds it so; and
    the network's changes passed on (A8.6). The folder's side is given the app's `journal`
    (A8.10), the system's trash (`art.to_trash_at`), the batch writer's tags written with the
    root's settings as Settings has them now (`live`: the ID3 version, modification times, the
    rating scale) and whether its history is kept (R13.3), the root's index (`db_index`, where
    sync's scan keeps its reads, A8.12) and the songs R2.10.1's question holds."""
    path, home, name = settings.shared_path(env), home_of(env), computer_name()

    def keep(fields: Mapping[str, object]) -> None:
        given = dict(fields)
        player.remember_settings(lambda: settings.set_shared(path, home, name, "sync", **given))

    def keep_name(display: str) -> None:
        player.remember_settings(lambda: settings.set_computer_name(path, home, display))

    # the first scan of this run ended: until then a pairing's size is the scan's walk's, the
    # index holding only what it has read so far (a folder just chosen at the first start, R2.1)
    scanned = threading.Event()
    library.scanningChanged.connect(lambda: None if library.scanning else scanned.set())
    folder = (
        sync_engine.RootFolder(
            root, roots.roots_dir(env), roots.caches_dir(env), skip, index, scanned.is_set
        )
        if root and not missing
        else None
    )

    def make(
        config: sync_engine.Config,
        on_state: Callable[[sync_engine.State], None],
        on_reached: Callable[[], None],
    ) -> EngineLike:
        computer = settings.computer_id(path, home, name) or ""
        side: dict[str, Any] = {"journal": journal, "trash": art.to_trash_at,
                                "index": db_index, "held": library.held_songs}  # fmt: skip
        if live is not None and folder is not None:
            side["history_on"] = lambda: live.root.tags.history
            at = clock if clock is not None else SystemClock()
            side["write_tags"] = sync_folder.tag_writer(
                folder.root, lambda: sync_log.iso(int(at.now().timestamp() * 1000)),
                lambda: write_options(live),
            )  # fmt: skip
        return engine_maker(settings.shared_dir(env), computer, folder, **side)(
            config, on_state, on_reached
        )

    held = folder is not None and holds_cluster(root)
    sync = Sync(shared.sync, shared.computer_name or name, make, keep, keep_name,
                blocked_text(missing, library.read_only), held=held, index=index,
                journal_=journal)  # fmt: skip
    library.writableChanged.connect(
        lambda: sync.set_blocked(blocked_text(missing, library.read_only))
    )
    watch_network(sync)
    return sync


def write_options(live: Live) -> dict[str, Any]:
    """How a song's tags are written, as the root's Settings say now (R4.7.1, R4.7.2, R10.4.1):
    `tags.save`'s ID3 version, modification times and rating scale."""
    t = live.root.tags
    return {"id3_version": t.id3_version, "keep_mtime": t.keep_modified_times,
            "rating_scale": t.rating_scale}  # fmt: skip


def follow_sync(
    sync: Sync, library: Library, player: Player, changes: ChangeHistory, needs: Attention
) -> None:
    """Sync's engine told what it follows (A8.19): each scan of the folder ended (sync scans it
    too), the song that stopped playing (its changes set aside tried again, A8.17); and Change
    history given the cluster's names for the received batches' lines (X11), and the message bar
    what sync says of a shared folder's claim (R20.20); and Needs attention its listings, and other
    copies' dismissals (R20.24)."""
    library.scanEnded.connect(sync.scanned)
    player.nowPlaying.connect(sync.playing)
    sync.membersChanged.connect(changes.set_members)
    sync.said.connect(changes.say)
    sync.dismissing.connect(needs.take_dismissals)  # R20.24
    needs.took.connect(sync.took)
    attention_page = library.property("attention")  # its Sync group (R20.23)
    sync.grouped.connect(attention_page.set_sync)
    attention_page.set_sync(*sync.group())


_NETWORK: list[bool] = []  # whether the system's network information was asked for, once


def watch_network(sync: Sync) -> None:
    """The network's changes (`QNetworkInformation`, the system's backend) passed to sync, which
    reconnects at once and makes its announcement anew (A8.6); none where the system has no
    backend."""
    from PySide6.QtNetwork import QNetworkInformation

    if not _NETWORK:
        _NETWORK.append(QNetworkInformation.loadDefaultBackend())
    info = QNetworkInformation.instance() if _NETWORK[0] else None
    if info is None:
        return
    info.reachabilityChanged.connect(sync.network_changed)
    info.transportMediumChanged.connect(sync.network_changed)


def attach_window(
    window: QQuickWindow,
    library: Library,
    title_bar: TitleBar,
    zoom: Zoom,
    mini: MiniPlayer,
    now: NowPlayingView,
    navigation: Navigation,
) -> None:
    """What follows the window, given it as it loads, and again when it is made anew after a
    release (R20.8, `Shell.open_window`); `Shell.unwatch` lets go of it."""
    title_bar.attach(window)  # its flags before it shows; its edges seen before lastinput's filter
    zoom.attach(window)
    library.narrowing.watch(window)  # the sidebar narrowed to its icons when narrow (R6.3)
    lastinput.installed().watch(window)  # the keys or the pointer in use (R18.2)
    mini.attach(window)  # the window's mode (R15.1): its flags and limits before it shows
    now.watch(window)  # its 3D analyzer's controls shown on a mouse move or key press (R11.4.2)
    navigation.watch(window)  # the mouse's Back and Forward buttons and the swipe (R6.11)
    # where the root can't be watched, gaining focus rescans it (R2.4)
    window.activeChanged.connect(lambda: library.window_active(window.isActive()))


def keep_window(player: Player, env: Mapping[str, str], **fields: object) -> None:
    """The window's mode and full-size place (R15.1, R15.2): kept in the shared settings on the
    thread that keeps the rest of them."""
    path, home, name = settings.shared_path(env), home_of(env), computer_name()
    player.remember_settings(functools.partial(settings.set_window, path, home, name, **fields))


def updates_of(
    index: db.Index,
    env: Mapping[str, str],
    clock: Clock,
    player: Player,
    services: Services | None = None,
    then: Then | None = None,
) -> Updates:
    """The update check's dialog (R1.9) over a client of its own: one only GitHub passes, as the
    check is its own asking and no lookup of R16.2's (musikata_core.update), with no cache, so a
    check asks again; the tour's plays GitHub back (`services`). When GitHub answered is kept in
    the shared settings on the player's keeping thread; Update's file is downloaded into the
    caches (R1.5) unless it is the AppImage, whose new file goes beside it; what starts after
    Update is `then`'s, and MusiKata quits from the event loop (windows.quit_later, A1.3)."""
    path, home, name = settings.shared_path(env), home_of(env), computer_name()
    transport = services(index.read) if services is not None else online_http.urllib_transport
    client = online_http.Client(lambda service: service == update.SERVICE, transport, clock=clock)
    folder = os.path.join(roots.caches_dir(env), "updates")

    def keep(when: str) -> None:
        player.remember_settings(
            lambda: settings.set_shared(path, home, name, "online", updates_checked=when)
        )

    def finish(argv: Sequence[str]) -> None:
        if then is not None:
            then.set(argv)
        windows.quit_later()

    return Updates(client, lambda: update.where_of(env, folder), keep=keep, finish=finish,
                   clock=clock)  # fmt: skip


def open_settings(prefs: Preferences, group: str) -> None:
    """Settings opened at `group` (R16.2's Settings…: at Online)."""
    prefs.open()
    prefs.choose(group)


def remembered_in(index: db.Index) -> Remembered:
    """Where Folders was left on this computer, from the root's index, and kept there as it
    changes, on the writer thread, so Folders opens there next time (R2.9.1)."""
    found = index_folders.remembered(index.read())
    folder, mode = found if found is not None else ("", Remembered().mode)

    def keep(folder: str, mode: str) -> None:
        index.write(lambda c: index_folders.set_remembered(c, folder, mode))

    return Remembered(folder, mode, keep)


def root_settings(root: str, configured: str | None, missing: bool) -> settings.Root:
    """The root's own settings (R13.9): its settings.json, or, the first time it is opened, a
    copy of the configured root's, written into its .musikata when that can be written
    (R13.9.1); the defaults for a root that isn't there (R2.10). Each value it can't use is
    logged, its default used."""
    if missing:
        return settings.Root()
    text, source = settings.first_settings(root, configured)
    if source == "copied":
        log.info("%s has no settings of its own: it starts with %s's (R13.9.1)", root, configured)
    found = settings.parse_root(text) if text is not None else settings.Root()
    for problem in found.problems:
        log.warning("%s: %s", settings.root_path(root), problem)
    return found


def root_writable(root: str) -> bool:
    """Whether the root's own settings can be written (R1.5.2): its .musikata, or the root where
    it isn't made yet."""
    folder = os.path.join(root, settings.ROOT_DIR)
    return os.access(folder if os.path.isdir(folder) else root, os.W_OK)


@dataclass
class Parts:
    """What the root's own settings reach once the window is made (`Live.apply`)."""

    library: Library
    index: db.Index
    changes: ChangeHistory
    edit: EditTags
    fix: FixEncoding
    infer: InferFromPath
    names: NameMerge
    genres: Genres
    panel: EqualizerPanel
    organize: OrganizeFiles
    store: index_playlists.Store
    lookup: LookUpTags | None = None
    identify: IdentifyBySound | None = None


class Live:
    """The root's own settings as they are now (R13.9): what reads them when it writes (a save's
    files, covers, lyrics, the organize layout) reads `root`, and a change made in Settings is
    given to what holds its own copy (`apply`), so it takes effect at once (R13.1)."""

    def __init__(self, root: settings.Root, music: str = "") -> None:
        self.root, self.music = root, music
        self.writing: Writing | None = None
        self.parts: Parts | None = None

    def apply(self, new: settings.Root) -> None:
        old, self.root = self.root, new
        p, t = self.parts, new.tags
        if self.writing is not None:
            self.writing.set_settings(file_writer(t), t.write_ratings)
        if p is None:
            return
        if t.write_ratings != old.tags.write_ratings:  # each rating where it is kept (R10.3)
            p.index.write(lambda c: set_everything(c, not t.write_ratings))
        p.changes.set_settings(t)
        p.edit.set_settings(t)
        for undoable in (p.fix, p.infer, p.names, p.genres, p.lookup, p.identify):
            if undoable is not None:
                undoable.set_undoable(t.history)
        if t.same_genres != old.tags.same_genres:
            p.genres.set_same(t.same_genres)
        p.panel.set_genre_list(t.genres if t.genres is not None else index_genres.BUILT_IN)
        p.organize.set_settings(t.layout or patterns.LAYOUT, t.patterns)
        if t.patterns != old.tags.patterns:  # every folder worked out again (R3.9)
            refuse_patterns(self.music, t.patterns)
            user = list(t.patterns)
            p.library.rewrite(lambda c: index_folders.set_user_patterns(c, user))
        if t.articles != old.tags.articles:  # every sort key made again (R2.13)
            articles = list(t.articles)
            p.library.rewrite(lambda c: albums.set_articles(c, articles))
        p.store.folder = new.playlists.folder
        p.store.relative, p.store.kind = new.playlists.relative, new.playlists.encoding
        model = p.library.property("attention")
        if t.same_genres != old.tags.same_genres or new.art != old.art:
            model.same = [tuple(g) for g in t.same_genres]
            model.min_side = new.art.attention_min
            model.refresh()
        if new.skip != old.skip:
            p.library.set_skip(new.skip)


def preferences_of(
    root: str,
    env: Mapping[str, str],
    found: settings.Root,
    shared: settings.Shared,
    live: Live,
    player: Player,
    now: NowPlayingView,
    tints: Tints,
    mini: MiniPlayer,
    library: Library,
    panel: EqualizerPanel,
    read: Callable[[], sqlite3.Connection],
    gate: online_http.Gate,
    lookup_cache: LookupCache,
    zoom: Zoom | None = None,
    playing_covers: PlayingCovers | None = None,
    sync: Sync | None = None,
) -> Preferences:
    """The Settings dialog (R13) over the root's settings and the shared ones as read: a change
    of the root's given to `live` and written to its settings.json, a shared one given to what
    it changes (the player, Now Playing, the tints, the mini player, the library's watching, the
    online lookups' gate, the interface's scale, `zoom`, the covers of what's playing,
    `playing_covers`) and kept in the shared settings.json, each file written on the player's
    keeping thread (A1.3). Match system follows the system's color scheme (R6.2); Clear lookup
    cache shows and empties `lookup_cache` (R13.10)."""
    path, home, name = settings.shared_path(env), home_of(env), computer_name()
    missing = not os.path.isdir(root)

    def keep_root(done: Change) -> None:
        group, fields = done.group, dict(done.fields)
        journal = sync.journal if sync is not None else None
        player.remember_settings(lambda: keep_root_settings(root, group, fields, journal))

    def shared_changed(group: str, fields: Mapping[str, object]) -> None:
        given = dict(fields)
        if group == "playback":
            player.set_playback(**given)  # kept on its own (R7.5, R7.7, R1.8)
            if "replaygain" in given:
                now.set_replaygain(str(given["replaygain"]))
            return
        if group == "appearance" and "analyzer_bands" in given:
            now.setBands(int(given["analyzer_bands"]))  # type: ignore[call-overload]
            return
        if group == "appearance" and "analyzer_seconds" in given:
            now.setSeconds(float(given["analyzer_seconds"]))  # type: ignore[arg-type]
            return
        if group == "appearance" and "cymatic_sand" in given:  # Cymatic's gear keeps it (R11.6.3)
            now.setSand(str(given["cymatic_sand"]))
            return
        if group == "appearance" and "cymatic_cycle" in given:  # its gear's too (R11.6.5)
            now.setCycle(bool(given["cymatic_cycle"]))
            return
        if group == "appearance" and "cymatic_cycle_seconds" in given:  # Now Playing keeps it
            now.set_cycle_seconds(int(given["cymatic_cycle_seconds"]))  # type: ignore[call-overload]
            return
        if group == "appearance" and "tint" in given:
            tints.set_on(bool(given["tint"]))
        if group == "appearance" and "reduce_motion" in given:
            mini.set_motion(str(given["reduce_motion"]))  # the mini player's fades (R15.4)
            now.set_motion(str(given["reduce_motion"]))  # Now Playing's (R11.4.2)
            if playing_covers is not None:  # the bars over the cover of what's playing (R2.6.1)
                playing_covers.set_motion(str(given["reduce_motion"]))
        if group == "appearance" and "text_size" in given and zoom is not None:
            zoom.set_text_size(int(given["text_size"]))  # type: ignore[call-overload]
        if group == "library" and "watch" in given:
            library.set_watching(bool(given["watch"]))
        if group == "online":  # the gate every lookup passes, at once (R16.2, R13.10)
            gate.set(**given)
        player.remember_settings(lambda: settings.set_shared(path, home, name, group, **given))

    values = settings.shared_values(shared)
    values["appearance"].update(
        analyzer_bands=now.property("analyzerBands"), analyzer_seconds=now.property(
            "analyzerSeconds"), cymatic_sand=now.property("sand"), cymatic_cycle=now.property(
            "cycle"), cymatic_cycle_seconds=now.property("cycleSeconds"))  # fmt: skip

    def locked() -> str:  # R1.5.2: the root read-only as Library knows it (at start, or later)
        if missing:
            return MISSING_LOCKED
        return locked_text(shown_path(root, home), not library.read_only, found.newer)

    state = State(found, values, root, home, locked())
    hooks = Hooks(
        root_changed=live.apply, keep_root=keep_root, shared_changed=shared_changed,
        devices=outputs_of, ignored=lambda skip: scanner.ignored_folders(root, skip),
        unignore=lambda folder: (
            unignored(root, folder, sync.journal if sync is not None else None)
            and library.rescan()
        ),
        example=lambda layout: example_of(read(), layout),
        rescan=library.rescan, equalizer=panel.open, cache_size=lookup_cache.size,
        clear_cache=lookup_cache.clear,
    )  # fmt: skip
    prefs = Preferences(state, hooks, system_scheme, sync=sync)  # Sync's page: its bridge's
    # the gear's bands, speed, sand and Cycle pattern (R11.3.1, R11.6.3, R11.6.5) shown in their
    # rows as it sets them
    now.analyzerChanged.connect(lambda: prefs.follow("appearance", {
        "analyzer_bands": now.property("analyzerBands"),
        "analyzer_seconds": now.property("analyzerSeconds"),
        "cymatic_sand": now.property("sand"),
        "cymatic_cycle": now.property("cycle"),
        "cymatic_cycle_seconds": now.property("cycleSeconds"),
    }))  # fmt: skip
    library.writableChanged.connect(lambda: prefs.set_locked(locked()))  # a refused save (R4.9)
    QGuiApplication.styleHints().colorSchemeChanged.connect(prefs.systemChanged)
    tints.set_dark(bool(prefs.property("dark")))  # the theme's own tints (R6.2.2)
    prefs.darkChanged.connect(lambda: tints.set_dark(bool(prefs.property("dark"))))
    return prefs


def keep_root_settings(
    root: str,
    group: str,
    fields: Mapping[str, object],
    journal: sync_journal.Journal | None,
) -> settings.Root | None:
    """`fields` of `group` kept in the root's settings.json (settings.set_root), and what changed
    logged in the sync log as `settings` entries while the library is paired (R20.13: the file
    travels as entries, never as a file); the settings as written."""
    logging_ = journal is not None and journal.logging
    old: Mapping[str, object] = {}
    if logging_:
        text, _ = settings.read_root(settings.root_path(root))
        old = settings.parse_root(text).data if text is not None else {}
    kept = settings.set_root(root, group, **fields)
    if kept is not None and logging_ and journal is not None:
        journal.log(sync_journal.settings_changed(old, kept.data))
    return kept


def unignored(root: str, folder: str, journal: sync_journal.Journal | None) -> bool:
    """A folder let back in from Settings (R13.2, R2.11.1): its `.musikataignore` removed, and its
    inclusion logged in the sync log (A8.10); whether it was removed."""
    done = scanner.unignore(root, folder)
    if done and journal is not None:
        journal.log([sync_journal.included(folder)])
    return done


def system_scheme() -> str:
    """The system's color scheme, as Match system follows it (R6.2): "dark", "light" or ""."""
    scheme = QGuiApplication.styleHints().colorScheme()
    return {Qt.ColorScheme.Dark: "dark", Qt.ColorScheme.Light: "light"}.get(scheme, "")


def first_preferences(
    env: Mapping[str, str],
    shared: settings.Shared,
    zoom: Zoom,
    keep: Callable[[Callable[[], object]], object],
) -> Preferences:
    """The Settings dialog of the first start's window (R13.1), before a music folder is chosen:
    a State with no folder, so the folder's groups wait for one, and the shared groups over the
    shared settings as read. A change is kept in the shared settings.json by `keep`, on its
    thread, where the main window opened after a folder is chosen reads it; Text size scales this
    window at once (`zoom`, R18.3), and the theme shown is Settings' (R6.2). With nothing playing
    and no library, nothing else takes a change now: the output device, ReplayGain, the analyzer,
    the tints and Online's switches are read by the main window as it opens."""
    path, home, name = settings.shared_path(env), home_of(env), computer_name()

    def shared_changed(group: str, fields: Mapping[str, object]) -> None:
        given = dict(fields)
        if group == "appearance" and "text_size" in given:
            zoom.set_text_size(int(given["text_size"]))  # type: ignore[call-overload]
        keep(lambda: settings.set_shared(path, home, name, group, **given))

    state = State(shared=settings.shared_values(shared), home=home, folder=False)
    prefs = Preferences(state, Hooks(shared_changed=shared_changed, devices=outputs_of),
                        system_scheme)  # fmt: skip
    QGuiApplication.styleHints().colorSchemeChanged.connect(prefs.systemChanged)
    return prefs


def refuse_patterns(root: str, user: Sequence[str]) -> list[str]:
    """The user's own path patterns (R3.3) that R3.2 can't use, each logged as a setting refused
    (R13.9): detection passes them by (patterns.patterns_of). Those patterns."""
    refused = []
    for text in user:
        problem = patterns.parse(text).problem
        if problem:
            log.warning("%s: patterns.user %r can't be used (%s): passed by",
                        settings.root_path(root), text, problem)  # fmt: skip
            refused.append(text)
    return refused


def organize_files(
    root: str,
    index: db.Index,
    library: Library,
    changes: ChangeHistory,
    store: index_playlists.Store,
    lists: Playlists,
    dragging: Dragging,
    live: Live,
    home: str,
    clock: Clock,
) -> OrganizeFiles:
    """Organize files (R12): its moves, and an undo's, followed by the index (on the writer
    thread), the playlists naming the files (`store`) and the folders left empty
    (organize.Follower), the library read again after and this computer's plays named anew; files
    dropped from outside the root on the window, the queue (`dragging`) or a playlist (`lists`)
    brought in by its dialog (R12.5), their tags filled from their paths written with the root's
    settings (R4.7.1, R4.7.2), and added to the playlist they were dropped on."""

    def write(fn: Callable[[sqlite3.Connection], object]) -> object:
        return index.write(fn).result()

    follow = organize.Follower(root, write, store.repoint)

    def save_one(job: Job) -> Written:
        tags_settings = live.root.tags  # as Settings says now (R13.3)
        return save_tags(
            job.path, job.changes, audio_hash=scanner.audio_hash,
            id3_version=tags_settings.id3_version, keep_mtime=tags_settings.keep_modified_times,
            rating_scale=tags_settings.rating_scale,
        )  # fmt: skip

    tags_settings = live.root.tags
    files = OrganizeFiles(
        root, index.read, follow, changes, library, write, save_one, lists.add_songs,
        available=lambda: bool(library.property("available")), home=home,
        layout=tags_settings.layout or patterns.LAYOUT, user=tags_settings.patterns, clock=clock,
    )  # fmt: skip
    changes.follow = follow

    def moved() -> None:
        library.reload()
        library.songsMoved.emit()  # this computer's plays file names them anew (A2.8)

    changes.moved = moved
    lists.outside = files.add_files
    dragging.outside = files.add_files
    return files


def attend(
    library: Library,
    root: str,
    index: db.Index,
    clock: Clock,
    edit: EditTags,
    art: AlbumArt,
    genres: Genres,
    writing: Writing,
    changes: ChangeHistory,
    tags_settings: settings.RootTags,
    missing: bool = False,
    counts: PlayCounts | None = None,
    fix: FixEncoding | None = None,
    infer: InferFromPath | None = None,
    store: index_playlists.Store | None = None,
    min_side: int = settings.ATTENTION_MIN,
    online: FindCovers | None = None,
    lookup: LookUpTags | None = None,
    identify: IdentifyBySound | None = None,
) -> tuple[Attention, NameMerge, Duplicates]:
    """Needs attention (R2.8): its list (Library's) told the genres the user has said are the
    same (R9.5); its actions on the Edit tags panel, Album art, the genres' merge and the merge of
    an artist's or an album's names (saved by `writing`, kept in `changes`), and Review… and Clean
    up for the same song more than once (R2.12: the kept copy's rating
    written by `writing`, its plays given on `counts`' rows, kept in `changes`), and Fix
    encoding… on `fix` (R4.10), Infer from path on `infer` (R3), the playlists naming a copy
    moved pointed at the copy kept through `store` (R2.12); the root's
    ignored.json read into the index, off the GUI thread, and again when another computer changes
    it (A2.8). A root that isn't there (R2.10) lists what the index has."""
    model = library.property("attention")
    model.same = [tuple(g) for g in tags_settings.same_genres]
    model.min_side = min_side  # the smallest cover before it needs attention (R5.6, R13.5)
    names = NameMerge(
        root, index.read, writing, changes, saved=library.saved, undoable=tags_settings.history,
        available=lambda: bool(library.property("available")),
    )  # fmt: skip
    copies = Duplicates(
        root, model, writing, remover(root, index), changes,
        plays=counts.change if counts is not None else None, done=library.reload,
        saved=library.saved, available=lambda: bool(library.property("available")),
        repoint=store.repoint if store is not None else None,
    )  # fmt: skip

    def renamed() -> None:
        library.reload()
        library.songsMoved.emit()  # this computer's plays file names them anew (A2.8)

    # Rename (R2.8's Wrong extension): moves followed as Organize files' are (changes.follow)
    rename = Renamer(root, changes, changes.follow, renamed,
                     available=lambda: bool(library.property("available")))  # fmt: skip
    needs = Attention(root, index, model, clock, edit=edit, art=art, genres=genres, names=names,
                      history=changes, copies=copies, encoding=fix, infer=infer,
                      watching=not missing, online=online,
                      lookup=lookup, identify=identify, retry=library.read_again,
                      rename=rename)  # fmt: skip
    needs.journal = changes.journal  # dismissals logged in a paired library (R20.24)
    rename.setParent(needs)
    if not missing:
        needs.start()
    else:
        model.refresh()
    return needs, names, copies


def keep_playing(
    player: Player,
    root: str,
    index: db.Index,
    shared: settings.Shared,
    env: Mapping[str, str],
    clock: Clock,
    make: Callable[[], str | None] | None = None,
) -> None:
    """What was playing when the root last closed on this computer comes back in `player`,
    cued (R1.8), its songs found in the index by path or hash; and from now on it is kept in the
    root's `.musikata/<computer id>/now-playing.json`, or beside the index when that can't be
    written (R1.5.2, A2.8). Read here, before the window shows, as the shared settings are."""
    where = nowplaying.places(root, os.path.dirname(index.path), shared.computer_id)
    kept = nowplaying.load(where)
    if shared.playback.resume:  # Resume where I left off (R13.7), on by default
        state, dropped = nowplaying.restore(kept, nowplaying.finder(index.read()))
        if dropped:
            log.info("%d songs of the queue kept are no longer in the library", dropped)
        player.restore(state)
    else:
        log.info("Resume where I left off is off: the queue starts empty")
    path, home, name = settings.shared_path(env), home_of(env), computer_name()
    player.keep(
        nowplaying.Keeping(
            where,
            index.read,
            clock,
            kept,
            computer=make or functools.partial(settings.computer_id, path, home, name),
            set_playback=functools.partial(settings.set_playback, path, home, name),
            set_appearance=functools.partial(settings.set_appearance, path, home, name),
            set_mini_player=functools.partial(settings.set_mini_player, path, home, name),
            set_equalizer=functools.partial(settings.set_equalizer, path, home, name),
        )
    )


class Once:
    """`make` called once, whichever thread asks first, its answer given to every other: this
    computer's id (A2.8), which what's playing and the play counts each make when they first
    need it, on threads of their own, must be the same one. An answer of None (it couldn't be
    kept) is asked for again next time."""

    def __init__(self, make: Callable[[], str | None]) -> None:
        self._make = make
        self._lock = threading.Lock()
        self._made: str | None = None

    def __call__(self) -> str | None:
        with self._lock:
            if self._made is None:
                self._made = self._make()
            return self._made


def count_plays(
    player: Player,
    library: Library,
    root: str,
    index: db.Index,
    shared: settings.Shared,
    clock: Clock,
    make: Callable[[], str | None],
) -> PlayCounts:
    """From now on the songs `player` plays are counted (R7.9) and kept in the index and the
    root's `.musikata/<computer id>/plays.json` (A2.8); every computer's plays file is read into
    the index, off the GUI thread, and the others' read again when they change. The lists show
    the counts anew each time they change, and a scan that moves songs has this computer's file
    name them where they are. `make` makes this computer's id when it has none (`Once`)."""
    keeping = rootfiles.Keeping(
        index,
        rootfiles.folder_of(root),
        clock,
        shared.computer_id,
        make=make,
        name=shared.computer_name or computer_name(),
    )
    counts = PlayCounts(keeping, rootfiles.folder_of(root), clock, watching=os.path.isdir(root))
    counts.changed.connect(library.plays_changed)
    library.songsMoved.connect(counts.moved)
    player.count(counts)
    counts.start()
    return counts


def keep_history(
    library: Library,
    root: str,
    index: db.Index,
    shared: settings.Shared,
    clock: Clock,
    make: Callable[[], str | None],
    missing: bool = False,
    tags_settings: settings.RootTags | None = None,
    writing: Writing | None = None,
) -> ChangeHistory:
    """The root's change history (R4.9, A3.5): its entries past their age removed and the rest
    read into the index, off the GUI thread, and read again when another computer adds one; the
    files an undo writes have their rows updated (Library.saved). `make` makes this computer's id
    when it has none (`Once`). A root that isn't there (R2.10) lists what the index has.
    `tags_settings`: the root's (settings.root_tags), read here when not given. `writing` writes
    an undo's files, each rating where it is kept (R10.3), and says what a rating is now."""
    changes = ChangeHistory(
        root,
        index,
        clock,
        make,
        shared.computer_id,
        shared.computer_name or computer_name(),
        tags_settings or (settings.root_tags(root) if not missing else settings.RootTags()),
        saved=library.saved,
        watching=not missing,
        write=writing,
        look=history.looking(writing.kept) if writing is not None else None,
        available=lambda: bool(library.property("available")),
    )
    if not missing:
        changes.start()
    else:
        changes.reload()
    return changes


def rate_songs(
    library: Library,
    player: Player,
    root: str,
    index: db.Index,
    writing: Writing,
    changes: ChangeHistory,
    clock: Clock,
    missing: bool = False,
) -> Ratings:
    """Rating songs (R10.2) from the lists, the bar and the keys, each save written by `writing`
    and kept in the change history; the ratings being saved shown at once in the lists and the
    bar; the root's ratings.json read into the index, off the GUI thread, and again when another
    computer changes it (R10.3, A2.8), the lists reading their rows again then. A root that isn't
    there (R2.10) rates nothing, saying why; a read-only one (R1.5.2) nothing while ratings go
    into the files."""
    rating = Ratings(
        root, index, writing, changes, clock, saved=library.saved,
        available=lambda: bool(library.property("available")), watching=not missing,
        read_only=lambda: library.read_only,
    )  # fmt: skip
    library.writableChanged.connect(rating.noteChanged)
    rating.shownChanged.connect(library.show_ratings)
    rating.shownChanged.connect(player.show_ratings)
    rating.changed.connect(library.ratings_changed)
    library.reloaded.connect(rating.reloaded)
    library.reloaded.connect(player.reread)
    if not missing:
        rating.start()
    return rating


@dataclass
class FirstStart:
    """The first start's window (X01-first-run) and what it binds to: its Settings (`prefs`,
    R13.1), whose changes `keeping` writes to the shared settings, one at a time."""

    engine: QQmlApplicationEngine
    window: QQuickWindow
    first: FirstRun
    zoom: Zoom | None = None
    title_bar: TitleBar | None = None
    prefs: Preferences | None = None
    keeping: ThreadPoolExecutor | None = None

    def settle(self) -> None:
        """Waits for the changes made in its Settings to be written, so the shared settings the
        main window reads, and the root chosen is written into, have them."""
        if self.keeping is not None:
            self.keeping.shutdown(wait=True)

    def close(self) -> None:
        if self.zoom is not None:
            self.zoom.detach()
        if self.title_bar is not None:
            self.title_bar.detach()
        windows.close(self.window)
        Shiboken.delete(self.engine)
        if self.prefs is not None:
            self.prefs.shut()
        self.settle()
        release(self.first, self.prefs)


def kept(write: Callable[[], object]) -> None:
    """A setting written on the first start's keeping thread: a write that breaks is logged."""
    try:
        write()
    except Exception:
        log.exception("keeping a setting changed on the first start's window failed")


def first_start(env: Mapping[str, str]) -> FirstStart:
    """The first start's window, not yet shown: it asks for the root (R2.1). Its Settings (Ctrl+,,
    R13.1) has the shared groups (`first_preferences`), kept in the shared settings on a thread of
    their own for the main window that follows (A1.3), and the zoom keys (R13.8, R18.3) set its
    Text size as Settings' row does; it has no message to say the size in."""
    first = FirstRun(music_folder(home_of(env)), home_of(env))
    engine = QQmlApplicationEngine()
    title_bar = TitleBar()  # its own header and buttons, as the main window's (R6.4)
    # the shared settings (R13.9), as a configured root's window would take them
    shared = settings.load(settings.shared_path(env), home_of(env))
    zoom = Zoom(shared.appearance.text_size, scaling.system_text())
    keeping = ThreadPoolExecutor(1, thread_name_prefix="first start settings")
    prefs = first_preferences(env, shared, zoom, lambda write: keeping.submit(kept, write))
    zoom.keep = lambda size: prefs.set("appearance.text_size", size)
    engine.setInitialProperties(
        {
            "first": first,
            "input": lastinput.installed(),
            "titleBar": title_bar,
            "zoom": zoom,
            "settings": prefs,  # its Settings, with no music folder yet (R13.1)
        }
    )
    engine.load(QUrl.fromLocalFile(FIRST_QML))
    objects = engine.rootObjects()
    if not objects or not isinstance(objects[0], QQuickWindow):
        Shiboken.delete(engine)
        prefs.shut()
        keeping.shutdown(wait=True)
        release(first, prefs)
        raise RuntimeError(f"{FIRST_QML} didn't load")
    title_bar.attach(objects[0])
    zoom.attach(objects[0])
    zoom.scaled.connect(title_bar.rescaled)
    scaling.watch_system(zoom)
    lastinput.installed().watch(objects[0])
    return FirstStart(engine, objects[0], first, zoom, title_bar, prefs, keeping)


def place_like(window: QQuickWindow, old: QQuickWindow) -> None:
    """Gives `window` the place, size and state (maximized, full screen) of `old`, which it takes
    the place of, and shows it if `old` showed."""
    window.setGeometry(old.geometry())
    if old.isVisible():
        windows.show_as(window, old.visibility())


class Session(QObject):
    """A run (R2.1): the first start's window while no root is configured, then the window over
    the root. A root chosen there, or chosen again with Choose another folder… (R2.10), becomes the
    configured root, unless the run's root was given for it only (R2.1.2), and opens in the
    window's place, its library scanned; the one before closes. A root chosen at the first start
    opens behind its window, scanned and its Sync bridge made, while the window's last step asks
    whether to pair with another computer (R20.10, X10): Not now, or Done once paired, shows it in
    the window's place (`finish`). `opened` says a root opened.
    Once the first root is open, the roots not opened for 180 days are removed, but that one, on
    the cleanup's thread (A2.9), which closing waits for. A window closed, its objects deleted,
    `collect` collects the garbage it may have left (garbage.Collector.full, A1.3)."""

    opened = Signal()
    # a shared setting changed in either window's Settings (R13.9), by group and fields: Keep
    # running and Start at login (R20.8) are followed beyond the window (`main`)
    sharedChanged = Signal(str, dict)  # noqa: N815
    lifted = Signal()  # the system's media controls asked for the window, released (R20.8)

    def __init__(
        self,
        env: Mapping[str, str],
        clock: Clock,
        given: bool = False,
        pool: Callable[[], Executor] = workers.pool,
        playback: Callable[[], Engine] = Engine,
        controls: Callable[[Player, QQuickWindow, media.Art], media.MediaControls] = media.start,
        keep: bool = True,
        collect: Callable[[], object] = gc.collect,
        services: Services | None = None,
        then: Then | None = None,
    ) -> None:
        super().__init__()
        self._env, self._clock, self.given = env, clock, given
        self._services = services  # the tour's online services, played back (tour.Services)
        self._then = then  # what starts once MusiKata has closed, after Update (R1.9)
        self._pool, self._playback, self._controls = pool, playback, controls
        self._keep, self._collect = keep, collect
        self.shell: Shell | None = None
        self.first: FirstStart | None = None
        self._cleanup: threading.Thread | None = None  # A2.9's, once the first root opened
        self.root: str | None = None  # the root open, or None at the first start
        self._reload = False  # the root to open again as the window is made (`reload`)

    @property
    def window(self) -> QQuickWindow:
        """The window this run shows now: the first start's while it shows, its last step over
        the root opened behind it."""
        if self.first is not None:
            return self.first.window
        if self.shell is not None:
            assert self.shell.window is not None, "the window is released"
            return self.shell.window
        raise AssertionError("the session hasn't started")

    @property
    def library(self) -> Library | None:
        """The open root's library; None at the first start, before one is chosen."""
        return self.shell.library if self.shell is not None else None

    def start(self, root: str | None) -> None:
        """Opens `root` and scans it, or, with None, asks for one (the first start)."""
        self.root = root
        if root is None:
            self.first = first_start(self._env)
            self.first.first.chosen.connect(self.choose, Qt.ConnectionType.QueuedConnection)
            self.first.first.finished.connect(self.finish, Qt.ConnectionType.QueuedConnection)
            self._follow(self.first.prefs)
            return
        self._open(root)

    def _follow(self, prefs: Preferences | None) -> None:
        if prefs is not None:
            prefs.sharedChanged.connect(self.sharedChanged)

    @property
    def released(self) -> bool:
        """No window: let go of (`release`), the music playing on, or none at all (the first
        start's let go of)."""
        if self.first is not None:
            return False
        if self.shell is not None:
            return self.shell.window is None
        return True

    def release(self) -> None:
        """The window closed with Keep running when no window is open on (R20.8): the window and
        its views let go of, and the music plays on (`Shell.release_window`); the first start's
        window, with nothing to play, closed whole. `reopen` makes it again. Closed on its last
        step, the first start is over, the folder chosen kept: it comes back as the library."""
        if self.first is not None and self.shell is not None:
            self.first.close()
            self.first = None
            self.opened.emit()
        if self.shell is not None:
            self.shell.release_window()
        elif self.first is not None:
            self.first.close()
            self.first = None
        self._collect()

    def reopen(self) -> None:
        """The window made again and shown (Open, R20.8; MusiKata started again, R1.6), showing
        what plays; or the first start's window again."""
        if self.shell is not None and self._reload:
            self._reload = False
            self.shell.open_window()
            self.reload()
        elif self.shell is not None:
            self.shell.open_window()
        elif self.first is None:
            self.start(self.root)
        self.show()
        self.window.requestActivate()

    def _open(self, root: str) -> Shell:
        shell = load(
            root,
            self._env,
            self._clock,
            self._pool,
            self._playback,
            self.given,
            self._controls,
            self._keep,
            self._services,
            self._then,
        )
        shell.library.rootChosen.connect(self.choose, Qt.ConnectionType.QueuedConnection)
        self._follow(shell.prefs)
        shell.controls.lift = self.lifted.emit  # the system's Raise, the window released (R20.8)
        if shell.sync is not None:
            shell.sync.requested.connect(self.asked)
            opened = weakref.ref(shell)  # held weakly: a closed shell's objects go with it (A1.3)
            shell.sync.indexMoved.connect(
                lambda: self._moved(opened()), Qt.ConnectionType.QueuedConnection
            )
        self.shell = shell
        shell.library.rescan()
        if self._cleanup is None:  # its index opened now, or kept as `keep` when it isn't there
            self._cleanup = threading.Thread(
                target=remove_stale,
                args=(self._env, self._clock, key_of(shell.index)),
                name="cleanup",
                daemon=True,
            )
            self._cleanup.start()
        return shell

    def asked(self) -> None:
        """A pairing request came up (R20.10, #177's decision 12): it comes up over whatever is
        open, so a released window opens with it on top, as Open opens it (`lifted`), a minimized
        one is shown, and the mini player goes to full size, where the dialog has its room."""
        shell = self.shell
        if shell is None:
            return
        if self.first is not None:  # over the first start's last step
            window = self.first.window
            if window.visibility() == QWindow.Visibility.Minimized:
                windows.show_as(window, QWindow.Visibility.Windowed)
            window.requestActivate()
            return
        if shell.window is None:
            self.lifted.emit()
            return
        if shell.mini is not None and shell.mini.property("opened"):
            shell.mini.full()
        if shell.window.visibility() == QWindow.Visibility.Minimized:
            windows.show_as(shell.window, QWindow.Visibility.Windowed)
        shell.window.requestActivate()

    def _moved(self, shell: Shell | None) -> None:
        """A Sync bridge said its folder took another library id: the root opened again, unless
        that bridge's root was opened again already (`finish`)."""
        if shell is not None and shell is self.shell:
            self.reload()

    def reload(self) -> None:
        """The root opened again in the window's place (R20.11, A2.9): pairing gave its empty
        folder the other copy's library id, so it is opened under that id, with an index of its
        own (A2.9); Settings, open at Sync, opens there again. A window released
        meanwhile opens it again as it is made (`reopen`)."""
        if self.root is None or self.shell is None:
            return
        if self.shell.window is None or self.first is not None:
            self._reload = True
            return
        prefs = self.shell.prefs
        at_sync = prefs is not None and bool(prefs.property("opened"))
        at_sync = at_sync and prefs is not None and prefs.property("group") == "sync"
        self.choose(self.root)
        if at_sync and self.shell is not None and self.shell.prefs is not None:
            open_settings(self.shell.prefs, "sync")

    def show(self) -> None:
        """Shows the window as MusiKata starts: the root's in the mode it closed in (R15.1), or the
        first start's."""
        if self.first is None and self.shell is not None and self.shell.mini is not None:
            self.shell.mini.show()
        else:
            self.window.show()

    def choose(self, root: str) -> None:
        """A root chosen (R2.1, R2.10): kept as the configured root, unless the run's was given
        for it only, and opened in the window's place; chosen at the first start, opened behind
        its window, whose last step asks about pairing over the root's Sync bridge (`finish`)."""
        if self.first is not None:  # what its Settings changed, written first (R13.1)
            self.first.settle()
        if not self.given:
            path, home = settings.shared_path(self._env), home_of(self._env)
            settings.choose_root(path, home, root, computer_name())
        if self.first is not None and self.shell is None:
            self.root = root
            shell = self._open(root)
            self.first.first.offer(shell.sync, root)
            return
        self._replace(root)

    def finish(self) -> None:
        """The first start's last step done (Not now, or Done once paired, R20.10): the root
        opened behind it shows in its window's place, or, when pairing gave the folder another
        library id (R20.11, A2.9), is opened again there first."""
        if self.first is None or self.shell is None or self.root is None:
            return
        moved = self._reload or (self.shell.sync is not None and self.shell.sync.moved)
        self._reload = False
        if moved:
            self._replace(self.root)
            return
        first, shell = self.first, self.shell
        self.first = None
        if shell.window is not None:
            place_like(shell.window, first.window)
        first.close()
        del first
        self._collect()
        self.opened.emit()

    def _replace(self, root: str) -> None:
        """`root` opened in the window's place: the shell and the first start's window before it
        closed."""
        old_window = self.window
        olds: list[Shell | FirstStart] = [o for o in (self.shell, self.first) if o is not None]
        if self.shell is not None:  # the system's controls go to the new window, by MPRIS's name
            self.shell.controls.close()
        self.first = None
        self.root = root
        shell = self._open(root)
        if shell.mini is not None and shell.mini.property("opened"):
            shell.mini.show()  # it closed as the mini player last time (R15.1)
        elif shell.window is not None:  # made by the load, never released yet
            place_like(shell.window, old_window)
        for old in olds:
            old.close()
            del old
        if olds:
            olds.clear()
            self._collect()
        self.opened.emit()

    def close(self) -> None:
        if self.shell is not None:
            self.shell.close()
        if self.first is not None:
            self.first.close()
        if self._cleanup is not None:
            closing("the cleanup of old roots")  # A2.9
            self._cleanup.join()
        self._collect()


@dataclass
class Beside:
    """What runs beside the window (R20.8, A8.19): the tray icon and its own QML engine, Keep
    running's `Running`, the socket a second start hands over to (R1.6), and the thread Start at
    login's item is written on. `close` stops them, after the session."""

    tray: Tray
    running: Running
    engine: QQmlApplicationEngine
    server: instance.Server | None
    keeping: ThreadPoolExecutor

    def close(self) -> None:
        """The window's close is the session's own from now on, and the rest stops."""
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.lastWindowClosed.disconnect(self.running.closed)
        self.running.detach()
        if self.server is not None:
            self.server.close()
        self.keeping.shutdown(wait=True)
        Shiboken.delete(self.engine)


def login_item(env: Mapping[str, str]) -> login.Item | None:
    """This computer's login item for this MusiKata (musikata.login): the AppImage, the frozen
    program or the Python running it from source."""
    args = login.command(bool(getattr(sys, "frozen", False)), sys.executable, env)
    return login.item_for(sys.platform, env, home_of(env), args)


def login_at_start(env: Mapping[str, str], item: login.Item | None, edge: login.Edge) -> bool:
    """Start at login as the system has it (R20.8), its item written anew when it starts another
    MusiKata, and kept in the shared settings when they say otherwise (an item removed by hand
    reads off), so Settings shows what is registered."""
    on = item is not None and login.refresh(item, edge)
    path, home = settings.shared_path(env), home_of(env)
    if settings.load(path, home).sync.start_at_login != on:
        log.info("Start at login is %s, as the system has it", "on" if on else "off")
        settings.set_shared(path, home, computer_name(), "sync", start_at_login=on)
    return on


def beside(
    app: QGuiApplication,
    session: Session,
    env: Mapping[str, str],
    background: bool,
    server: instance.Server | None,
    item: login.Item | None,
    edge: login.Edge | None,
    icon: Callable[[Tray], QQmlApplicationEngine] = load_icon,
) -> Beside:
    """Keep running when no window is open and Start at login at work (R20.8): the switches
    followed as Settings changes them (`Session.sharedChanged`), the last window closed released
    or quitting (`Running`), Open, the system's Raise and a second start (`server`, R1.6)
    bringing the window back, Play / Pause playing or pausing, and Quit quitting. `background`:
    started at login to the icon, the window released before it showed. The icon's tooltip
    names the song playing, else the music folder."""
    home = home_of(env)
    shared = settings.load(settings.shared_path(env), home)
    tray = Tray()

    def say() -> None:  # the card's sync state once it shows (R20.7), else the music folder
        shell = session.shell
        sync = shell.sync if shell is not None else None
        card = sync.card() if sync is not None else {}
        tray.set_state(tray_state(card, shown_path(session.root, home) if session.root else ""))
        tray.set_sync(sync is not None and sync.runs_paired(),
                      sync is not None and sync.config.paused)  # fmt: skip

    def pause_sync() -> None:  # Pause sync / Resume (R20.8, R20.19): the page's own switch
        sync = session.shell.sync if session.shell is not None else None
        if sync is not None:
            sync.setPaused(not sync.config.paused)

    def sing() -> None:  # the song playing, as the tooltip and Play / Pause show it
        player = session.shell.player if session.shell is not None else None
        if player is None or not player.property("playing"):
            tray.set_song("")
            return
        info = player.shown()
        tray.set_song(song_text(player.property("title"), info.artist if info else ""))

    def follow() -> None:  # a root opened: its player and its sync followed
        say()
        if session.shell is not None:
            session.shell.player.changed.connect(sing)
            if session.shell.sync is not None:
                session.shell.sync.changed.connect(say)
        sing()

    def play_pause() -> None:
        if session.shell is not None:
            session.shell.player.toggle()

    running = Running(tray, session.release, session.reopen, session.reopen, windows.quit_later,
                      app.setQuitOnLastWindowClosed, shared.sync.keep_running,
                      not background)  # fmt: skip
    follow()
    session.opened.connect(follow)
    session.lifted.connect(running.open)
    tray.playAsked.connect(play_pause)
    tray.pauseAsked.connect(pause_sync)
    app.lastWindowClosed.connect(running.closed, Qt.ConnectionType.QueuedConnection)
    keeping = ThreadPoolExecutor(1, thread_name_prefix="login item")

    def changed(group: str, fields: Mapping[str, object]) -> None:
        if group != "sync":
            return
        if "keep_running" in fields:
            running.set_keep_running(bool(fields["keep_running"]))
        if "start_at_login" in fields and item is not None and edge is not None:
            keeping.submit(login.set_on, bool(fields["start_at_login"]), item, edge)

    session.sharedChanged.connect(changed)
    if server is not None:
        server.asked.connect(lambda _argv: running.open())
    return Beside(tray, running, icon(tray), server, keeping)


def weekly(updates: Updates | None, env: Mapping[str, str]) -> bool:
    """The weekly check at start (R1.9, R13.10), as the shared settings say: Check for updates
    weekly, and when GitHub last answered. Whether it asked."""
    if updates is None:
        return False
    online = settings.load(settings.shared_path(env), home_of(env)).online
    return updates.weekly(online.check_updates, online.updates_checked)


NO_DEVICE_STATUS = 3  # --play's status when the file decoded to its end with no device to play on


def outcome(last: str, error: str, scan: object, decoded: float | None = None) -> tuple[int, str]:
    """What `--play` ends with: its exit status and the line saying why, from how the song stopped
    (the Player bridge's `last`: "ended", "stopped", "failed" or "" when it never began), why it
    failed, the seconds it decoded when there was no sound device (None when it didn't try), and
    the scan's outcome (a Result, the exception it raised, or None). 0 only when the song played to
    its end and the scan went well; NO_DEVICE_STATUS when, with no sound device, it decoded to its
    end instead, as on a machine with no sound card that a build's start test runs on."""
    if isinstance(scan, BaseException):
        return 1, f"the scan failed: {type(scan).__name__}: {scan}"
    if last == "ended":
        return 0, "played to its end"
    if last == "failed" and error == NO_DEVICE and decoded is not None:
        return NO_DEVICE_STATUS, f"decoded to its end ({decoded:.1f} s); {NO_DEVICE} to play it on"
    if last == "failed":
        return 1, f"couldn't play: {error}"
    return 1, "closed before the song ended"


def decode_through(path: str, opener: Opener = DecodedSong) -> float:
    """Decodes the file at `path` to its end, as playing it would, in stereo; the seconds it
    held. Raises DecodeError when it can't."""
    song = opener(path, FALLBACK_RATE, 2)
    try:
        return sum(len(block) for block in song.blocks(4096)) / song.rate
    finally:
        song.close()


class PlayOnce:
    """`--play FILE`: plays the file and calls `done` when it has stopped, played to its end or
    not. `last` and `error` then say how. With no sound device it decodes the file instead, and
    `decoded` holds the seconds it held."""

    def __init__(
        self, player: Player, path: str, done: Callable[[], None], opener: Opener = DecodedSong
    ) -> None:
        self._player, self._path, self._done, self._opener = player, path, done, opener
        self.last = self.error = ""
        self.decoded: float | None = None
        player.nowPlaying.connect(self._on_now_playing)
        player.play_file(path)

    def _on_now_playing(self, path: str) -> None:
        if path:  # it began
            return
        self.last, self.error = self._player.last, self._player.property("error")
        if self.last == "failed" and self.error == NO_DEVICE:
            try:
                self.decoded = decode_through(self._path, self._opener)
            except DecodeError as e:
                self.error = f"{NO_DEVICE}, and {e}"
        log.info("--play: %s %s; quitting", self._path, self.last or "never began")
        self._done()


def main(argv: Sequence[str] | None = None) -> int:
    opts = options(sys.argv[1:] if argv is None else argv, os.environ)
    if opts.fingerprint is not None:  # a build's test: the fpcalc it carries runs (A7.3)
        return fingerprint_check(opts.fingerprint, fingerprint.find())
    if opts.keys_check:  # a build's test: sync's keys work with what it carries (A8.4)
        return keys_check()
    applog.start(os.environ)  # the App log (R14): its file, and stderr
    applog.catch_uncaught()
    applog.crash_stacks()  # a crash or a watchdog's SIGABRT prints every thread's stack
    log.info(
        "%s",
        applog.started_text(
            __version__, platform.platform(), platform.python_version(), qVersion()
        ),
    )
    if opts.tour:
        # the tour's grabWindow, made with the GIL held, waits for the frame it asks for, whose
        # Qt Quick items in Python want the GIL: so they are drawn on this thread (A1.3, windows)
        os.environ["QSG_RENDER_LOOP"] = "basic"
    scaling.follow_display_scaling()  # fractional scaling as it is (R18.3), before the app
    app = QGuiApplication(sys.argv[:1])
    collector = garbage.start(app, SystemClock())  # before any thread starts (A1.3)
    app.setApplicationName("MusiKata")
    app.setApplicationVersion(__version__)
    server: instance.Server | None = None
    alone = not opts.tour and not opts.play  # a run of its own, not a test's (R1.6)
    if alone:
        data = os.path.dirname(settings.shared_path(os.environ))
        name = instance.name_for(data, instance.user_name(os.environ))
        if instance.hand_over(name, sys.argv[1:] if argv is None else list(argv)):
            log.info("MusiKata is running already: what it was started with is handed to it")
            return 0
        server = instance.Server(name)
        server.listen()
    configured = settings.load(settings.shared_path(os.environ), home_of(os.environ)).root
    root, given = root_for(opts, configured)
    services: Services | None = None
    if opts.tour:  # the tour never touches the network: the services are played back (A7.8)
        from .tour import Services as TourServices

        services = TourServices
    then = Then()  # what starts once MusiKata has closed, after Update (R1.9)
    session = Session(os.environ, SystemClock(), given, keep=not opts.tour, collect=collector.full,
                      services=services, then=then)  # fmt: skip
    extra: Beside | None = None
    if alone:  # Start at login as the system has it, before Settings shows it (R20.8)
        item = login_item(os.environ)
        edge = login.edge_for(item) if item is not None else None
        if edge is not None:
            login_at_start(os.environ, item, edge)
        shared = settings.load(settings.shared_path(os.environ), home_of(os.environ))
        background = at_login(opts.background, shared.sync.keep_running)
        if opts.background:
            where = "to the icon" if background else "to the window, Keep running being off"
            log.info("started at login: %s", where)
        session.start(root)
        if background:  # started at login to the icon: its window released before it shows
            session.release()
        extra = beside(app, session, os.environ, background, server, item, edge)
    else:
        session.start(root)
    once = None
    if opts.tour:
        from .tour import Tour

        player = session.shell.player if session.shell is not None else None
        changes = session.shell.changes if session.shell is not None else None
        edit = session.shell.edit if session.shell is not None else None
        album_art = session.shell.art if session.shell is not None else None
        genre_tools = session.shell.genres if session.shell is not None else None
        needs = session.shell.attention if session.shell is not None else None
        copies = session.shell.copies if session.shell is not None else None
        fix = session.shell.encodings if session.shell is not None else None
        infer = session.shell.infer if session.shell is not None else None
        dragging = session.shell.dragging if session.shell is not None else None
        smart = session.shell.smart if session.shell is not None else None
        files = session.shell.organize if session.shell is not None else None
        removing = session.shell.removing if session.shell is not None else None
        now = session.shell.now if session.shell is not None else None
        tints = session.shell.tints if session.shell is not None else None
        words = session.shell.lyrics if session.shell is not None else None
        mini = session.shell.mini if session.shell is not None else None
        panel = session.shell.equalizer if session.shell is not None else None
        prefs = session.shell.prefs if session.shell is not None else None
        found_covers = session.shell.covers_online if session.shell is not None else None
        found_tags = session.shell.tags_online if session.shell is not None else None
        by_sound = session.shell.identify if session.shell is not None else None
        find_lyrics = session.shell.find_lyrics if session.shell is not None else None
        album_lyrics = session.shell.album_lyrics if session.shell is not None else None
        updates = session.shell.updates if session.shell is not None else None
        about = session.shell.about if session.shell is not None else None
        sheet = session.shell.shortcuts if session.shell is not None else None
        zoom = session.shell.zoom if session.shell is not None else None
        sync = session.shell.sync if session.shell is not None else None
        if session.first is not None:  # the first start's window has its own (R13.1, R18.3)
            zoom, prefs = session.first.zoom, session.first.prefs
        Tour(
            session.window, session.library, opts.tour, opts.tour_only, player=player,
            history=changes, edit=edit, art=album_art, genres=genre_tools, attention=needs,
            copies=copies, encodings=fix, infer=infer, dragging=dragging, smart=smart,
            organize=files, removing=removing, now=now, tints=tints, lyrics=words, mini=mini,
            equalizer=panel, prefs=prefs, covers=found_covers, lookup=found_tags,
            identify=by_sound,
            find_lyrics=find_lyrics, album_lyrics=album_lyrics, updates=updates, zoom=zoom,
            about=about, shortcuts=sheet, problems=session.window.property("problems"),
            sync=sync, first=session.first.first if session.first is not None else None,
        ).start()  # fmt: skip
    elif not session.released:
        session.show()
        if session.shell is not None and not opts.play:  # Check for updates weekly (R1.9, R13.10)
            weekly(session.shell.updates, os.environ)
        if opts.play and session.shell is not None:
            # quit from the event loop, never from inside the Player's signal: Cocoa's quit
            # waits on Qt Quick's render thread, which waits on the GIL (windows, A1.3)
            once = PlayOnce(session.shell.player, opts.play, windows.quit_later)
    code = app.exec()
    last = session.library.last if session.library is not None else None
    log.info("closing MusiKata")
    session.close()
    if extra is not None:
        extra.close()
    log.info("closed")
    then.run()  # the AppImage restarted, the installer or the .dmg started, after Update (R1.9)
    if once is not None:
        code, why = outcome(once.last, once.error, last, once.decoded)
        print(f"{opts.play}: {why}", flush=True)
    log.info("%s", applog.stopped_text(__version__, code))
    return code
