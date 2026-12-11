"""Start at login (musikata.login, R20.8, A8.19): what is written and where, per platform, frozen
or from source or an AppImage, with paths holding spaces, quotes and other scripts; and the edge's
files in a temporary folder and a fake registry."""

from __future__ import annotations

import os
import plistlib
import subprocess

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from musikata import login
from musikata.login import FILE, FLAG, REGISTRY, Item

HOME = "/home/ana"
PATHS = [
    "/usr/bin/python3",
    "/home/ana/Apps/MusiKata-1.2.0-x86_64.AppImage",
    "/home/ana/My Apps/MusiKata.AppImage",  # a space
    "/home/ana/Programmes/Musique/Élodie's MusiKata",  # non-ASCII and a quote
    "/home/ana/音楽/MusiKata",
    '/home/ana/"odd" $HOME `x` \\ 100%/MusiKata',  # every character the quoting escapes
    "C:\\Program Files\\MusiKata\\MusiKata.exe",
    "C:\\Users\\Zoë\\AppData\\Local\\Programs\\Python\\Python314\\python.exe",
    "/Applications/MusiKata.app/Contents/MacOS/MusiKata",
]


# ---------- the command ----------


@pytest.mark.parametrize("path", PATHS)
def test_the_command_is_the_appimage_the_frozen_program_or_python_running_the_package(path):
    """A8.19: --background, after the AppImage's file, the frozen program, or `python -m
    musikata` from source; the AppImage wins, as its Python is inside the image."""
    assert login.command(True, path, {}) == [path, FLAG]
    assert login.command(False, path, {}) == [path, "-m", "musikata", FLAG]
    image = {"APPIMAGE": path}
    assert login.command(False, "/tmp/.mount_x/usr/python/bin/python3", image) == [path, FLAG]
    assert login.command(True, "/elsewhere", image) == [path, FLAG]
    assert FLAG == "--background"


# ---------- Linux: the XDG autostart file ----------


def unescape_value(value: str) -> str:
    """A Desktop Entry value read as the specification says: \\s, \\n, \\t, \\r and \\\\."""
    out, i = [], 0
    while i < len(value):
        c = value[i]
        if c == "\\" and i + 1 < len(value):
            out.append({"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(
                value[i + 1], "\\" + value[i + 1]))  # fmt: skip
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def exec_args(value: str) -> list[str]:
    """Exec's arguments as a desktop reads them: the value unescaped, then split at spaces
    outside double quotes, `\\"`, `` \\` ``, `\\$` and `\\\\` inside them, and `%%` a `%`."""
    text, args, i = unescape_value(value), [], 0
    current: list[str] | None = None
    while i < len(text):
        c = text[i]
        if c == " ":
            if current is not None:
                args.append("".join(current))
                current = None
            i += 1
            continue
        current = current if current is not None else []
        if c == '"':
            i += 1
            while text[i] != '"':
                if text[i] == "\\" and text[i + 1] in '"`$\\':
                    i += 1
                current.append(text[i])
                i += 1
            i += 1
            continue
        current.append(c)
        i += 1
    if current is not None:
        args.append("".join(current))
    return [a.replace("%%", "%") for a in args]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("frozen", [True, False])
def test_linuxs_autostart_file_starts_the_command_whatever_its_path_holds(path, frozen):
    """R20.8: the autostart file's Exec reads back as the command, a path's spaces, quotes,
    dollars, backslashes, per cents and other scripts kept."""
    args = login.command(frozen, path, {})
    item = login.item_for("linux", {}, HOME, args)
    assert item == Item(FILE, f"{HOME}/.config/autostart/musikata.desktop", item.content)
    lines = item.content.splitlines()
    assert lines[0] == "[Desktop Entry]" and "Type=Application" in lines
    assert "Name=MusiKata" in lines and "X-GNOME-Autostart-enabled=true" in lines
    (exec_line,) = [line for line in lines if line.startswith("Exec=")]
    assert exec_args(exec_line.removeprefix("Exec=")) == args


@given(st.lists(st.text(st.characters(exclude_categories=("Cs", "Cc"))), min_size=1, max_size=4))
@example(["a b", '"', "`$\\", "%f", ""])
def test_any_arguments_read_back_from_exec_as_given(args):
    assert exec_args(login.desktop_exec(args)) == args


def test_an_argument_with_nothing_to_quote_is_written_as_it_is():
    assert login.desktop_exec(["/usr/bin/musikata", "--background"]) == (
        "/usr/bin/musikata --background")  # fmt: skip
    assert login.desktop_exec(["/a/b c"]) == '"/a/b c"'
    assert login.desktop_exec(['/a/"b"']) == '"/a/\\\\"b\\\\""'  # \" in quotes, \\ in the file
    assert login.desktop_exec(["/a/100%"]) == "/a/100%%"
    assert login.desktop_exec(["/home/zoë/MusiKata"]) == "/home/zoë/MusiKata"


@pytest.mark.parametrize(
    "env, folder",
    [
        ({}, f"{HOME}/.config"),
        ({"XDG_CONFIG_HOME": "/srv/conf"}, "/srv/conf"),
        ({"XDG_CONFIG_HOME": ""}, f"{HOME}/.config"),
        ({"XDG_CONFIG_HOME": "relative/conf"}, f"{HOME}/.config"),  # the specification ignores it
    ],
)
def test_the_autostart_folder_is_xdg_config_home_when_it_is_a_whole_path(env, folder):
    item = login.item_for("linux", env, HOME, ["x"])
    assert item is not None and item.where == os.path.join(folder, "autostart", "musikata.desktop")


@pytest.mark.parametrize(
    "text, on",
    [
        ("[Desktop Entry]\nExec=x\n", True),
        ("[Desktop Entry]\nHidden=true\n", False),
        ("[Desktop Entry]\nHidden = True\n", False),
        ("[Desktop Entry]\nHidden=false\n", True),
        ("[Desktop Entry]\nX-GNOME-Autostart-enabled=false\n", False),
        ("[Desktop Entry]\r\nX-GNOME-Autostart-enabled=false\r\n", False),
        ("[Desktop Entry]\nX-GNOME-Autostart-enabled=true\n", True),
        ("", True),
    ],
)
def test_an_autostart_file_turned_off_by_the_desktop_reads_off(text, on):
    """What GNOME's and KDE's own settings write to turn an autostart item off."""
    assert login.enabled_text(text) is on


# ---------- Windows: the Run key ----------


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("frozen", [True, False])
def test_windows_run_value_is_the_command_line_quoted_as_windows_reads_it(path, frozen):
    args = login.command(frozen, path, {})
    item = login.item_for("win32", {}, "C:\\Users\\ana", args)
    assert item == Item(REGISTRY, "MusiKata", subprocess.list2cmdline(args))
    if " " in path:
        assert item.content.startswith('"')
    assert item.content.endswith(" --background")


def test_a_path_with_spaces_is_quoted_whole_on_windows():
    item = login.item_for(
        "win32", {}, "C:\\Users\\ana", ["C:\\Program Files\\MusiKata\\MusiKata.exe", FLAG]
    )
    assert item is not None
    assert item.content == '"C:\\Program Files\\MusiKata\\MusiKata.exe" --background'


# ---------- macOS: the LaunchAgent ----------


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("frozen", [True, False])
def test_macos_launch_agent_runs_the_command_at_load(path, frozen):
    args = login.command(frozen, path, {})
    item = login.item_for("darwin", {}, "/Users/ana", args)
    assert item is not None and item.kind == FILE
    assert item.where == "/Users/ana/Library/LaunchAgents/io.github.mojokata.MusiKata.plist"
    data = plistlib.loads(item.content.encode("utf-8"))
    assert data == {"Label": "io.github.mojokata.MusiKata", "ProgramArguments": args,
                    "RunAtLoad": True, "ProcessType": "Interactive"}  # fmt: skip


def test_another_platform_has_no_login_item():
    assert login.item_for("freebsd14", {}, HOME, ["x"]) is None
    assert login.item_for("linux2", {}, HOME, ["x"]) is not None  # an old Python's name


# ---------- the edge: files ----------


def test_a_file_registered_reads_on_and_unregistered_reads_off(tmp_path):
    """R20.8: turned on, the file is written (its folder made); off, removed; removed by hand, the
    switch reads off; removed twice, nothing breaks."""
    edge = login.Files()
    item = login.item_for("linux", {"XDG_CONFIG_HOME": str(tmp_path / "c f")}, HOME,
                          ["/a b/MusiKata", FLAG])  # fmt: skip
    assert item is not None and not login.registered(item, edge)
    assert login.set_on(True, item, edge) and login.registered(item, edge)
    with open(item.where, encoding="utf-8") as f:
        assert f.read() == item.content
    assert not os.path.exists(item.where + ".part")
    assert login.set_on(False, item, edge) and not login.registered(item, edge)
    assert login.unregister(item, edge) and not os.path.exists(item.where)
    login.register(item, edge)
    os.remove(item.where)  # by hand
    assert not login.registered(item, edge) and not login.refresh(item, edge)


def test_a_file_turned_off_by_the_desktop_is_off_and_left_as_it_is(tmp_path):
    edge = login.Files()
    item = Item(FILE, str(tmp_path / "musikata.desktop"), login.desktop_file(["x"]))
    with open(item.where, "w", encoding="utf-8") as f:
        f.write(item.content + "Hidden=true\n")
    assert not login.registered(item, edge) and not login.refresh(item, edge)
    with open(item.where, encoding="utf-8") as f:
        assert f.read().endswith("Hidden=true\n")


def test_at_start_an_item_starting_another_musikata_is_written_anew(tmp_path, caplog):
    """An AppImage moved or updated under another name: the item is made to start this one."""
    caplog.set_level("INFO")
    edge = login.Files()
    old = Item(FILE, str(tmp_path / "a" / "musikata.desktop"), login.desktop_file(["/old", FLAG]))
    new = Item(FILE, old.where, login.desktop_file(["/new", FLAG]))
    assert not login.refresh(new, edge)  # nothing registered: nothing written
    assert not os.path.exists(new.where)
    login.register(old, edge)
    assert login.refresh(new, edge)
    assert edge.read(new) == new.content and "written anew" in caplog.text
    assert login.refresh(new, edge) and edge.read(new) == new.content


def test_a_folder_that_cant_be_written_says_so_and_reads_off(tmp_path, caplog):
    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the folder would be")
    item = Item(FILE, str(blocked / "autostart" / "musikata.desktop"), "x")
    edge = login.Files()
    assert not login.register(item, edge) and "couldn't register" in caplog.text
    assert not login.registered(item, edge)  # NotADirectoryError: read as off, logged
    assert "couldn't read the login item" in caplog.text
    assert not login.unregister(item, edge) and "couldn't stop" in caplog.text
    assert not login.refresh(item, edge)


# ---------- the edge: the registry ----------


class FakeKey:
    def __init__(self, values):
        self.values = values

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeWinreg:
    """winreg's functions the edge calls, over a dict of the Run key's values (None: no key)."""

    HKEY_CURRENT_USER, REG_SZ, KEY_SET_VALUE = object(), 1, 2

    def __init__(self, values=None, broken=False):
        self.values, self.broken, self.calls = values, broken, []

    def _key(self, root, path):
        assert root is self.HKEY_CURRENT_USER and path == login.RUN_KEY
        if self.broken:
            raise PermissionError("access denied")
        if self.values is None:
            raise FileNotFoundError(path)
        return FakeKey(self.values)

    def OpenKey(self, root, path, reserved=0, access=0):  # noqa: N802
        self.calls.append(("open", access))
        return self._key(root, path)

    def CreateKey(self, root, path):  # noqa: N802
        if self.values is None and not self.broken:
            self.values = {}
        return self._key(root, path)

    def QueryValueEx(self, key, name):  # noqa: N802
        if name not in key.values:
            raise FileNotFoundError(name)
        return key.values[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, kind, value):  # noqa: N802
        assert kind == self.REG_SZ
        key.values[name] = value

    def DeleteValue(self, key, name):  # noqa: N802
        if name not in key.values:
            raise FileNotFoundError(name)
        del key.values[name]


@pytest.mark.parametrize("values", [None, {}, {"OneDrive": "C:\\OneDrive.exe /background"}])
def test_the_run_value_is_set_read_and_deleted_others_left_alone(values):
    reg = FakeWinreg(values)
    edge = login.Registry(reg)
    item = login.item_for(
        "win32", {}, "C:\\Users\\Zoë", ["C:\\Program Files\\MusiKata\\MusiKata.exe", FLAG]
    )
    assert item is not None and not login.registered(item, edge)
    assert login.set_on(True, item, edge) and login.registered(item, edge)
    assert reg.values["MusiKata"] == item.content
    assert login.refresh(item, edge)
    assert login.set_on(False, item, edge) and not login.registered(item, edge)
    assert "MusiKata" not in reg.values and ("open", reg.KEY_SET_VALUE) in reg.calls
    assert login.unregister(item, edge)  # gone already
    assert {k: v for k, v in reg.values.items()} == (values or {})


def test_a_registry_that_refuses_says_so_and_reads_off(caplog):
    edge = login.Registry(FakeWinreg({}, broken=True))
    item = Item(REGISTRY, "MusiKata", "x")
    assert not login.registered(item, edge) and "couldn't read" in caplog.text
    assert not login.register(item, edge) and not login.unregister(item, edge)


def test_the_systems_edge_is_files_but_for_the_run_key():
    assert isinstance(login.edge_for(Item(FILE, "/x", "")), login.Files)
    if os.name != "nt":
        with pytest.raises(ModuleNotFoundError):
            login.edge_for(Item(REGISTRY, "MusiKata", ""))
