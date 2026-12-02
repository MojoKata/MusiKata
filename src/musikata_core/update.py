"""Checking for, fetching and checking a release (R1.9, A6.3, R16.1).

- **The check** (`check`): GitHub is asked for MusiKata's latest release
  (`/repos/MojoKata/MusiKata/releases/latest`) and sent nothing else (R16.1), through the one client
  (online.http) with MusiKata's name (A7.2). It isn't a lookup of R16.2: Allow online lookups
  doesn't gate it, and the lookups' gate never lets GitHub through; it runs only when the user asks
  (⋮ › Check for updates…) or once a week with Check for updates weekly on (R13.10, off until
  turned on), which are its own asking. Its answer is never cached: a check asks again.
- **The release** (`parse_release`): GitHub's JSON in the shapes it comes in; its version read as
  PEP 440 orders versions (`version_key`), a `.devN` build older than its release; a draft or a
  prerelease, by GitHub's flags or by its version, is never offered (`newer`).
- **This computer's file** (`build_for`): the AppImage on Linux, the installer on Windows, the
  `.dmg` of this Mac's chip on macOS (scripts/publish.sh's `builds`), with the `.sha256` beside it
  and, for the AppImage, its OpenPGP signature (`.asc`).
- **The download** (`fetch`): streamed into a file beside where it goes, with its progress and
  Cancel, hashed as it comes; then checked against its `.sha256` (`sha256_in`) and, on Linux, its
  signature checked by the system's `gpgv` against MusiKata's release key carried in the build
  (`signature_problem`, build-and-release.md, "Signing"). Without gpgv or without the key, the
  update stops and says why: nothing that wasn't checked is installed (`ready`).
- **After Update** (`replace_appimage`, `then`): the AppImage's new file is made executable and
  renamed over the old one atomically, and started once MusiKata has closed; the Windows installer
  runs and the `.dmg` opens, both once MusiKata has closed. What starts a process is the app's thin
  edge (`start_detached`), given in, so the tests start none.
- **The weekly check** (`due`): at start, at most once a week since GitHub last answered.
- **The release key's fingerprint** (`fingerprint`), from the public key the build carries, as gpg
  shows it, for About MusiKata (R6.6)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
import platform as platforms
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from musikata_core import MUSIKATA_REPO, __version__
from musikata_core.online import http

log = logging.getLogger(__name__)

SERVICE = "github"
HOST = http.HOSTS[SERVICE]
REPO = urllib.parse.urlsplit(MUSIKATA_REPO).path.strip("/")  # MojoKata/MusiKata
RELEASES = f"{MUSIKATA_REPO}/releases"  # the page every failure links to when no release is known
WEEK = timedelta(days=7)  # R1.9: Check for updates weekly
KEY_FILE = "musikata-release-key.asc"  # MusiKata's public release key (build-and-release.md)
SENDS = f"Asks {HOST} for MusiKata's latest release, and sends nothing else"  # R16.3's footer
# the kinds of a Failure this module adds to http's (R16.7)
NO_BUILD = "no build"  # the release has no file for this computer, or can't be installed here
UNCHECKED = "unchecked"  # the file couldn't be checked, or failed its check: never installed


def latest_request() -> http.Request:
    """The one thing the check asks GitHub: MusiKata's latest release (R16.1)."""
    return http.Request(SERVICE, f"/repos/{REPO}/releases/latest")


def asset_request(asset_id: int) -> http.Request:
    """A file of MusiKata's release, by the id GitHub gave it: its bytes (GitHub redirects to
    where they are kept)."""
    return http.Request(SERVICE, f"/repos/{REPO}/releases/assets/{int(asset_id)}", download=True)


# ---------- versions (PEP 440) ----------

_VERSION = re.compile(
    r"""v?(?P<release>\d+(?:\.\d+)*)
    (?:[-_.]?(?P<pre>a|b|c|rc|alpha|beta|pre|preview)[-_.]?(?P<pre_n>\d*))?
    (?:(?:[-_.]?(?:post|rev|r)[-_.]?(?P<post_n>\d*))|-(?P<post_implicit>\d+))?
    (?:[-_.]?dev[-_.]?(?P<dev_n>\d*))?
    (?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?""",
    re.VERBOSE | re.IGNORECASE,
)
_PRE = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}
Key = tuple[tuple[int, ...], tuple[int, int], tuple[int, int], tuple[int, int]]


def version_key(text: str) -> Key | None:
    """`text` (`0.2.0`, `v0.2.0`, `0.1.0.dev0`, `1.0rc1`) as PEP 440 orders it, or None when it
    isn't a version: its release's numbers without trailing zeros; a prerelease before its release,
    and a development release before both; a post-release after. A local part is set aside."""
    m = _VERSION.fullmatch(text.strip())
    if m is None:
        return None
    numbers = [int(n) for n in m["release"].split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    pre_n, dev_n = m["pre_n"], m["dev_n"]
    post = m["post_n"] if m["post_n"] is not None else m["post_implicit"]
    if m["pre"] is not None:
        pre = (_PRE[m["pre"].lower()], int(pre_n or 0))
    elif post is None and dev_n is not None:
        pre = (-1, 0)  # 1.0.dev0 comes before 1.0a1
    else:
        pre = (3, 0)  # the release itself: after every prerelease of it
    after = (0, int(post or 0)) if post is not None else (-1, 0)
    dev = (0, int(dev_n or 0)) if dev_n is not None else (1, 0)
    return tuple(numbers), pre, after, dev


def is_prerelease(text: str) -> bool:
    """Whether the version `text` is a prerelease or a development release (never offered)."""
    m = _VERSION.fullmatch(text.strip())
    return m is not None and (m["pre"] is not None or m["dev_n"] is not None)


# ---------- the release ----------


@dataclass(frozen=True)
class Asset:
    """A file of a release: GitHub's id for it, its name and its size in bytes (0: not said)."""

    id: int
    name: str
    size: int = 0


@dataclass(frozen=True)
class Release:
    """MusiKata's latest release as GitHub gives it: its version (its tag without the `v`), its tag,
    its notes (Markdown, as written), its page, its files, and whether it is a draft or a
    prerelease."""

    version: str
    tag: str
    notes: str = ""
    assets: tuple[Asset, ...] = ()
    draft: bool = False
    prerelease: bool = False

    @property
    def page(self) -> str:
        """The release's page on github.com, made from its tag (never a link from the answer)."""
        return f"{RELEASES}/tag/{urllib.parse.quote(self.tag, safe='')}"

    def asset(self, name: str) -> Asset | None:
        """The file named `name`, or None."""
        return next((a for a in self.assets if a.name == name), None)


def _whole(value: object) -> int | None:
    """A whole number of 1 or more, also as text; None otherwise."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    return value if isinstance(value, int) and value > 0 else None


def parse_release(body: bytes) -> Release:
    """GitHub's answer for a release, in the shapes it comes in (testing.md, "Shapes"): its tag
    (`v0.2.0` or `0.2.0`) the one field it must have; notes `null` or missing are none; a file
    without a name or a whole id is passed by, one named twice taken once; `draft` and `prerelease`
    true only when they are. http.Unreadable when it isn't a release."""
    data = http.json_of(body)
    if not isinstance(data, dict):
        raise http.Unreadable("not an object")
    tag = http.text(data, "tag_name")
    version = tag[1:] if tag[:1] in ("v", "V") else tag
    if not tag or version_key(version) is None:
        raise http.Unreadable(f"no version in its tag: {data.get('tag_name')!r}")
    notes = data.get("body")
    assets: dict[str, Asset] = {}
    for item in http.items(data, "assets"):
        name, asset_id = http.text(item, "name"), _whole(item.get("id"))
        if name and asset_id is not None and name not in assets:
            assets[name] = Asset(asset_id, name, _whole(item.get("size")) or 0)
    return Release(
        version, tag, notes.replace("\r\n", "\n") if isinstance(notes, str) else "",
        tuple(assets.values()), data.get("draft") is True, data.get("prerelease") is True,
    )  # fmt: skip


def newer(release: Release, running: str = __version__) -> bool:
    """Whether `release` is offered to this MusiKata, at version `running`: a later version that
    isn't a draft or a prerelease (by GitHub's flags or its own version)."""
    if release.draft or release.prerelease or is_prerelease(release.version):
        return False
    theirs, ours = version_key(release.version), version_key(running)
    return theirs is not None and (ours is None or theirs > ours)


@dataclass(frozen=True)
class Checked:
    """What a check found: the release offered (None: this MusiKata is up to date, or there is
    no release yet)."""

    release: Release | None = None


def check(
    client: http.Client, running: str = __version__, cancel: http.Cancel | None = None
) -> http.Result[Checked]:
    """GitHub asked for MusiKata's latest release (R1.9): the release when it is newer than
    `running`; none when it isn't, or GitHub has none (its `404`); or why it couldn't be asked, in
    R16.7's words. Never raises."""
    got = client.get(latest_request(), cancel)
    if got.failure is not None and got.failure.kind == http.NOT_FOUND:
        return http.Result(Checked())
    read = http.parsed(got, parse_release, HOST)
    if read.failure is not None:
        return http.Result(failure=read.failure)
    assert read.value is not None
    release = read.value
    return http.Result(Checked(release if newer(release, running) else None))


def due(checked: str | None, now: datetime) -> bool:
    """Whether the weekly check is due at `now`: GitHub never answered one, or last did a week or
    more ago, or at a time still to come (a clock set wrong then)."""
    if checked is None:
        return True
    try:
        when = datetime.fromisoformat(checked)
    except ValueError:
        return True
    if when.tzinfo is None:
        return True
    return not timedelta(0) <= now - when < WEEK


# ---------- this computer's file ----------

APPIMAGE, INSTALLER, DMG = "appimage", "installer", "dmg"


@dataclass(frozen=True)
class Build:
    """The file of a release this computer installs: its kind (APPIMAGE, INSTALLER or DMG), the
    file, its `.sha256`, and its signature (`.asc`, the AppImage's only); None where the release
    has none."""

    kind: str
    file: Asset
    sha256: Asset | None
    signature: Asset | None


def machine_of(machine: str) -> str:
    """A machine as the builds name it: x86_64 (`AMD64`, `amd64`, `x86_64`) or arm64 (`arm64`,
    `aarch64`); "" for any other."""
    m = machine.strip().lower()
    return {"amd64": "x86_64", "x86_64": "x86_64", "x64": "x86_64", "arm64": "arm64",
            "aarch64": "arm64"}.get(m, "")  # fmt: skip


def file_name(version: str, platform: str, machine: str) -> tuple[str, str]:
    """The kind and name of the build of `version` for `platform` (a sys.platform) and `machine`
    (platform.machine()), as scripts/publish.sh names them; ("", "") when there is none: the
    AppImage is x86_64's only, the installer every Windows's, a `.dmg` each Mac chip's."""
    arch = machine_of(machine)
    if platform.startswith("linux") and arch == "x86_64":
        return APPIMAGE, f"MusiKata-{version}-x86_64.AppImage"
    if platform == "win32":
        return INSTALLER, f"MusiKata-{version}-setup.exe"
    if platform == "darwin" and arch:
        return DMG, f"MusiKata-{version}-{arch}.dmg"
    return "", ""


def build_for(
    release: Release, platform: str = sys.platform, machine: str = platforms.machine()
) -> Build | None:
    """The release's file for this computer, with its `.sha256` and signature; None when it has
    none."""
    kind, name = file_name(release.version, platform, machine)
    found = release.asset(name) if name else None
    if found is None:
        return None
    signature = release.asset(f"{name}.asc") if kind == APPIMAGE else None
    return Build(kind, found, release.asset(f"{name}.sha256"), signature)


# ---------- checking a file ----------


def sha256_in(text: bytes, name: str) -> str | None:
    """The SHA-256 a `.sha256` gives for the file `name`, in lower case, or None: sha256sum's and
    shasum's lines (`<hash>  <name>`, `<hash> *<name>` in binary mode), a hash alone, a BOM, CRLF,
    a hash in upper case, other files' lines passed by."""
    try:
        lines = text.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return None
    alone = None
    for line in lines:
        parts = line.strip().split(maxsplit=1)
        if not parts or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            continue
        if len(parts) == 1:
            alone = alone or parts[0].lower()
        elif os.path.basename(parts[1].strip().lstrip("*")) == name:
            return parts[0].lower()
    return alone


def dearmored(armored: str) -> bytes:
    """An ASCII-armored OpenPGP key's packets (RFC 4880, 6.2), which gpgv's keyring takes; its
    checksum line, when there is one, checked. ValueError when it isn't one."""
    lines = [line.strip() for line in armored.replace("\r", "").split("\n")]
    try:
        start = lines.index("-----BEGIN PGP PUBLIC KEY BLOCK-----")
        end = lines.index("-----END PGP PUBLIC KEY BLOCK-----", start)
    except ValueError:
        raise ValueError("not an armored OpenPGP public key") from None
    body = lines[start + 1 : end]
    if "" in body:  # the headers end at the first blank line
        body = body[body.index("") + 1 :]
    checksum = next((x for x in body if x.startswith("=")), None)
    data = "".join(x for x in body if x and not x.startswith("="))
    try:
        packets = base64.b64decode(data, validate=True)
        if checksum is not None and base64.b64decode(checksum[1:], validate=True) != _crc24(
            packets
        ).to_bytes(3, "big"):
            raise ValueError("its checksum doesn't match")
    except binascii.Error as e:
        raise ValueError(f"not base64: {e}") from None
    if not packets:
        raise ValueError("an empty key")
    return packets


def _crc24(data: bytes) -> int:
    """RFC 4880's CRC-24 of `data`, the armor's checksum."""
    crc = 0xB704CE
    for byte in data:
        crc ^= byte << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1864CFB
    return crc & 0xFFFFFF


def _first_packet(packets: bytes) -> tuple[int, bytes]:
    """The first OpenPGP packet of `packets` (RFC 9580, 4.2): its tag and its body, in either
    header format; ValueError when it is cut short or of a length it can't give."""
    if not packets or not packets[0] & 0x80:
        raise ValueError("not an OpenPGP packet")
    head = packets[0]
    if head & 0x40:  # the new format: the tag in 6 bits, a length of 1, 2 or 5 octets
        tag, first = head & 0x3F, packets[1] if len(packets) > 1 else -1
        if 0 <= first < 192:
            start, size = 2, first
        elif 192 <= first < 224 and len(packets) > 2:
            start, size = 3, ((first - 192) << 8) + packets[2] + 192
        elif first == 255 and len(packets) > 5:
            start, size = 6, int.from_bytes(packets[2:6], "big")
        else:
            raise ValueError("a packet whose length can't be read")
    else:  # the old format: the tag in 4 bits, a length of 1, 2 or 4 octets
        tag, width = (head >> 2) & 0x0F, (1, 2, 4, 0)[head & 0x03]
        if not width or len(packets) < 1 + width:
            raise ValueError("a packet whose length can't be read")
        start, size = 1 + width, int.from_bytes(packets[1 : 1 + width], "big")
    body = packets[start : start + size]
    if len(body) < size:
        raise ValueError("a packet cut short")
    return tag, body


def fingerprint(armored: str) -> str:
    """The fingerprint of an armored OpenPGP public key's main key, as gpg shows it: 40 hex digits
    in groups of four (a v4 key's, RFC 9580 5.5.4.2), or 64 for a v6 key's. ValueError when it isn't
    a public key."""
    tag, body = _first_packet(dearmored(armored))
    if tag != 6 or not body:
        raise ValueError("not a public key")
    if body[0] == 4:
        digest = hashlib.sha1(b"\x99" + len(body).to_bytes(2, "big") + body).hexdigest()
    elif body[0] == 6:
        digest = hashlib.sha256(b"\x9b" + len(body).to_bytes(4, "big") + body).hexdigest()
    else:
        raise ValueError(f"a version {body[0]} key")
    groups = [digest[i : i + 4].upper() for i in range(0, len(digest), 4)]
    half = len(groups) // 2
    return " ".join(groups[:half]) + "  " + " ".join(groups[half:])


Run = Callable[[Sequence[str]], subprocess.CompletedProcess[bytes]]


def run_process(argv: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    """The thin edge that runs gpgv: its output kept, at most a minute, no console window on
    Windows."""
    return subprocess.run(list(argv), capture_output=True, timeout=60, check=False)


def signature_problem(
    path: str, signature: bytes, key: str, gpgv: str, run: Run = run_process
) -> str:
    """Why the file at `path` isn't signed by `key` (MusiKata's armored public key) with
    `signature` (its `.asc`), as `gpgv` (its path) checks it; "" when it is. gpgv gets a home and a
    keyring of its own holding the key alone, so no other key a user trusts counts."""
    try:
        packets = dearmored(key)
    except ValueError as e:
        return f"MusiKata's release key in this build can't be read ({e})"
    with tempfile.TemporaryDirectory(prefix="musikata-gpgv-") as home:
        keyring = os.path.join(home, "release-key.gpg")
        sig = os.path.join(home, "file.asc")
        with open(keyring, "wb") as f:
            f.write(packets)
        with open(sig, "wb") as f:
            f.write(signature)
        try:
            done = run([gpgv, "--homedir", home, "--status-fd", "1", "--keyring", keyring, sig,
                        path])  # fmt: skip
        except (OSError, subprocess.SubprocessError) as e:
            return f"gpgv couldn't be run ({e})"
    good = done.returncode == 0 and b"[GNUPG:] VALIDSIG " in done.stdout
    if not good:
        said = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        log.warning("gpgv refused %s: %s", path, " / ".join(said) or done.returncode)
        return "its signature isn't MusiKata's release key's"
    return ""


def packages_folder() -> str:
    """The folder MusiKata's packages are in: the one `musikata_core` is in (a build carries the
    release key there, beside them)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def release_key(packages: str | None = None) -> str | None:
    """MusiKata's public release key as this build carries it, armored: beside the packages (the
    AppImage's `usr/lib/musikata`), else the checkout's `packaging/` (development's); None when
    neither has it (a build made before the key was)."""
    packages = packages or packages_folder()
    for path in (os.path.join(packages, KEY_FILE),
                 os.path.join(os.path.dirname(packages), "packaging", KEY_FILE)):  # fmt: skip
        try:
            with open(path, encoding="ascii") as f:
                return f.read()
        except OSError, UnicodeDecodeError:
            continue
    return None


# ---------- downloading and checking ----------


@dataclass(frozen=True)
class Where:
    """Where an update goes on this computer: the AppImage's own path (`$APPIMAGE`, "" when MusiKata
    wasn't started from one), the folder a download is kept in, gpgv's path ("" without it), and
    MusiKata's release key (None without it)."""

    appimage: str = ""
    folder: str = ""
    gpgv: str = ""
    key: str | None = None


def where_of(env: Mapping[str, str], folder: str) -> Where:
    """Where an update goes as this run finds it: `$APPIMAGE`, gpgv on the PATH, the key the build
    carries; `folder` for the installer's or the `.dmg`'s download."""
    return Where(env.get("APPIMAGE", ""), folder, shutil.which("gpgv") or "", release_key())


def _failed(kind: str, message: str, detail: str = "") -> http.Result[str]:
    return http.Result(failure=http.Failure(kind, HOST, message, detail))


def ready(build: Build | None, release: Release, where: Where) -> str:
    """Why Update can't go on here before anything is downloaded ("" when it can): no file for
    this computer, no `.sha256`, and for the AppImage, MusiKata not started from one, its folder
    not writable, no signature, no gpgv or no release key. Each says what to do instead: the
    release's page has the file. It looks at the AppImage's folder: off the GUI thread."""
    if build is None:
        return (f"MusiKata {release.version} has no file for this computer: its page has what "
                "there is.")  # fmt: skip
    name = build.file.name
    if build.sha256 is None:
        return (f"MusiKata {release.version} has no SHA-256 beside {name}, so it can't be "
                "checked and isn't installed.")  # fmt: skip
    if build.kind != APPIMAGE:
        return ""
    if not where.appimage:
        return ("This MusiKata wasn't started from its AppImage, so it can't replace itself: "
                "download the new AppImage from the release's page.")  # fmt: skip
    folder = os.path.dirname(where.appimage)
    if not os.access(folder, os.W_OK):
        return (f"MusiKata can't write to {folder}, where its AppImage is, so it can't replace "
                "itself: download the new one from the release's page.")  # fmt: skip
    if build.signature is None:
        return f"{name} has no signature, so it can't be checked and isn't installed."
    if not where.gpgv:
        return ("Checking the AppImage's signature needs gpgv, which isn't installed (on Ubuntu, "
                "Mint and Debian it is the package gpgv), so nothing was installed.")  # fmt: skip
    if where.key is None:
        return ("This MusiKata carries no release key to check the AppImage's signature with, so "
                "nothing was installed: the release's page has the new AppImage.")  # fmt: skip
    return ""


def target_of(build: Build, where: Where) -> str:
    """Where the download is written: beside the AppImage, hidden, so it is renamed over it on one
    file system; the installer and the `.dmg` in `where.folder`."""
    if build.kind == APPIMAGE:
        return os.path.join(os.path.dirname(where.appimage), f".{build.file.name}.part")
    return os.path.join(where.folder, build.file.name)


class _Unwritten(Exception):
    """The download couldn't be written (a disk full): kept to say so, and its stream stopped."""


def fetch(
    client: http.Client,
    asset: Asset,
    path: str,
    progress: Callable[[int, int], None],
    cancel: http.Cancel | None = None,
) -> http.Result[str]:
    """The file `asset` downloaded into `path` (made anew), `progress` told the bytes come and the
    whole size (the asset's, 0 when not said) as each part comes: its SHA-256, or why it wasn't
    had (R16.7); what was written is removed then."""
    digest = hashlib.sha256()
    done = 0
    unwritten: list[OSError] = []
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        out = open(path, "wb")  # noqa: SIM115  (closed below, whatever the download comes to)
    except OSError as e:
        return _failed(UNCHECKED, f"The download couldn't be written to {path}.", repr(e))

    def write(part: bytes) -> None:
        nonlocal done
        try:
            out.write(part)
        except OSError as e:
            unwritten.append(e)
            raise _Unwritten(repr(e)) from None
        digest.update(part)
        done += len(part)
        progress(done, asset.size)

    try:
        got = client.download(asset_request(asset.id), write, cancel)
    finally:
        out.close()
    if unwritten or got.failure is not None:
        _remove(path)
    if unwritten:
        return _failed(UNCHECKED, f"The download couldn't be written to {path}: {unwritten[0]}.",
                       repr(unwritten[0]))  # fmt: skip
    if got.failure is not None:
        return http.Result(failure=got.failure)
    if asset.size and done != asset.size:
        _remove(path)
        return _failed(http.NO_ANSWER, f"{asset.name} came cut short. Try again later.",
                       f"{done} of {asset.size} bytes")  # fmt: skip
    return http.Result(digest.hexdigest())


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("couldn't remove %s: %s", path, e)


def download(
    client: http.Client,
    release: Release,
    build: Build,
    where: Where,
    progress: Callable[[int, int], None],
    cancel: http.Cancel | None = None,
    run: Run = run_process,
) -> http.Result[str]:
    """Update's download (R1.9), once `ready` says it can go on: the `.sha256` asked for, the file
    downloaded where `target_of` says, its SHA-256 compared, and the AppImage's signature checked by
    gpgv against the release key; the path of the file checked, or why there is none (what was
    downloaded removed then). Never raises."""
    problem = ready(build, release, where)
    if problem:
        return _failed(NO_BUILD, problem)
    assert build.sha256 is not None
    listed = client.get(asset_request(build.sha256.id), cancel)
    if listed.failure is not None:
        return http.Result(failure=listed.failure)
    assert listed.value is not None
    want = sha256_in(listed.value, build.file.name)
    if want is None:
        return _failed(UNCHECKED, f"{build.sha256.name} holds no SHA-256 for {build.file.name}, so "
                       "it can't be checked and isn't installed.")  # fmt: skip
    path = target_of(build, where)
    got = fetch(client, build.file, path, progress, cancel)
    if got.failure is not None:
        return got
    if got.value != want:
        _remove(path)
        log.warning("%s's SHA-256 is %s, its .sha256 says %s", build.file.name, got.value, want)
        return _failed(UNCHECKED, "The download doesn't match its SHA-256, so it wasn't "
                       "installed. Try again, or get it from the release's page.")  # fmt: skip
    if build.kind == APPIMAGE:
        assert build.signature is not None and where.key is not None
        signed = client.get(asset_request(build.signature.id), cancel)
        if signed.failure is not None:
            _remove(path)
            return http.Result(failure=signed.failure)
        assert signed.value is not None
        problem = signature_problem(path, signed.value, where.key, where.gpgv, run)
        if problem:
            _remove(path)
            return _failed(UNCHECKED, f"The download wasn't installed: {problem}. Get it from the "
                           "release's page.")  # fmt: skip
    return http.Result(path)


# ---------- after Update ----------


def replace_appimage(new: str, appimage: str) -> str:
    """The AppImage at `appimage` replaced by the checked file `new` beside it: made executable as
    the old one was (and for its owner at least), then renamed over it in one step, so the path the
    app menu starts is never half written (A6.3). Why it couldn't be, or ""; `new` removed then."""
    try:
        mode = stat.S_IMODE(os.stat(appimage).st_mode)
    except OSError:
        mode = 0o755
    try:
        os.chmod(new, mode | stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
        os.replace(new, appimage)
    except OSError as e:
        _remove(new)
        return f"The new AppImage couldn't replace {appimage}: {e}"
    return ""


def then(kind: str, path: str, appimage: str, platform: str = sys.platform) -> list[str]:
    """What is started once MusiKata has closed, after Update (R1.9): the AppImage, now the new one;
    the installer; the `.dmg`, opened by the system."""
    if kind == APPIMAGE:
        return [appimage]
    if kind == DMG and platform == "darwin":
        return ["open", path]
    return [path]


def start_detached(argv: Sequence[str], platform: str = sys.platform) -> None:
    """The thin edge that starts what `then` says, apart from MusiKata, which is closing: in a
    session of its own on Linux and macOS, detached on Windows."""
    if platform == "win32":  # pragma: no cover  (Windows only; tier 3 shows the installer)
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen(list(argv), creationflags=flags, close_fds=True)
        return
    subprocess.Popen(list(argv), start_new_session=True, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)  # fmt: skip


def tidy(folder: str) -> None:
    """The installers and `.dmg`s an earlier Update left in `folder` removed, at start; one still
    in use (an installer running) is left for the next start."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.startswith("MusiKata-"):
            _remove(os.path.join(folder, name))
