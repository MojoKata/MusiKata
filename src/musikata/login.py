"""Start at login (R20.8, A8.19): MusiKata registered to start when the user logs in, with
`--background`, so it starts without its window; unregistered when the switch is turned off.

What is written, and where, are plain functions of the platform, the environment and how MusiKata
runs (`command`, `item_for`), tested without touching the system:

- **Linux**: an XDG autostart file, `$XDG_CONFIG_HOME/autostart/musikata.desktop` (`~/.config` when
  the variable isn't set or isn't a whole path), its `Exec` quoted as the Desktop Entry
  specification asks (`desktop_exec`).
- **Windows**: the `MusiKata` value of the per-user Run key,
  `HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`, a command line quoted as Windows reads
  it (`subprocess.list2cmdline`).
- **macOS**: a LaunchAgent, `~/Library/LaunchAgents/io.github.mojokata.MusiKata.plist`, run at load.

The command is the AppImage's file when MusiKata runs from one (`$APPIMAGE`), the program itself
when frozen (the Windows and macOS builds), and the Python running it with `-m musikata` from
source. The writing is a thin edge (`Files`, `Registry`) given to `registered`, `register`,
`unregister` and `refresh`; tests give it a temporary folder and a fake registry. The switch shows
what is registered when MusiKata starts, so an item the user removed by hand reads off; one
registered by an older place of MusiKata (an AppImage moved or updated) is written anew."""

from __future__ import annotations

import contextlib
import logging
import os
import plistlib
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

log = logging.getLogger(__name__)

FLAG = "--background"  # started at login: no window (A8.19)
LABEL = "io.github.mojokata.MusiKata"  # the macOS bundle's identifier (packaging/musikata.spec)
NAME = "MusiKata"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
FILE, REGISTRY = "file", "registry"
# what a Desktop Entry's Exec argument may not hold unquoted (the specification's reserved
# characters, and the space, tab and newline that part arguments)
RESERVED = frozenset(" \t\n\"'\\><~|&;$*?#()`")
QUOTED = frozenset('"`$\\')  # escaped with a backslash inside double quotes


@dataclass(frozen=True)
class Item:
    """A login item: a file (`kind` FILE, `where` its path) or a registry value (REGISTRY, `where`
    its name under RUN_KEY), and what it holds (`content`)."""

    kind: str
    where: str
    content: str


def command(frozen: bool, executable: str, env: Mapping[str, str]) -> list[str]:
    """What starts MusiKata at login, without its window: the AppImage (`$APPIMAGE`), the frozen
    program, or the Python running it from source with `-m musikata`."""
    appimage = env.get("APPIMAGE", "")
    if appimage:
        return [appimage, FLAG]
    if frozen:
        return [executable, FLAG]
    return [executable, "-m", "musikata", FLAG]


def desktop_arg(arg: str) -> str:
    """One argument of a Desktop Entry's Exec: in double quotes when it holds a reserved
    character, `"`, `` ` ``, `$` and `\\` escaped there; `%` doubled, as a field code would read it
    otherwise."""
    if arg and not RESERVED & set(arg):
        return arg.replace("%", "%%")
    inner = "".join("\\" + c if c in QUOTED else c for c in arg)
    return '"' + inner.replace("%", "%%") + '"'


def desktop_exec(args: Sequence[str]) -> str:
    """The Exec value for `args`, as the file holds it: the arguments quoted (`desktop_arg`), then
    each backslash written twice, the string escape every value of the file is read with."""
    return " ".join(desktop_arg(a) for a in args).replace("\\", "\\\\")


def desktop_file(args: Sequence[str]) -> str:
    """The XDG autostart file starting `args`."""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={NAME}\n"
        "Comment=Keeps your music in sync, without its window\n"
        f"Exec={desktop_exec(args)}\n"
        "Icon=musikata\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def launch_agent(args: Sequence[str]) -> str:
    """The LaunchAgent's plist starting `args` at login, once."""
    data: dict[str, Any] = {"Label": LABEL, "ProgramArguments": list(args), "RunAtLoad": True,
                            "ProcessType": "Interactive"}  # fmt: skip
    return plistlib.dumps(data).decode("utf-8")


def config_home(env: Mapping[str, str], home: str) -> str:
    """XDG's config folder: `$XDG_CONFIG_HOME` when it is a whole path, else `~/.config`."""
    given = env.get("XDG_CONFIG_HOME", "")
    return given if os.path.isabs(given) else os.path.join(home, ".config")


def item_for(platform: str, env: Mapping[str, str], home: str, args: Sequence[str]) -> Item | None:
    """The login item starting `args` on `platform` (sys.platform's: "linux", "win32",
    "darwin"); None on any other, where Start at login does nothing."""
    if platform.startswith("linux"):
        path = os.path.join(config_home(env, home), "autostart", "musikata.desktop")
        return Item(FILE, path, desktop_file(args))
    if platform == "win32":
        return Item(REGISTRY, NAME, subprocess.list2cmdline(list(args)))
    if platform == "darwin":
        path = os.path.join(home, "Library", "LaunchAgents", f"{LABEL}.plist")
        return Item(FILE, path, launch_agent(args))
    return None


def enabled_text(content: str) -> bool:
    """Whether an autostart file's text starts MusiKata: not when it says `Hidden=true` or
    `X-GNOME-Autostart-enabled=false`, as the desktops' own settings write to turn one off."""
    for line in content.splitlines():
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().lower()
        if (key, value) in (("Hidden", "true"), ("X-GNOME-Autostart-enabled", "false")):
            return False
    return True


# ---------- the edge ----------


class Edge(Protocol):
    """Where login items are kept: `read` gives what one holds, None when there is none."""

    def read(self, item: Item) -> str | None: ...
    def write(self, item: Item) -> None: ...
    def remove(self, item: Item) -> None: ...


class Files:
    """Login items as files (Linux, macOS)."""

    def read(self, item: Item) -> str | None:
        try:
            with open(item.where, encoding="utf-8", errors="replace") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def write(self, item: Item) -> None:
        os.makedirs(os.path.dirname(item.where), exist_ok=True)
        part = item.where + ".part"
        with open(part, "w", encoding="utf-8", newline="\n") as f:
            f.write(item.content)
        os.replace(part, item.where)

    def remove(self, item: Item) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.remove(item.where)


class Registry:
    """Login items as values of the per-user Run key (Windows), through `winreg` or a module
    with its functions (the tests' fake)."""

    def __init__(self, winreg: Any) -> None:
        self._reg = winreg

    def read(self, item: Item) -> str | None:
        reg = self._reg
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _kind = reg.QueryValueEx(key, item.where)
        except FileNotFoundError:
            return None
        return str(value)

    def write(self, item: Item) -> None:
        reg = self._reg
        with reg.CreateKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
            reg.SetValueEx(key, item.where, 0, reg.REG_SZ, item.content)

    def remove(self, item: Item) -> None:
        reg = self._reg
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
                reg.DeleteValue(key, item.where)
        except FileNotFoundError:
            pass


def edge_for(item: Item) -> Edge:
    """The system's edge for `item`: the registry for a Run value, else files."""
    if item.kind == REGISTRY:
        import winreg  # Windows only

        return Registry(winreg)
    return Files()


def registered(item: Item, edge: Edge) -> bool:
    """Whether MusiKata is registered to start at login: its item there, and, for a file, not
    turned off in it (`enabled_text`). One that can't be read reads off, logged."""
    try:
        found = edge.read(item)
    except OSError as e:
        log.warning("couldn't read the login item %s: %s; Start at login reads off", item.where, e)
        return False
    if found is None:
        return False
    return enabled_text(found) if item.kind == FILE else True


def register(item: Item, edge: Edge) -> bool:
    """Start at login turned on: the item written. False, logged, when it can't be."""
    try:
        edge.write(item)
    except OSError as e:
        log.warning("couldn't register MusiKata to start at login (%s): %s", item.where, e)
        return False
    log.info("MusiKata starts at login: %s", item.where)
    return True


def unregister(item: Item, edge: Edge) -> bool:
    """Start at login turned off: the item removed. False, logged, when it can't be."""
    try:
        edge.remove(item)
    except OSError as e:
        log.warning("couldn't stop MusiKata starting at login (%s): %s", item.where, e)
        return False
    log.info("MusiKata no longer starts at login: %s removed", item.where)
    return True


def set_on(on: bool, item: Item, edge: Edge) -> bool:
    """The switch turned on or off: registered or unregistered; False when that failed."""
    return register(item, edge) if on else unregister(item, edge)


def refresh(item: Item, edge: Edge) -> bool:
    """At start: whether MusiKata is registered (`registered`), its item written anew when it
    holds another command (MusiKata moved, an AppImage updated under another name)."""
    if not registered(item, edge):
        return False
    try:
        found = edge.read(item)
    except OSError:
        return True
    if found != item.content:
        log.info("the login item %s starts another MusiKata: written anew", item.where)
        register(item, edge)
    return True
