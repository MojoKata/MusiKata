"""The shared settings (R13.9, A2.10): `settings.json` in the shared settings folder (R1.5), what
belongs to this computer and this person, the configured root (R2.1) among it.

Where the file is, reading it in whatever shape a person, a sync tool or another version of MusiKata
left it, and writing it back, every field it doesn't know kept (A2.10): the configured root and
Watch for changes (R2.1, R13.2); this computer's id (A2.8), made when it has none; Playback (R13.7:
the output device, ReplayGain and its pre-amp, Resume where I left off) and shuffle and repeat
(R7.3); Appearance (R13.8: the theme, Now Playing's visualization, R11.4.5, the 3D analyzer's bands
and speed, R11.3.1, the tint, the text size and Reduce motion); Online (R13.10); the mini player's
layout, Stay on top and places (R15.2, R15.3); the window's mode, its full-size place and full
size's own Stay on top (`window`, R15.1, R15.2); and the equalizer's group (R19.5). Settings (R13)
writes each group's fields (`set_shared`), the player's and the panels' own changes theirs
(`set_playback`, …), on the thread that keeps them.

The root's own `settings.json` (R13.9) is read whole (`parse_root`: Tags, Path patterns and the
Organize layout, Album art, Playlists, Lyrics and the folders to skip) and written a group at a
time (`set_root`); a root opened for the first time starts with a copy of the configured root's
(`first_settings`, R13.9.1). `root_tags`, `root_playlists` and `root_lyrics` read one part of it.

A value it can't use is reported in the App log and its default used (R13.9); a file of a newer
format is read for what it can and never written (A2.10)."""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .audio.presets import BUILT_IN_NAMES, FLAT, GENRES, Preset, preset_data, preset_of
from .sortnames import ARTICLES

log = logging.getLogger(__name__)
FORMAT = 1  # the shared settings.json's format (A2.10)
NAME = "settings.json"


def shared_dir(env: Mapping[str, str], platform: str = sys.platform) -> str:
    """The shared settings folder (R1.5): ~/.musikata on Linux, %USERPROFILE%\\.musikata on
    Windows, ~/Library/Application Support/MusiKata on macOS. MUSIKATA_DATA moves it beside the
    indexes, so a development copy never changes the real configured root
    (docs/process/development.md)."""
    if env.get("MUSIKATA_DATA"):
        return os.path.join(env["MUSIKATA_DATA"], "settings")
    home = env.get("HOME") or env.get("USERPROFILE") or os.path.expanduser("~")
    if platform.startswith("win"):
        return os.path.join(env.get("USERPROFILE") or home, ".musikata")
    if platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "MusiKata")
    return os.path.join(home, ".musikata")


def shared_path(env: Mapping[str, str], platform: str = sys.platform) -> str:
    """The shared settings.json."""
    return os.path.join(shared_dir(env, platform), NAME)


REPLAYGAIN_MODES = ("album", "track", "off")  # R7.5, R13.7: Album the default
REPEATS = ("off", "all", "one")  # R7.3: the queue's (musikata_core.audio.queue.REPEATS)


@dataclass(frozen=True)
class Playback:
    """R13.7's Playback as read: the output device chosen, by its id (None: the system's default,
    R7.7); ReplayGain's mode, one of REPLAYGAIN_MODES (R7.5); and the pre-amp in dB for songs
    without ReplayGain tags (R7.5's -6 dB); and the queue's shuffle and repeat, one of REPEATS,
    kept across restarts (R7.3)."""

    device: str | None = None
    replaygain: str = "album"
    replaygain_default: float = -6.0
    shuffle: bool = False
    repeat: str = "off"
    resume: bool = True


# R11.4.5: the picker's choices (its menu lists them by name, nowplayingview.MODES), Waveform the
# default, and "none" for the picker cleared (R11.4.3); the radial analyzers (R11.5) and Cymatic
# (R11.6) came after `format` 1's first values, so an older MusiKata reads one as a value it can't
# use and takes the default (A2.10)
RADIALS = ("radial_breath", "radial_wave", "radial_scope", "radial_ripple")
VISUALIZATIONS = ("waveform", "analyzer", *RADIALS, "cymatic", "none")
CLEARED = "none"  # the picker cleared: Now Playing shows the queue (R11.4.3, R11.4.5)
CYMATIC_SANDS = ("fine", "medium", "coarse")  # R11.6.3: Cymatic's sand, Medium the default
CYMATIC_CYCLES = (10, 15, 30, 60)  # R11.6.5, R13.8: Cymatic cycle's seconds, 15 the default
ANALYZER_BANDS = (48, 96, 128)  # R11.3.1's band counts
ANALYZER_SPEEDS = (6.0, 3.0, 1.5)  # the gear's speeds (R11.3.1): the seconds each holds
ANALYZER_SECONDS = (1.0, 12.0)  # the seconds a hand-edited file may give, at least and at most
THEMES = ("system", "dark", "light")  # R6.2, R13.8: Match system the default
# R6.2.3, R13.8: the colour palettes, in the picker's order (those of one hue as the rainbow has
# them, red to violet), and the default (musikata.palettes has their colours)
PALETTES = (
    "ember", "neon", "ocean", "twilight", "aurora", "forest", "volt", "brass", "sunset",
    "ruby", "tangerine", "citrine", "emerald", "cobalt", "iris", "amethyst", "mono",
)  # fmt: skip
PALETTE = "ember"
# R6.2.4, R13.8: Rotate palette, how often the next palette takes its turn and how it is picked
PALETTE_ROTATES = ("never", "hourly", "daily")
PALETTE_ROTATE = "never"
PALETTE_NEXTS = ("random", "cycle")
PALETTE_NEXT = "random"
TEXT_SIZES = (80, 200)  # R18.3, R13.8: the text size in per cent, at least and at most
# its steps, as a browser's zoom has them (#143): the zoom keys step through them and Settings
# offers them; a value kept between two (an older MusiKata's 120, a hand edit) is read as the
# nearest
TEXT_STEPS = (80, 90, 100, 110, 125, 150, 175, 200)
REDUCE_MOTION = ("system", "on", "off")  # R18.5, R13.8: Match system the default


@dataclass(frozen=True)
class Appearance:
    """R13.8's Appearance as read, as far as it is built: Now Playing's visualization, one of
    VISUALIZATIONS, chosen in its picker and kept (R11.4.5); and the 3D analyzer's bands, one of
    ANALYZER_BANDS, and the seconds its landscape holds (its speed), set from its gear and kept
    (R11.3.1); Cymatic's sand, one of CYMATIC_SANDS, set from its gear and kept (R11.6.3), its
    Cycle pattern, on or off (off by default), set from its gear or Settings, and the seconds each
    figure holds while it cycles, one of CYMATIC_CYCLES, set only in Settings (R11.6.5); the
    color palette, one of PALETTES (R6.2.3), with Rotate palette's how often, one of
    PALETTE_ROTATES, how the next is picked, one of PALETTE_NEXTS, and when the rotation started
    from `palette`, a time as A2.10 writes one, None when it never has (R6.2.4); and its
    Lyrics switch, on or off (R17.3); and Smooth scrolling (R6.13) and Open on
    double-click (R6.12.2), each on or off, on by default. An older version's `minimize_for_mini`
    (Minimize MusiKata when the mini player opens, gone with the second window, #143) is no longer
    read, and stays in the file for that version, as any field this one doesn't know does
    (A2.10)."""

    visualization: str = "waveform"
    analyzer_bands: int = 96
    analyzer_seconds: float = 3.0
    lyrics: bool = False
    theme: str = "system"
    tint: bool = True
    text_size: int = 100
    reduce_motion: str = "system"
    smooth_scrolling: bool = True
    open_on_double_click: bool = True
    cymatic_sand: str = "medium"
    cymatic_cycle: bool = False
    cymatic_cycle_seconds: int = 15
    palette: str = PALETTE
    palette_rotate: str = PALETTE_ROTATE
    palette_next: str = PALETTE_NEXT
    palette_since: str | None = None


SERVICES = ("musicbrainz", "coverartarchive", "acoustid", "lrclib")  # R16.1's, each its own switch


@dataclass(frozen=True)
class Online:
    """R13.10's Online as kept: Allow online lookups (off, R16.2), each service's own switch (on;
    R16.1's, by SERVICES' names), Save MusicBrainz ids in tags (on, R16.9) and Check for updates
    weekly (off, R1.9), with when GitHub last answered a check (`updates_checked`, a time as A2.10
    writes one; None when it never has), which the weekly check goes by. The online client's gate
    reads the first two (online.http.Gate)."""

    allowed: bool = False
    services: Mapping[str, bool] = field(default_factory=lambda: dict.fromkeys(SERVICES, True))
    save_mbids: bool = True
    check_updates: bool = False
    updates_checked: str | None = None


# R15.3's layouts, in its order (its titles' alphabetical order, as its menu lists them); the radial
# ones (#170) and Radial cymatic (#172) came after `format` 1's first values, so an older MusiKata
# reads one as a value it can't use and takes Card, and leaves their places in the file unread
# (A2.10)
MINI_LAYOUTS = (
    "analyzer", "card", "cover", "details", "disc", "radial_breath", "radial_cymatic",
    "radial_ripple", "radial_scope", "radial_wave", "remote", "strip",
)  # fmt: skip
MINI_LAYOUT = "card"  # the mini player's layout until one is chosen (A2.10's example)
Place = tuple[int, int, int, int]  # a mini player layout's place and size: x, y, width, height


@dataclass(frozen=True)
class MiniPlayer:
    """The mini player as kept (R15.2, R15.3): its layout, one of MINI_LAYOUTS; its own pin, Stay
    on top and All spaces, both on by default (full size has its own, `Window`); and each layout's
    place and size, by layout, as it was last left (`Place`)."""

    layout: str = MINI_LAYOUT
    stay_on_top: bool = True
    places: Mapping[str, Place] = field(default_factory=dict)
    all_spaces: bool = True


SYNC_PORT = 22718  # sync's port until one is set (A8.6; musikata_core.sync.peers.PORT)
MODES = ("full", "mini")  # the window's (R15.1): full size, the default, or the mini player


@dataclass(frozen=True)
class Window:
    """MusiKata's one window as kept (R15.1, R15.2): the mode it closed in, one of MODES, which it
    opens in again; and the full-size window's place and size as it was last left unmaximized
    (`Place`, None until it has one), whether it was maximized, and full size's own pin, Stay on
    top and All spaces, both off by default (the mini player's is `MiniPlayer`'s, R15.2)."""

    mode: str = "full"
    place: Place | None = None
    maximized: bool = False
    stay_on_top: bool = False
    all_spaces: bool = False


@dataclass(frozen=True)
class Sync:
    """Sync as kept (R13.12, R20.8, A8.19): the two switches Settings shows under General (R13.2),
    **Keep running when no window is open** and **Start at login**, both off by default; and the
    Sync page's: sync on or off (off), the port (22718), the addresses added (host and port, in
    the order added), A8.7's "never reached" (until the first connection accepted), Pause sync
    (off; a pause lasts across restarts, R20.19) and the speed limit (MB/s, above 0; None: Off,
    the default). This computer's display name is the `computer` group's (A2.8)."""

    keep_running: bool = False
    start_at_login: bool = False
    on: bool = False
    port: int = SYNC_PORT
    addresses: tuple[tuple[str, int], ...] = ()
    never_reached: bool = True
    paused: bool = False
    limit: float | None = None


@dataclass(frozen=True)
class Equalizer:
    """The equalizer as kept (R19.5): whether it is on (off by default), the preset chosen, by
    name (Flat by default), Choose by genre (off), the custom presets (R19.3), and the genre table
    (R19.4: a genre's name to a preset's), the built-in genres matched to the built-in presets of
    the same name until one is kept."""

    on: bool = False
    preset: str = FLAT
    by_genre: bool = False
    presets: tuple[Preset, ...] = ()
    genres: Mapping[str, str] = field(default_factory=lambda: dict(GENRES))


@dataclass(frozen=True)
class Shared:
    """The shared settings as read: the configured root (None: none yet, the first start, R2.1),
    Watch for changes (R13.2), this computer's id and name (A2.8); `data`, the file as read, which
    a rewrite keeps; `newer`, a newer MusiKata's format, never written; and what couldn't be used,
    for the log. `playback` is R13.7's (`Playback`), `appearance` R13.8's (`Appearance`),
    `mini_player` the mini player's (`MiniPlayer`, R15), `window` the window's mode and full-size
    place (`Window`, R15.1, R15.2), `equalizer` the equalizer's (`Equalizer`, R19.5), `sync`
    sync's (`Sync`, R20.8)."""

    root: str | None = None
    watch: bool = True
    computer_id: str | None = None
    computer_name: str | None = None
    playback: Playback = field(default_factory=Playback)
    appearance: Appearance = field(default_factory=Appearance)
    mini_player: MiniPlayer = field(default_factory=MiniPlayer)
    equalizer: Equalizer = field(default_factory=Equalizer)
    data: Mapping[str, object] = field(default_factory=dict)
    newer: bool = False
    problems: tuple[str, ...] = ()
    online: Online = field(default_factory=Online)
    window: Window = field(default_factory=Window)
    sync: Sync = field(default_factory=Sync)


def _flag(
    group: Mapping[str, object], key: str, default: bool, problems: list[str], where: str
) -> bool:
    """`where`.`key` of `group`, true or false; its default, named in `problems`, when it is
    neither."""
    value = group.get(key, default)
    if isinstance(value, bool):
        return value
    problems.append(f"{where}.{key} isn't true or false: {value!r}; {'on' if default else 'off'}")
    return default


def _choice(
    group: Mapping[str, object],
    key: str,
    choices: tuple[str, ...],
    default: str,
    problems: list[str],
    where: str,
) -> str:
    """`where`.`key` of `group`, one of `choices`, read in any case and with spaces around it; its
    default, named in `problems`, when it is none of them."""
    value = group.get(key, default)
    if isinstance(value, str) and value.strip().lower() in choices:
        return value.strip().lower()
    problems.append(f"{where}.{key} isn't {' or '.join(choices)}: {value!r}; {default}")
    return default


def nearest_text_step(size: int) -> int:
    """The Text size step (TEXT_STEPS) nearest `size`, in per cent: an older MusiKata's 120 is
    125, 130 is 125 and 140 is 150; of two as near, the smaller."""
    return min(TEXT_STEPS, key=lambda step: (abs(step - size), step))


def _whole(value: object, least: int, most: int) -> int | None:
    """A whole number from `least` to `most`, also as 90.0 or "90", as a person may write it; None
    when it isn't one."""
    number = _number(value)
    if number is None or number != int(number) or not least <= number <= most:
        return None
    return int(number)


def _root(value: object, home: str, problems: list[str]) -> str | None:
    """library.root: a whole path, `~` taken as the home (a person writes it so); None when there is
    none, or it can't be used."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        problems.append(f"library.root isn't a path: {value!r}")
        return None
    if value == "~" or value.startswith(("~/", "~\\")):
        value = home + value[1:]
    if not os.path.isabs(value):
        problems.append(f"library.root isn't a whole path: {value!r}")
        return None
    return os.path.normpath(value)


def _playback(value: object, problems: list[str]) -> Playback:
    """playback: what of it can be used, the rest its defaults (R13.9)."""
    if not isinstance(value, dict):
        problems.append(f"playback isn't a group: {value!r}")
        return Playback()
    default = Playback()
    device = value.get("device")
    if device is not None and not (isinstance(device, str) and device):
        problems.append(f"playback.device isn't a device's id: {device!r}; the system's default")
        device = None
    mode = value.get("replaygain", default.replaygain)
    if isinstance(mode, str) and mode.strip().lower() in REPLAYGAIN_MODES:
        mode = mode.strip().lower()  # "Album", as a person writes it
    else:
        problems.append(f"playback.replaygain isn't album, track or off: {mode!r}; album")
        mode = default.replaygain
    shuffle = value.get("shuffle", default.shuffle)
    if not isinstance(shuffle, bool):
        problems.append(f"playback.shuffle isn't true or false: {shuffle!r}; off")
        shuffle = default.shuffle
    repeat = value.get("repeat", default.repeat)
    if isinstance(repeat, str) and repeat.strip().lower() in REPEATS:
        repeat = repeat.strip().lower()  # "All", as a person writes it
    else:
        problems.append(f"playback.repeat isn't off, all or one: {repeat!r}; off")
        repeat = default.repeat
    resume = _flag(value, "resume", default.resume, problems, "playback")
    gain = _decibels(value, "replaygain_default", problems)
    return Playback(device, mode, gain, shuffle, repeat, resume)


def _appearance(value: object, problems: list[str]) -> Appearance:
    """appearance: what of it can be used, the rest its defaults (R13.9)."""
    if not isinstance(value, dict):
        problems.append(f"appearance isn't a group: {value!r}")
        return Appearance()
    default = Appearance()
    shown = value.get("visualization", default.visualization)
    if isinstance(shown, str) and shown.strip().lower() in VISUALIZATIONS:
        shown = shown.strip().lower()  # "Waveform", as a person writes it
    else:
        problems.append(
            f"appearance.visualization isn't {', '.join(VISUALIZATIONS[:-1])} or"
            f" {VISUALIZATIONS[-1]}: {shown!r}; waveform"
        )
        shown = default.visualization
    bands = _number(value.get("analyzer_bands", default.analyzer_bands))
    if bands is None or bands not in ANALYZER_BANDS:
        problems.append(
            f"appearance.analyzer_bands isn't 48, 96 or 128: {value.get('analyzer_bands')!r}; 96"
        )
        bands = default.analyzer_bands
    seconds = _number(value.get("analyzer_seconds", default.analyzer_seconds))
    least, most = ANALYZER_SECONDS
    if seconds is None or not least <= seconds <= most:
        problems.append(
            f"appearance.analyzer_seconds isn't {least:g} to {most:g} seconds:"
            f" {value.get('analyzer_seconds')!r}; {default.analyzer_seconds:g}"
        )
        seconds = default.analyzer_seconds
    lyrics = value.get("lyrics", default.lyrics)
    if not isinstance(lyrics, bool):
        problems.append(f"appearance.lyrics isn't true or false: {lyrics!r}; off")
        lyrics = default.lyrics
    theme = _choice(value, "theme", THEMES, default.theme, problems, "appearance")
    tint = _flag(value, "tint", default.tint, problems, "appearance")
    size = _whole(value.get("text_size", default.text_size), *TEXT_SIZES)
    if size is None:
        problems.append(
            f"appearance.text_size isn't {TEXT_SIZES[0]} to {TEXT_SIZES[1]} per cent:"
            f" {value.get('text_size')!r}; {default.text_size}"
        )
        size = default.text_size
    size = nearest_text_step(size)
    motion = _choice(
        value, "reduce_motion", REDUCE_MOTION, default.reduce_motion, problems, "appearance"
    )
    smooth = _flag(value, "smooth_scrolling", default.smooth_scrolling, problems, "appearance")
    double = _flag(
        value, "open_on_double_click", default.open_on_double_click, problems, "appearance"
    )
    sand = _choice(
        value, "cymatic_sand", CYMATIC_SANDS, default.cymatic_sand, problems, "appearance"
    )
    cycle = _flag(value, "cymatic_cycle", default.cymatic_cycle, problems, "appearance")
    found = value.get("cymatic_cycle_seconds", default.cymatic_cycle_seconds)
    every = _number(found)
    if isinstance(found, bool) or every is None or every not in CYMATIC_CYCLES:
        problems.append(
            f"appearance.cymatic_cycle_seconds isn't {', '.join(map(str, CYMATIC_CYCLES[:-1]))}"
            f" or {CYMATIC_CYCLES[-1]} seconds: {found!r}; {default.cymatic_cycle_seconds}"
        )
        every = default.cymatic_cycle_seconds
    palette = _choice(value, "palette", PALETTES, default.palette, problems, "appearance")
    rotate = _choice(
        value, "palette_rotate", PALETTE_ROTATES, default.palette_rotate, problems, "appearance"
    )
    following = _choice(
        value, "palette_next", PALETTE_NEXTS, default.palette_next, problems, "appearance"
    )
    kept = value.get("palette_since")
    since = time_of(kept)
    if kept is not None and since is None:
        problems.append(f"appearance.palette_since isn't a time with its zone: {kept!r}; none")
    look = (lyrics, theme, tint, size, motion, smooth, double, sand, cycle, int(every), palette)
    turning = (rotate, following, since)
    return Appearance(shown, int(bands), float(seconds), *look, *turning)


def _online(value: object, problems: list[str]) -> Online:
    """online (R13.10): what of it can be used, the rest its defaults (R13.9). A service this
    version doesn't know is left in the file and not read."""
    if not isinstance(value, dict):
        problems.append(f"online isn't a group: {value!r}")
        return Online()
    default = Online()
    found = value.get("services", {})
    if not isinstance(found, dict):
        problems.append(f"online.services isn't a group: {found!r}; each on")
        found = {}
    services = dict(default.services)
    for name, on in found.items():
        key = name.strip().lower() if isinstance(name, str) else ""
        if key not in SERVICES:
            continue
        if isinstance(on, bool):
            services[key] = on
        else:
            problems.append(f"online.services.{name} isn't true or false: {on!r}; on")
    checked = value.get("updates_checked")
    when = time_of(checked)
    if checked is not None and when is None:
        problems.append(f"online.updates_checked isn't a time with its zone: {checked!r}; never")
    return Online(
        _flag(value, "allowed", default.allowed, problems, "online"),
        services,
        _flag(value, "save_mbids", default.save_mbids, problems, "online"),
        _flag(value, "check_updates", default.check_updates, problems, "online"),
        when,
    )


def time_text(when: datetime) -> str:
    """`when` as A2.10 writes a time: UTC, ISO 8601, to the second."""
    return when.astimezone(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


def time_of(value: object) -> str | None:
    """A time as A2.10 writes it, from `value`; None when it isn't a time with its zone."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return time_text(when) if when.tzinfo is not None else None


def _mini_player(value: object, problems: list[str]) -> MiniPlayer:
    """mini_player: what of it can be used, the rest its defaults (R13.9). A place of a layout
    this version doesn't have (a newer one's) is left in the file and not read."""
    if not isinstance(value, dict):
        problems.append(f"mini_player isn't a group: {value!r}")
        return MiniPlayer()
    default = MiniPlayer()
    layout = value.get("layout", default.layout)
    if isinstance(layout, str) and layout.strip().lower() in MINI_LAYOUTS:
        layout = layout.strip().lower()  # "Card", as a person writes it
    else:
        problems.append(
            f"mini_player.layout isn't one of {', '.join(MINI_LAYOUTS)}: {layout!r}; card"
        )
        layout = default.layout
    on_top = value.get("stay_on_top", default.stay_on_top)
    if not isinstance(on_top, bool):
        problems.append(f"mini_player.stay_on_top isn't true or false: {on_top!r}; on")
        on_top = default.stay_on_top
    # All spaces (R15.2): an older file has none, and its mini player that was on top is on all
    # spaces too, as a new one starts; one that wasn't stays off
    spaces = _flag(value, "all_spaces", on_top, problems, "mini_player")
    found = value.get("places", {})
    if not isinstance(found, dict):
        problems.append(f"mini_player.places isn't a group: {found!r}")
        found = {}
    places: dict[str, Place] = {}
    for name, place in found.items():
        key = name.strip().lower() if isinstance(name, str) else ""
        if key not in MINI_LAYOUTS:
            continue
        read = _place(place)
        if read is None:
            problems.append(f"mini_player.places.{name} isn't a place and size: {place!r}")
        else:
            places[key] = read
    return MiniPlayer(layout, on_top, places, spaces)


def _window(value: object, problems: list[str]) -> Window:
    """window: what of it can be used, the rest its defaults (R13.9): the mode in any case, the
    full-size place as a mini player layout's is read (`_place`); Stay on top off when an older
    file, which kept one for both modes in `mini_player`, has none, and All spaces off."""
    if not isinstance(value, dict):
        problems.append(f"window isn't a group: {value!r}")
        return Window()
    default = Window()
    mode = _choice(value, "mode", MODES, default.mode, problems, "window")
    place: Place | None = None
    if any(k in value for k in ("x", "y", "w", "h")):
        place = _place(value)
        if place is None:
            found = {k: value.get(k) for k in ("x", "y", "w", "h")}
            problems.append(f"window isn't a place and size: {found!r}; MusiKata's own")
    maximized = _flag(value, "maximized", default.maximized, problems, "window")
    on_top = _flag(value, "stay_on_top", default.stay_on_top, problems, "window")
    spaces = _flag(value, "all_spaces", default.all_spaces, problems, "window")
    return Window(mode, place, maximized, on_top, spaces)


def _sync(value: object, problems: list[str]) -> Sync:
    """sync: what of it can be used, the rest its defaults (R13.9): Keep running when no window
    is open and Start at login (R20.8)."""
    if not isinstance(value, dict):
        problems.append(f"sync isn't a group: {value!r}")
        return Sync()
    default = Sync()
    keep = _flag(value, "keep_running", default.keep_running, problems, "sync")
    login = _flag(value, "start_at_login", default.start_at_login, problems, "sync")
    on = _flag(value, "on", default.on, problems, "sync")
    port = value.get("port", default.port)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        problems.append(f"sync.port isn't a port from 1 to 65535: {port!r}; {default.port}")
        port = default.port
    reached = _flag(value, "never_reached", default.never_reached, problems, "sync")
    paused = _flag(value, "paused", default.paused, problems, "sync")
    return Sync(keep, login, on, port, _addresses(value.get("addresses", []), problems), reached,
                paused, _limit(value.get("limit"), problems))  # fmt: skip


MOST_LIMIT = 100_000.0  # MB/s: a speed limit past it is no limit a network has (R20.19)


def _limit(value: object, problems: list[str]) -> float | None:
    """sync.limit (R20.19): Off (null, or none written), or MB/s above 0 and at most MOST_LIMIT,
    a number or one written as text ("5", " 2.5 "); Off, named, when it is neither."""
    if value is None:
        return None
    number = None if isinstance(value, bool) else _number(value)
    if number is None or not 0 < number <= MOST_LIMIT:
        problems.append(f"sync.limit isn't Off or a number of MB/s above 0: {value!r}; Off")
        return None
    return number


def _addresses(value: object, problems: list[str]) -> tuple[tuple[str, int], ...]:
    """sync.addresses: each a host (a name or an address, as typed) and a port, in the order
    added, each once; an entry that isn't one is left out and named. A host the engine can't try
    is kept as typed: the Sync page lists it with why (A8.5)."""
    if not isinstance(value, list):
        problems.append(f"sync.addresses isn't a list: {value!r}; none")
        return ()
    found: list[tuple[str, int]] = []
    for entry in value:
        host = entry.get("host") if isinstance(entry, dict) else None
        port = entry.get("port") if isinstance(entry, dict) else None
        if (not isinstance(host, str) or not host.strip() or isinstance(port, bool)
                or not isinstance(port, int)):  # fmt: skip
            problems.append(f"sync.addresses holds what isn't a host and port: {entry!r}")
            continue
        if (host.strip(), port) not in found:
            found.append((host.strip(), port))
    return tuple(found)


def _switch(group: Mapping[str, object], key: str, default: bool, problems: list[str]) -> bool:
    value = group.get(key, default)
    if isinstance(value, bool):
        return value
    problems.append(f"equalizer.{key} isn't true or false: {value!r}; {'on' if default else 'off'}")
    return default


def _preset_named(value: object, custom: tuple[Preset, ...]) -> str | None:
    """The preset `value` names, built-in or custom, its case and the spaces around it aside, by
    its own name; None when none is named so."""
    if not isinstance(value, str):
        return None
    wanted = value.strip().casefold()
    return next((n for n in (*BUILT_IN_NAMES, *(p.name for p in custom))
                 if n.casefold() == wanted), None)  # fmt: skip


def _equalizer(value: object, problems: list[str]) -> Equalizer:
    """equalizer (R19.5): what of it can be used, the rest its defaults (R13.9). A custom preset
    that can't be used, or is named as a preset before it is (a built-in's name included), is
    left out; a genre whose preset isn't there is left out of the table."""
    if not isinstance(value, dict):
        problems.append(f"equalizer isn't a group: {value!r}")
        return Equalizer()
    default = Equalizer()
    on = _switch(value, "on", default.on, problems)
    by_genre = _switch(value, "by_genre", default.by_genre, problems)
    found = value.get("presets", [])
    custom: list[Preset] = []
    if not isinstance(found, list):
        problems.append(f"equalizer.presets isn't a list of presets: {found!r}; none")
        found = []
    for i, item in enumerate(found):
        preset = preset_of(item, f"equalizer.presets[{i}]", problems)
        if preset is None:
            continue
        if _preset_named(preset.name, tuple(custom)) is not None:
            problems.append(f"equalizer.presets[{i}] is named as one before it: {preset.name!r}")
            continue
        custom.append(preset)
    kept = tuple(custom)
    chosen = _preset_named(value.get("preset", default.preset), kept)
    if chosen is None:
        problems.append(f"equalizer.preset isn't a preset there is: {value.get('preset')!r}; Flat")
        chosen = default.preset
    table = dict(default.genres)
    if "genres" in value:
        given = value["genres"]
        if not isinstance(given, dict):
            problems.append(f"equalizer.genres isn't a group of genres: {given!r}; the built-in")
        else:
            table = {}
            for genre, name in given.items():
                preset_name = _preset_named(name, kept)
                if not genre.strip() or preset_name is None:
                    problems.append(f"equalizer.genres.{genre} isn't a preset there is: {name!r}")
                    continue
                table[genre.strip()] = preset_name
    return Equalizer(on, chosen, by_genre, kept, table)


def _place(value: object) -> Place | None:
    """A place and size, {"x", "y", "w", "h"} in whole pixels (a number written as text, or a
    whole fraction, as a hand edit leaves it); None when one is missing or not a number, or the
    size isn't at least a pixel."""
    if not isinstance(value, dict):
        return None
    numbers = [_number(value.get(k)) for k in ("x", "y", "w", "h")]
    if any(n is None or n != int(n) for n in numbers):
        return None
    x, y, w, h = (int(n) for n in numbers if n is not None)
    return (x, y, w, h) if w >= 1 and h >= 1 else None


def _number(value: object) -> float | None:
    """A number, or one written as text ("96", " 3 "); None when it is neither, or not finite."""
    number: float | None = None
    if isinstance(value, int | float) and not isinstance(value, bool):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            number = None
    return number if number is not None and math.isfinite(number) else None


def _decibels(group: Mapping[str, object], key: str, problems: list[str]) -> float:
    """A number of dB, or a number written as text ("-6", "-6 dB"); its default when it is
    neither."""
    value = group.get(key, getattr(Playback, key))
    number: float | None = None
    if isinstance(value, int | float) and not isinstance(value, bool):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip().removesuffix("dB").strip())
        except ValueError:
            number = None
    if number is None or not math.isfinite(number):
        default: float = getattr(Playback, key)
        problems.append(f"playback.{key} isn't a number of dB: {value!r}; {default:g}")
        return default
    return number


def parse(text: str, home: str) -> Shared:
    """The shared settings in `text`, settings.json's content, whatever was written there: what
    can't be used is named in `problems` and takes its default (R13.9). `home` is what `~` in a
    path stands for."""
    problems: list[str] = []
    try:
        data = json.loads(text.removeprefix("﻿"))  # a BOM: Notepad writes one
    except ValueError as e:
        return Shared(problems=(f"it isn't JSON ({e}): its settings take their defaults",))
    if not isinstance(data, dict):
        return Shared(problems=("it isn't a JSON object: its settings take their defaults",))
    fmt = data.get("format")
    newer = False
    if isinstance(fmt, int) and not isinstance(fmt, bool):
        newer = fmt > FORMAT
        if newer:
            problems.append(f"it is format {fmt}, from a newer MusiKata: it is read, not written")
    elif fmt is not None:
        problems.append(f"format isn't a number: {fmt!r}; read as format {FORMAT}")
    library = data.get("library", {})
    if not isinstance(library, dict):
        problems.append(f"library isn't a group: {library!r}")
        library = {}
    root = _root(library.get("root"), home, problems)
    watch = library.get("watch", True)
    if not isinstance(watch, bool):
        problems.append(f"library.watch isn't true or false: {watch!r}; on")
        watch = True
    computer = data.get("computer", {})
    if not isinstance(computer, dict):
        problems.append(f"computer isn't a group: {computer!r}")
        computer = {}
    cid, name = computer.get("id"), computer.get("name")
    if cid is not None and not (isinstance(cid, str) and cid):
        problems.append(f"computer.id isn't an id: {cid!r}; a new one is made")
    playback = _playback(data.get("playback", {}), problems)
    appearance = _appearance(data.get("appearance", {}), problems)
    mini_player = _mini_player(data.get("mini_player", {}), problems)
    equalizer = _equalizer(data.get("equalizer", {}), problems)
    online = _online(data.get("online", {}), problems)
    window = _window(data.get("window", {}), problems)
    sync = _sync(data.get("sync", {}), problems)
    return Shared(
        root=root,
        watch=watch,
        computer_id=cid if isinstance(cid, str) and cid else None,
        computer_name=name if isinstance(name, str) else None,
        playback=playback,
        appearance=appearance,
        mini_player=mini_player,
        equalizer=equalizer,
        data=data,
        newer=newer,
        problems=tuple(problems),
        online=online,
        window=window,
        sync=sync,
    )


def load(path: str, home: str) -> Shared:
    """The shared settings in the file at `path` (none there: the defaults, the first start), each
    problem logged."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return Shared()
    except OSError as e:
        log.warning("couldn't read %s: %s; the settings take their defaults", path, e)
        return Shared(problems=(f"couldn't be read: {e}",))
    shared = parse(text, home)
    for problem in shared.problems:
        log.warning("%s: %s", path, problem)
    return shared


def _new_id() -> str:
    return str(uuid.uuid4())


def with_root(
    shared: Shared, root: str, computer_name: str, new_id: Callable[[], str] = _new_id
) -> dict[str, object]:
    """The file's content with `root` as the configured root: the rest as it was read, fields it
    doesn't know included (A2.10), and this computer's id made when it has none (A2.8)."""
    data = _with_computer(shared, computer_name, new_id)
    library = data.get("library")
    data["library"] = {**(library if isinstance(library, dict) else {}), "root": root}
    return data


def with_playback(
    shared: Shared,
    computer_name: str,
    fields: Mapping[str, object],
    new_id: Callable[[], str] = _new_id,
) -> dict[str, object]:
    """The file's content with `fields` set in its `playback` group (shuffle and repeat, R7.3):
    the rest as it was read, fields it doesn't know included (A2.10), and this computer's id made
    when it has none (A2.8)."""
    return _with_group(shared, computer_name, "playback", fields, new_id)


def with_appearance(
    shared: Shared,
    computer_name: str,
    fields: Mapping[str, object],
    new_id: Callable[[], str] = _new_id,
) -> dict[str, object]:
    """The file's content with `fields` set in its `appearance` group (the visualization,
    R11.4.5; the analyzer's bands and seconds, R11.3.1; the Lyrics switch, R17.3): the rest as it
    was read, fields it doesn't know included (A2.10), and this computer's id made when it has none
    (A2.8)."""
    return _with_group(shared, computer_name, "appearance", fields, new_id)


def with_mini_player(
    shared: Shared,
    computer_name: str,
    fields: Mapping[str, object],
    new_id: Callable[[], str] = _new_id,
) -> dict[str, object]:
    """The file's content with `fields` set in its `mini_player` group (the layout, Stay on top and
    All spaces, R15.2; `places`, layouts' places and sizes, set beside the others kept, R15.3): the
    rest as it was read, fields it doesn't know included (A2.10), and this computer's id made when
    it has none (A2.8)."""
    group = shared.data.get("mini_player")
    places = group.get("places") if isinstance(group, dict) else None
    given = fields.get("places")
    if isinstance(given, dict):
        fields = {**fields, "places": {**(places if isinstance(places, dict) else {}), **given}}
    return _with_group(shared, computer_name, "mini_player", fields, new_id)


def with_window(
    shared: Shared,
    computer_name: str,
    fields: Mapping[str, object],
    new_id: Callable[[], str] = _new_id,
) -> dict[str, object]:
    """The file's content with `fields` set in its `window` group (the mode, R15.1; the full-size
    place, `x`, `y`, `w`, `h`, `maximized`, and full size's `stay_on_top` and `all_spaces`,
    R15.2): the rest as it was read, fields it doesn't know included (A2.10), and this computer's
    id made when it has none (A2.8)."""
    return _with_group(shared, computer_name, "window", fields, new_id)


def with_equalizer(
    shared: Shared,
    computer_name: str,
    fields: Mapping[str, object],
    new_id: Callable[[], str] = _new_id,
) -> dict[str, object]:
    """The file's content with `fields` set in its `equalizer` group (R19.5: `on`, `preset`,
    `by_genre`, `genres`, and `presets`, given as Presets): the rest as it was read, fields it
    doesn't know included (A2.10), a custom preset's too, and this computer's id made when it has
    none (A2.8)."""
    given = fields.get("presets")
    if isinstance(given, list | tuple):
        group = shared.data.get("equalizer")
        found = group.get("presets") if isinstance(group, dict) else None
        old = {
            o["name"]: o
            for o in (found if isinstance(found, list) else [])
            if isinstance(o, dict) and isinstance(o.get("name"), str)
        }
        presets = [preset_data(p, old.get(p.name)) for p in given if isinstance(p, Preset)]
        fields = {**fields, "presets": presets}
    return _with_group(shared, computer_name, "equalizer", fields, new_id)


def _with_group(
    shared: Shared,
    computer_name: str,
    name: str,
    fields: Mapping[str, object],
    new_id: Callable[[], str],
) -> dict[str, object]:
    data = _with_computer(shared, computer_name, new_id)
    group = data.get(name)
    data[name] = {**(group if isinstance(group, dict) else {}), **fields}
    return data


def shared_values(shared: Shared) -> dict[str, dict[str, object]]:
    """The shared settings' plain values as the file holds them, by group: what Settings shows
    (R13.2, R13.7, R13.8, R13.10), each the default where the file's couldn't be used (R13.9)."""
    p, a, o, e, m, w = (
        shared.playback,
        shared.appearance,
        shared.online,
        shared.equalizer,
        shared.mini_player,
        shared.window,
    )
    return {
        "library": {"watch": shared.watch},
        "playback": {
            "device": p.device, "replaygain": p.replaygain,
            "replaygain_default": p.replaygain_default, "resume": p.resume,
            "shuffle": p.shuffle, "repeat": p.repeat,
        },
        "appearance": {
            "theme": a.theme, "visualization": a.visualization, "lyrics": a.lyrics,
            "analyzer_bands": a.analyzer_bands, "analyzer_seconds": a.analyzer_seconds,
            "tint": a.tint, "text_size": a.text_size, "reduce_motion": a.reduce_motion,
            "smooth_scrolling": a.smooth_scrolling, "open_on_double_click": a.open_on_double_click,
            "cymatic_sand": a.cymatic_sand, "cymatic_cycle": a.cymatic_cycle,
            "cymatic_cycle_seconds": a.cymatic_cycle_seconds, "palette": a.palette,
            "palette_rotate": a.palette_rotate, "palette_next": a.palette_next,
            "palette_since": a.palette_since,
        },
        "online": {
            "allowed": o.allowed, "services": dict(o.services), "save_mbids": o.save_mbids,
            "check_updates": o.check_updates, "updates_checked": o.updates_checked,
        },
        "equalizer": {"on": e.on, "preset": e.preset, "by_genre": e.by_genre},
        "mini_player": {"layout": m.layout, "stay_on_top": m.stay_on_top,
                        "all_spaces": m.all_spaces},
        "window": {"mode": w.mode, "maximized": w.maximized, "stay_on_top": w.stay_on_top,
                   "all_spaces": w.all_spaces},
        "sync": {"keep_running": shared.sync.keep_running,
                 "start_at_login": shared.sync.start_at_login, "on": shared.sync.on,
                 "port": shared.sync.port,
                 "addresses": [{"host": h, "port": n} for h, n in shared.sync.addresses],
                 "never_reached": shared.sync.never_reached, "paused": shared.sync.paused,
                 "limit": shared.sync.limit},
    }  # fmt: skip


def mended(data: Mapping[str, object], values: Mapping[str, Mapping[str, object]]) -> None:
    """Puts each of `values` (a group's known fields, as read: R13.9's defaults where the file's
    couldn't be used) in place of the file's own in `data`, where the file has that field and its
    value isn't the one read, so a file rewritten holds no value it couldn't use; a group that
    isn't one is written anew. Fields left out stay out, and fields it doesn't know stay as they
    are (A2.10). A group of groups (`online.services`) is mended a field at a time."""
    assert isinstance(data, dict)
    for name, known in values.items():
        if name == "":  # the file's own top-level fields (the root's `skip`)
            group: object = data
        else:
            group = data.get(name)
            if name in data and not isinstance(group, dict):
                group = data[name] = {}
            if not isinstance(group, dict):
                continue
            group = data[name] = dict(group)
        assert isinstance(group, dict)
        for key, value in known.items():
            if key not in group:
                continue
            if isinstance(value, dict) and isinstance(group[key], dict):
                inner = dict(group[key])
                for k, v in value.items():
                    if k in inner and not _same(inner[k], v):
                        inner[k] = v
                group[key] = inner
            elif value is None:
                if group[key] is not None:
                    del group[key]
            elif not _same(group[key], value):
                group[key] = value


def _same(written: object, value: object) -> bool:
    """Whether `written` is `value` as the file should hold it: a number of the same value (3 for
    3.0), never a bool for a number, a list for a tuple."""
    if isinstance(value, tuple):
        value = [list(v) if isinstance(v, tuple) else v for v in value]
    numbers = all(isinstance(v, int | float) and not isinstance(v, bool) for v in (written, value))
    if numbers:
        return written == value
    return type(written) is type(value) and written == value


def _with_computer(
    shared: Shared, computer_name: str, new_id: Callable[[], str]
) -> dict[str, object]:
    """The file's content as read, at this format, with this computer's id made when it has none
    and its name when it has none, and the values it couldn't use written as their defaults
    (`mended`, R13.9)."""
    data = dict(shared.data)
    mended(data, shared_values(shared))
    data["format"] = FORMAT
    computer = data.get("computer")
    computer = dict(computer) if isinstance(computer, dict) else {}
    if shared.computer_id is None:
        computer["id"] = new_id()
    if not isinstance(computer.get("name"), str):
        computer["name"] = computer_name
    data["computer"] = computer
    return data


def save(path: str, data: Mapping[str, object], why: str) -> bool:
    """Writes `data` to the file at `path`, to a temporary file beside it and moved over the old one
    (A2.8), so a crash or a sync never leaves half a file, and logs it with `why` (R14.1); False,
    logged, when it can't be."""
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except OSError as e:
        log.warning("couldn't write %s: %s", path, e)
        return False
    log.info("wrote %s: %s", path, why)
    return True


def _writable(path: str, home: str, what: str) -> Shared | None:
    """The shared settings at `path`, read again to be changed and written back; None, logged,
    when they mustn't be: a newer MusiKata's (A2.10), or a file there that can't be read, which
    writing would empty (a sync in progress, a hand edit gone wrong)."""
    shared = load(path, home)
    if shared.newer:
        log.warning("didn't keep %s: %s is a newer MusiKata's", what, path)
        return None
    if shared.problems and not shared.data and os.path.exists(path):
        log.warning("didn't keep %s: %s couldn't be read, and is left as it is", what, path)
        return None
    return shared


def set_playback(path: str, home: str, computer_name: str, **fields: object) -> bool:
    """Keeps `fields` (shuffle, repeat: R7.3) in the playback group of the shared settings at
    `path`, the rest as it was; False, logged, when they can't be written (`_writable`)."""
    what = ", ".join(f"{k} {v}" for k, v in fields.items())
    shared = _writable(path, home, what)
    return shared is not None and save(path, with_playback(shared, computer_name, fields), what)


def set_appearance(path: str, home: str, computer_name: str, **fields: object) -> bool:
    """Keeps `fields` (the visualization, R11.4.5; the analyzer's bands and seconds, R11.3.1; the
    Lyrics switch, R17.3; Cymatic's sand, R11.6.3, and its cycle, R11.6.5) in
    the appearance group of the shared settings at `path`, the rest as it was; False, logged, when
    they can't be written (`_writable`)."""
    what = ", ".join(f"{k} {v}" for k, v in fields.items())
    shared = _writable(path, home, what)
    return shared is not None and save(path, with_appearance(shared, computer_name, fields), what)


def set_mini_player(path: str, home: str, computer_name: str, **fields: object) -> bool:
    """Keeps `fields` (the layout, Stay on top, All spaces, `places`: R15.2, R15.3) in the
    mini_player group of the shared settings at `path`, the rest as it was; False, logged, when
    they can't be written (`_writable`)."""
    what = "the mini player's " + ", ".join(fields)
    shared = _writable(path, home, what)
    return shared is not None and save(path, with_mini_player(shared, computer_name, fields), what)


def set_window(path: str, home: str, computer_name: str, **fields: object) -> bool:
    """Keeps `fields` (the mode, the full-size place, `maximized` and full size's Stay on top and
    All spaces: R15.1, R15.2) in the window group of the shared settings at `path`, the rest as it
    was; False, logged, when they can't be written (`_writable`)."""
    what = "the window's " + ", ".join(fields)
    shared = _writable(path, home, what)
    return shared is not None and save(path, with_window(shared, computer_name, fields), what)


def set_equalizer(path: str, home: str, computer_name: str, **fields: object) -> bool:
    """Keeps `fields` (on, preset, by_genre, presets, genres: R19.5) in the equalizer group of the
    shared settings at `path`, the rest as it was; False, logged, when they can't be written
    (`_writable`)."""
    what = "the equalizer's " + ", ".join(fields)
    shared = _writable(path, home, what)
    return shared is not None and save(path, with_equalizer(shared, computer_name, fields), what)


def set_shared(path: str, home: str, computer_name: str, group: str, **fields: object) -> bool:
    """Keeps `fields` in `group` of the shared settings at `path` (a change made in Settings,
    R13.2, R13.8, R13.10), the rest as it was and what it couldn't use written as its default
    (R13.9); False, logged, when they can't be written (`_writable`)."""
    what = ", ".join(f"{group}.{k}" for k in fields)
    shared = _writable(path, home, what)
    return shared is not None and save(
        path, _with_group(shared, computer_name, group, fields, _new_id), what
    )


def set_computer_name(path: str, home: str, name: str) -> bool:
    """Keeps `name` as this computer's display name (A2.8, R20.6: the Sync page's Name), its id
    made when it has none; False, logged, when it can't be written."""
    shared = _writable(path, home, "this computer's name")
    if shared is None:
        return False
    data = _with_computer(shared, name, _new_id)
    computer = data["computer"]
    assert isinstance(computer, dict)
    computer["name"] = name
    return save(path, data, "this computer's name")


def computer_id(path: str, home: str, computer_name: str) -> str | None:
    """This computer's id (A2.8), from the shared settings at `path`, made and written there when
    they have none; None, logged, when it has none and one can't be written."""
    found = load(path, home)
    if found.computer_id is not None:
        return found.computer_id
    shared = _writable(path, home, "this computer's id")
    if shared is None:
        return None
    data = _with_computer(shared, computer_name, _new_id)
    made = data["computer"]
    assert isinstance(made, dict)
    return str(made["id"]) if save(path, data, "this computer's id") else None


def choose_root(path: str, home: str, root: str, computer_name: str) -> bool:
    """Makes `root` the configured root (R2.1) in the shared settings at `path`; False, logged,
    when it can't be written, or was written by a newer MusiKata (A2.10)."""
    shared = load(path, home)
    if shared.newer:
        log.warning("didn't keep %s as the music root: %s is a newer MusiKata's", root, path)
        return False
    if shared.problems and not shared.data and os.path.exists(path):
        log.warning("%s couldn't be read: it is written anew", path)
    if save(path, with_root(shared, root, computer_name), "the music root"):
        log.info("the music root is %s from now on", root)
        return True
    return False


# ---------- the root's own settings.json (R13.9): what writing tags needs ----------

ID3_VERSIONS = ("2.4", "2.3")  # R13.3: 2.4 the default (R4.7.2)
ROOT_DIR = ".musikata"  # the root's own folder (R1.5)


HISTORY_DAYS = 90  # R4.9, R13.3: how long the change history keeps an entry, by default
RATING_SCALES = ("windows-media", "musikata")  # R10.4.1, R13.3: Windows Media the default


@dataclass(frozen=True)
class RootTags:
    """The root's Tags settings (R13.3) that writing tags needs: the ID3 version MP3s are written
    as (R4.7.2), whether a written file keeps its modification time (R4.7.1's "Leave file
    modification times alone", off), and the change history's "Keep a history of tag changes"
    (`history`, on) and for how many days (`history_days`, 90) (R4.9); "Write ratings into the
    files" (`write_ratings`, on: off keeps every rating in ratings.json, R10.3) and "Rating scale
    in files" (`rating_scale`, Windows Media's, or MusiKata's own POPM scale, R10.4.1); the
    Genre list (`genres`, R9.6: None until it is set, when the built-in one is suggested) and the
    genres the user has said are the same (`same_genres`, R9.5: groups of names, each offered for
    a merge whatever their spelling), both edited in Settings (R13.3); the user's own path
    patterns (`patterns`, R3.3: the `patterns` group's `user`, tried before the presets, edited in
    Settings, R13.4) and Organize files' layout (`layout`, R12.1: its `organize`; None, the
    default); what couldn't be used, for the log."""

    id3_version: str = "2.4"
    keep_modified_times: bool = False
    history: bool = True
    history_days: int = HISTORY_DAYS
    write_ratings: bool = True
    rating_scale: str = "windows-media"
    problems: tuple[str, ...] = ()
    genres: tuple[str, ...] | None = None
    same_genres: tuple[tuple[str, ...], ...] = ()
    patterns: tuple[str, ...] = ()
    layout: str | None = None
    articles: tuple[str, ...] = ARTICLES


def _days(value: object) -> int | None:
    """A number of days from `value`: a whole number of 1 or more, also as 90.0 or "90", as a
    person may write it; None when it isn't one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        value = int(value)
    return value if isinstance(value, int) and value >= 1 else None


def _names(value: object) -> tuple[str, ...] | None:
    """Genre names from `value`: a list of text, each without the spaces around it, the empty
    ones left out; None when it isn't a list of text."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    return tuple(dict.fromkeys(v.strip() for v in value if v.strip()))


def _same_genres(value: object, problems: list[str]) -> tuple[tuple[str, ...], ...]:
    """tags.same_genres (R9.5): each group of two names or more; a group that isn't a list of
    text, or names fewer than two, is left out and named in `problems`."""
    if not isinstance(value, list):
        problems.append(f"tags.same_genres isn't a list of groups of genres: {value!r}; none")
        return ()
    out = []
    for group in value:
        names = _names(group)
        if names is None or len(names) < 2:
            problems.append(
                f"tags.same_genres has a group that isn't two genres or more: {group!r}"
            )
            continue
        out.append(names)
    return tuple(out)


def root_path(root: str) -> str:
    """The root's own settings.json (R13.9), in its .musikata."""
    return os.path.join(root, ROOT_DIR, NAME)


def parse_root_tags(text: str) -> RootTags:
    """The `tags` group's id3_version, keep_modified_times, history, history_days, write_ratings,
    rating_scale, genres and same_genres, and the `patterns` group's user, in the root's
    settings.json, `text`, whatever was written there (A2.10): what
    can't be used is named in `problems` and takes its default (R13.9). A version written as a
    number (2.3) or with a "v" ("v2.3"), days written as text ("90") or 90.0, and a scale in
    another case or with a space or "_" ("Windows Media", "MUSIKATA") are read as meant; a newer
    format is read for what it can."""
    try:
        data = json.loads(text.removeprefix("\ufeff"))
    except ValueError as e:
        return RootTags(problems=(f"it isn't JSON ({e}): its settings take their defaults",))
    if not isinstance(data, dict):
        return RootTags(problems=("it isn't a JSON object: its settings take their defaults",))
    problems: list[str] = []
    group = data.get("tags", {})
    if not isinstance(group, dict):
        problems.append(f"tags isn't a group: {group!r}")
        group = {}
    default = RootTags()
    version = group.get("id3_version", default.id3_version)
    if isinstance(version, float | int) and not isinstance(version, bool):
        version = f"{version:.1f}"
    if isinstance(version, str):
        version = version.strip().lower().removeprefix("id3").removeprefix("v")
    if version not in ID3_VERSIONS:
        problems.append(f"tags.id3_version isn't 2.3 or 2.4: {group.get('id3_version')!r}; 2.4")
        version = default.id3_version
    keep = group.get("keep_modified_times", default.keep_modified_times)
    if not isinstance(keep, bool):
        problems.append(f"tags.keep_modified_times isn't true or false: {keep!r}; off")
        keep = default.keep_modified_times
    history = group.get("history", default.history)
    if not isinstance(history, bool):
        problems.append(f"tags.history isn't true or false: {history!r}; on")
        history = default.history
    days = _days(group.get("history_days", default.history_days))
    if days is None:
        problems.append(
            f"tags.history_days isn't a number of days: {group.get('history_days')!r};"
            f" {default.history_days}"
        )
        days = default.history_days
    write_ratings = group.get("write_ratings", default.write_ratings)
    if not isinstance(write_ratings, bool):
        problems.append(f"tags.write_ratings isn't true or false: {write_ratings!r}; on")
        write_ratings = default.write_ratings
    scale = group.get("rating_scale", default.rating_scale)
    if isinstance(scale, str):
        scale = "-".join(scale.strip().lower().replace("_", " ").split())
    if scale not in RATING_SCALES:
        problems.append(
            f"tags.rating_scale isn't windows-media or musikata: {group.get('rating_scale')!r};"
            " windows-media"
        )
        scale = default.rating_scale
    genres = None
    if "genres" in group:
        genres = _names(group["genres"])
        if genres is None:
            problems.append(
                f"tags.genres isn't a list of genres: {group['genres']!r}; the built-in"
            )
    same = _same_genres(group.get("same_genres", []), problems)
    articles = _names(group.get("articles", list(ARTICLES)))
    if articles is None:
        problems.append(
            f"tags.articles isn't a list of words: {group.get('articles')!r}; The, A and An"
        )
        articles = ARTICLES
    user = _user_patterns(data.get("patterns", {}), problems)
    layout = _layout(data.get("patterns", {}), problems)
    return RootTags(
        str(version), keep, history, days, write_ratings, str(scale), tuple(problems), genres, same,
        user, layout, articles,
    )  # fmt: skip


def _layout(group: object, problems: list[str]) -> str | None:
    """The `patterns` group's `organize` (R12.1, R13.4): Organize files' layout, as written; None
    (the default) when there is none, or it isn't text or is blank, named in `problems`. A layout
    R12.1 can't use is the dialog's to pass by (patterns.parse, `naming`)."""
    if not isinstance(group, dict) or "organize" not in group:
        return None
    text = group["organize"]
    if not isinstance(text, str) or not text.strip():
        problems.append(f"patterns.organize isn't a layout: {text!r}; the default")
        return None
    return text.strip()


def _user_patterns(group: object, problems: list[str]) -> tuple[str, ...]:
    """The `patterns` group's `user` (R3.3, R13.4): its patterns that are text and not blank, in
    order, each once; what else it holds named in `problems` and passed by. A pattern R3.2 can't
    use is kept as written: detection passes it by (patterns.patterns_of)."""
    if not isinstance(group, dict):
        problems.append(f"patterns isn't a group: {group!r}")
        return ()
    user = group.get("user", [])
    if not isinstance(user, list):
        problems.append(f"patterns.user isn't a list of patterns: {user!r}; none")
        return ()
    out: list[str] = []
    for text in user:
        if not isinstance(text, str) or not text.strip():
            problems.append(f"patterns.user holds what isn't a pattern: {text!r}")
        elif text.strip() not in out:
            out.append(text.strip())
    return tuple(out)


def root_tags(root: str) -> RootTags:
    """The root's Tags settings for writing (`parse_root_tags`) from its settings.json; the
    defaults when it has none, or it can't be read, each problem logged. A root opened for the
    first time is given its copy of the configured root's first (`first_settings`, R13.9.1)."""
    path = root_path(root)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return RootTags()
    except OSError as e:
        log.warning("couldn't read %s: %s; writing tags takes the defaults", path, e)
        return RootTags(problems=(f"couldn't be read: {e}",))
    found = parse_root_tags(text)
    for problem in found.problems:
        log.warning("%s: %s", path, problem)
    return found


# ---------- the root's own settings.json: the playlists folder (R8.1, R13.6) ----------

PLAYLISTS_FOLDER = "Playlists"  # R8.1: under the music root, by default


def parse_root_playlists(text: str) -> tuple[str, tuple[str, ...]]:
    """The `playlists` group's `folder` in the root's settings.json, `text` (R13.6, A2.10): where
    new playlists are made, a folder under the root with `/` (`\\` read as `/`, the `/` at its
    ends taken off); what can't be one (not text, empty, absolute, leading out of the root through
    `..`, or hidden, which the scan passes by, R2.3.1) is named in the problems and takes the
    default, `Playlists`. (folder, problems)."""
    try:
        data = json.loads(text.removeprefix("﻿"))
    except ValueError:
        return PLAYLISTS_FOLDER, ("it isn't JSON: the playlists folder is Playlists",)
    group = data.get("playlists", {}) if isinstance(data, dict) else {}
    if not isinstance(group, dict):
        return PLAYLISTS_FOLDER, (f"playlists isn't a group: {group!r}",)
    value = group.get("folder", PLAYLISTS_FOLDER)
    slashed = value.replace("\\", "/").strip() if isinstance(value, str) else ""
    folder = slashed.strip("/")
    parts = folder.split("/")
    if (
        not folder
        or slashed.startswith("/")
        or (len(folder) > 1 and folder[1] == ":")
        or any(not p.strip() or p in (".", "..") or p.startswith(".") for p in parts)
    ):
        return PLAYLISTS_FOLDER, (
            f"playlists.folder isn't a folder under the music root: {value!r}; Playlists",
        )
    return "/".join(p.strip() for p in parts), ()


def root_playlists(root: str) -> str:
    """The playlists folder of the root (`parse_root_playlists`) from its settings.json; the
    default when it has none or it can't be read, each problem logged."""
    path = root_path(root)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return PLAYLISTS_FOLDER
    except OSError as e:
        log.warning("couldn't read %s: %s; the playlists folder is Playlists", path, e)
        return PLAYLISTS_FOLDER
    folder, problems = parse_root_playlists(text)
    for problem in problems:
        log.warning("%s: %s", path, problem)
    return folder


# ---------- the root's own settings.json: where saved lyrics go (R13.11) ----------

LYRICS_SAVE = ("lrc", "tags", "both")  # R13.11: beside the song as .lrc (the default), its tags


def parse_root_lyrics(text: str) -> tuple[str, tuple[str, ...]]:
    """The `lyrics` group's `save` in the root's settings.json, `text` (R13.11, A2.10): where saved
    lyrics go, one of LYRICS_SAVE, read in any case and with spaces around it; what can't be one is
    named in the problems and takes the default, `lrc`. (save, problems)."""
    try:
        data = json.loads(text.removeprefix("\ufeff"))
    except ValueError:
        return LYRICS_SAVE[0], ("it isn't JSON: saved lyrics go beside the songs as .lrc",)
    if not isinstance(data, dict):
        return LYRICS_SAVE[0], ("it isn't a JSON object: saved lyrics go beside the songs",)
    group = data.get("lyrics", {})
    if not isinstance(group, dict):
        return LYRICS_SAVE[0], (f"lyrics isn't a group: {group!r}",)
    value = group.get("save", LYRICS_SAVE[0])
    if isinstance(value, str) and value.strip().lower() in LYRICS_SAVE:
        return value.strip().lower(), ()
    return LYRICS_SAVE[0], (f"lyrics.save isn't lrc, tags or both: {value!r}; lrc",)


def root_lyrics(root: str) -> str:
    """Where the root's saved lyrics go (`parse_root_lyrics`) from its settings.json; `lrc` when it
    has none or it can't be read, each problem logged."""
    path = root_path(root)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return LYRICS_SAVE[0]
    except OSError as e:
        log.warning("couldn't read %s: %s; saved lyrics go beside the songs", path, e)
        return LYRICS_SAVE[0]
    save, problems = parse_root_lyrics(text)
    for problem in problems:
        log.warning("%s: %s", path, problem)
    return save


# ---------- the root's own settings.json, whole (R13.2 to R13.6, R13.9, R13.11) ----------

COVER_NAME = "cover.jpg"  # R5.3, R13.5: the cover file's name
EMBED_MAX = 1200  # R5.3, R13.5: the largest side embedded
JPEG_QUALITY = 90  # R5.3, R13.5
ATTENTION_MIN = 500  # R5.6, R13.5: a cover under this a side needs attention
PLAYLIST_KINDS = ("m3u8", "m3u")  # R13.6: new playlists' kind, UTF-8 or the system's encoding


@dataclass(frozen=True)
class RootArt:
    """R13.5's Album art: the cover file's name, the largest side an image is shrunk to before it
    is embedded and the JPEG quality it is saved at (R5.3), and the side under which Needs
    attention reports a cover (R5.6)."""

    file_name: str = COVER_NAME
    embed_max: int = EMBED_MAX
    jpeg_quality: int = JPEG_QUALITY
    attention_min: int = ATTENTION_MIN


@dataclass(frozen=True)
class RootPlaylists:
    """R13.6's Playlists: the playlists folder under the root (R8.1), whether entries are written
    relative to the playlist (on), and the kind new playlists are made as (`m3u8`, UTF-8; `m3u`,
    the system's encoding, for old players)."""

    folder: str = PLAYLISTS_FOLDER
    relative: bool = True
    encoding: str = "m3u8"


@dataclass(frozen=True)
class Root:
    """The root's own settings.json as read (R13.9): Tags, Path patterns and the layout
    (`tags`, RootTags), Album art (`art`), Playlists (`playlists`), where saved lyrics go
    (`lyrics`, one of LYRICS_SAVE) and the folders to skip (`skip`, under the root with `/`);
    `data`, the file as read, which a rewrite keeps; `newer`, a newer MusiKata's format, never
    written; and what couldn't be used, for the log."""

    tags: RootTags = field(default_factory=RootTags)
    art: RootArt = field(default_factory=RootArt)
    playlists: RootPlaylists = field(default_factory=RootPlaylists)
    lyrics: str = LYRICS_SAVE[0]
    skip: tuple[str, ...] = ()
    data: Mapping[str, object] = field(default_factory=dict)
    newer: bool = False
    problems: tuple[str, ...] = ()


def _sides(group: Mapping[str, object], key: str, default: int, most: int, problems: list[str]
           ) -> int:  # fmt: skip
    value = _whole(group.get(key, default), 1, most)
    if value is None:
        problems.append(f"album_art.{key} isn't 1 to {most}: {group.get(key)!r}; {default}")
        return default
    return value


def _art(value: object, problems: list[str]) -> RootArt:
    """album_art (R13.5): what of it can be used, the rest its defaults (R13.9). The file name is
    a name alone, no folder, with an image's extension."""
    if not isinstance(value, dict):
        problems.append(f"album_art isn't a group: {value!r}")
        return RootArt()
    default = RootArt()
    name = value.get("file_name", default.file_name)
    if not isinstance(name, str) or cover_name_problem(name):
        problems.append(f"album_art.file_name isn't a cover's file name: {name!r}; cover.jpg")
        name = default.file_name
    return RootArt(
        name.strip(),
        _sides(value, "embed_max", default.embed_max, 10_000, problems),
        _sides(value, "jpeg_quality", default.jpeg_quality, 100, problems),
        _sides(value, "attention_min", default.attention_min, 10_000, problems),
    )


def cover_name_problem(name: str) -> str:
    """Why `name` can't be the cover file's name (R13.5): empty, holding a folder, hidden, or not
    a JPEG's name (`cover.jpg` is written as a JPEG); "" when it can."""
    name = name.strip()
    if not name:
        return "Type a file name, such as cover.jpg"
    if "/" in name or "\\" in name or name.startswith("."):
        return "A file name alone, with no folder"
    if not name.lower().endswith((".jpg", ".jpeg")):
        return "The cover is written as a JPEG: end it in .jpg"
    return ""


def _skip(value: object, problems: list[str]) -> tuple[str, ...]:
    """skip (R13.2): folders under the root with `/` (`\\` read as `/`, the `/` at their ends
    taken off), each once; one that isn't a folder under the root is named and passed by."""
    if not isinstance(value, list):
        problems.append(f"skip isn't a list of folders: {value!r}; none")
        return ()
    out: list[str] = []
    for item in value:
        folder = skip_folder(item) if isinstance(item, str) else None
        if folder is None:
            problems.append(f"skip holds what isn't a folder under the root: {item!r}")
        elif folder not in out:
            out.append(folder)
    return tuple(out)


def skip_folder(text: str) -> str | None:
    """`text` as a folder under the root, with `/`; None when it can't be one (empty, absolute,
    a drive's, leading out through `..`)."""
    slashed = text.replace("\\", "/").strip()
    folder = slashed.strip("/")
    parts = folder.split("/")
    if (
        not folder
        or slashed.startswith("/")
        or (len(folder) > 1 and folder[1] == ":")
        or any(not p.strip() or p in (".", "..") for p in parts)
    ):
        return None
    return "/".join(p.strip() for p in parts)


def parse_root(text: str) -> Root:
    """The root's own settings in `text`, its settings.json, whatever was written there: what
    can't be used is named in `problems` and takes its default (R13.9); a newer format is read for
    what it can and marked never to be written (A2.10)."""
    tags = parse_root_tags(text)
    folder, folder_problems = parse_root_playlists(text)
    lyrics, lyrics_problems = parse_root_lyrics(text)
    try:
        data = json.loads(text.removeprefix("\ufeff"))
    except ValueError:
        return Root(tags, playlists=RootPlaylists(folder), lyrics=lyrics, problems=tags.problems)
    if not isinstance(data, dict):
        return Root(tags, playlists=RootPlaylists(folder), lyrics=lyrics, problems=tags.problems)
    problems = list(tags.problems) + list(folder_problems) + list(lyrics_problems)
    fmt = data.get("format")
    newer = isinstance(fmt, int) and not isinstance(fmt, bool) and fmt > FORMAT
    if newer:
        problems.append(f"it is format {fmt}, from a newer MusiKata: it is read, not written")
    group = data.get("playlists", {})
    group = group if isinstance(group, dict) else {}
    playlists = RootPlaylists(
        folder,
        _flag(group, "relative", True, problems, "playlists"),
        _choice(group, "encoding", PLAYLIST_KINDS, "m3u8", problems, "playlists"),
    )
    return Root(
        tags, _art(data.get("album_art", {}), problems), playlists, lyrics,
        _skip(data.get("skip", []), problems), data, newer, tuple(problems),
    )  # fmt: skip


def read_root(path: str) -> tuple[str | None, str]:
    """The text of the root's settings.json at `path` (None: there is none) and why it couldn't
    be read ("" when it could)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(), ""
    except FileNotFoundError:
        return None, ""
    except OSError as e:
        log.warning("couldn't read %s: %s; its settings take their defaults", path, e)
        return None, str(e)


def root_values(found: Root) -> dict[str, dict[str, object]]:
    """The root's settings' values as the file holds them, by group ("" for the file's own
    fields, `skip`): what Settings shows (R13.2 to R13.6, R13.11), each the default where the
    file's couldn't be used (R13.9)."""
    t, a, p = found.tags, found.art, found.playlists
    return {
        "tags": {
            "id3_version": t.id3_version, "write_ratings": t.write_ratings,
            "rating_scale": t.rating_scale, "history": t.history,
            "history_days": t.history_days, "genres": t.genres, "same_genres": t.same_genres,
            "articles": t.articles, "keep_modified_times": t.keep_modified_times,
        },
        "patterns": {"user": t.patterns, "organize": t.layout},
        "album_art": {
            "file_name": a.file_name, "embed_max": a.embed_max, "jpeg_quality": a.jpeg_quality,
            "attention_min": a.attention_min,
        },
        "playlists": {"folder": p.folder, "relative": p.relative, "encoding": p.encoding},
        "lyrics": {"save": found.lyrics},
        "": {"skip": found.skip},
    }  # fmt: skip


def with_root_fields(found: Root, group: str, fields: Mapping[str, object]) -> dict[str, object]:
    """The root's settings.json's content with `fields` set in `group` ("" for the file's own,
    `skip`): the rest as it was read, fields it doesn't know included (A2.10), and the values it
    couldn't use written as their defaults (`mended`, R13.9). A value of None takes the field
    out (its default)."""
    data = dict(found.data)
    data["format"] = FORMAT
    mended(data, root_values(found))
    if group:
        old = data.get(group)
        target = dict(old) if isinstance(old, dict) else {}
        data[group] = target
    else:
        target = data
    for key, value in fields.items():
        if value is None:
            target.pop(key, None)
        else:
            target[key] = [list(v) if isinstance(v, tuple) else v for v in value] if isinstance(
                value, tuple | list) else value  # fmt: skip
    return data


def set_root(root: str, group: str, **fields: object) -> Root | None:
    """Keeps `fields` in `group` of the root's own settings.json (R13.9), read again first so
    what another computer wrote since is kept; the settings as written, or None, logged, when they
    can't be: a newer MusiKata's file (A2.10), one that can't be read, which writing would empty,
    or a .musikata that can't be written (R1.5.2)."""
    path = root_path(root)
    what = ", ".join(f"{group}.{k}" if group else k for k in fields)
    text, error = read_root(path)
    if error:
        log.warning("didn't keep %s: %s couldn't be read", what, path)
        return None
    found = parse_root(text) if text is not None else Root()
    if found.newer:
        log.warning("didn't keep %s: %s is a newer MusiKata's", what, path)
        return None
    if text is not None and not found.data and found.problems:
        log.warning("didn't keep %s: %s couldn't be read, and is left as it is", what, path)
        return None
    data = with_root_fields(found, group, fields)
    if not save(path, data, what):
        return None
    return parse_root(json.dumps(data))


def set_root_at(root: str, keys: Sequence[str], value: object) -> Root | None:
    """`set_root` for one value at any depth: `keys` its path in settings.json (sync's
    `settings` entry, `organize.rules.various.after`), each group made as needed, None taking the
    value out; a name of any spelling, `root` and `group` included."""
    if not keys:
        return None
    path = root_path(root)
    what = ".".join(keys)
    text, error = read_root(path)
    if error:
        log.warning("didn't keep %s: %s couldn't be read", what, path)
        return None
    found = parse_root(text) if text is not None else Root()
    if found.newer:
        log.warning("didn't keep %s: %s is a newer MusiKata's", what, path)
        return None
    if text is not None and not found.data and found.problems:
        log.warning("didn't keep %s: %s couldn't be read, and is left as it is", what, path)
        return None
    data = with_root_fields(found, "", {})
    target: dict[str, object] = data
    for k in keys[:-1]:
        old = target.get(k)
        target[k] = dict(old) if isinstance(old, dict) else {}
        target = target[k]  # type: ignore[assignment]  # made a dict just above
    if value is None:
        target.pop(keys[-1], None)
    else:
        target[keys[-1]] = [list(v) if isinstance(v, tuple) else v for v in value] if isinstance(
            value, tuple | list) else value  # fmt: skip
    if not save(path, data, what):
        return None
    return parse_root(json.dumps(data))


def first_settings(root: str, configured: str | None) -> tuple[str | None, str]:
    """The root's own settings.json's text (None: none, the defaults) and where it came from
    ("own", "copied", "defaults"). A root opened for the first time, without one, starts with a
    copy of the configured root's (R13.9.1), so a second root is tagged and named the way the
    first is; the copy is written into its .musikata when that can be written (R1.5.2), and used
    for this run either way. With no configured root, or the configured root's own file missing
    or unreadable, it starts with the defaults."""
    text, error = read_root(root_path(root))
    if text is not None or error:
        return text, "own"
    if configured is None or os.path.normpath(configured) == os.path.normpath(root):
        return None, "defaults"
    copied, _ = read_root(root_path(configured))
    if copied is None:
        return None, "defaults"
    found = parse_root(copied)
    if not found.data or found.newer:  # nothing to copy, or a newer MusiKata's
        return None, "defaults"
    data = dict(found.data)
    save(root_path(root), data, f"the settings of {configured}, copied for a new root (R13.9.1)")
    return copied, "copied"
