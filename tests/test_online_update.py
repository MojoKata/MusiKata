"""Checking for, fetching and checking a release (src/musikata_core/update.py; R1.9, R16.1, A6.3):
GitHub asked for MusiKata's latest release and nothing else, its answer read in its shapes, the
version compared as PEP 440 orders versions, this computer's file chosen, downloaded with its
progress and Cancel, its SHA-256 compared, the AppImage's signature checked by gpgv against the
release key, and what Update does after: the AppImage replaced, the installer or the `.dmg` started.

The recorded answers (tests/data/online/github/) are GitHub's own, recorded on 2026-11-29 at 04:42
UTC (Nov 28, 10:42 PM in Chicago) from api.github.com with MusiKata's User-Agent: `latest-404.json`,
MusiKata's `releases/latest`, which answers 404 as MusiKata has no release yet; and
`latest-cryptomator.json`, Cryptomator's latest release (1.19.7), chosen because its files are
shaped as MusiKata's are: an x86_64 AppImage with its OpenPGP `.asc`, a `.dmg` for each Mac chip and
a Windows installer, beside others, with Markdown notes holding headings, a code fence, links and
GitHub's alert syntax. MusiKata's own shapes are varied from it (`fakes.varied`): its file names,
a newer and an older version, a draft, a prerelease, a `.sha256` or `.asc` missing.

The signature tests make a throwaway key with gpg in the test (never a committed key) and check
with the system's real gpgv, as Update does; tier 1's container has both (gnupg).

Why: Update installs a program. One installed unchecked, one of another release, a prerelease
offered to everyone, or a check that sends more than R16.1 says would break R1.9's and R16.1's
promises; one that half writes the AppImage would leave nothing to start."""

import base64
import hashlib
import json
import os
import shutil
import stat
import subprocess

import pytest
from fakes import FakeClock, FakeSleep, Recorded, recorded, varied
from hypothesis import given, settings
from hypothesis import strategies as st

from musikata_core import MUSIKATA_REPO, __version__, update
from musikata_core.online import http

LATEST = "api.github.com/repos/MojoKata/MusiKata/releases/latest"
V = "0.2.0"
BUILDS = (f"MusiKata-{V}-x86_64.AppImage", f"MusiKata-{V}-setup.exe", f"MusiKata-{V}-arm64.dmg",
          f"MusiKata-{V}-x86_64.dmg")  # fmt: skip
FILES = (*BUILDS, *(f"{b}.sha256" for b in BUILDS), f"{BUILDS[0]}.asc")  # publish.sh's


def musikata(value, version=V, files=FILES):
    """Cryptomator's recorded release made MusiKata's: its tag, and its first files renamed as
    MusiKata's builds are (their ids and sizes kept), the rest left out."""
    value["tag_name"] = f"v{version}"
    value["name"] = f"MusiKata {version}"
    named = [f.replace(V, version) for f in files]
    value["assets"] = [dict(a, name=n) for a, n in zip(value["assets"], named, strict=False)]


def release_answer(version=V, files=FILES, more=lambda v: None):
    def change(value):
        musikata(value, version, files)
        more(value)

    return varied("github/latest-cryptomator", change)


def client(*routes, stream=None, clock=None):
    clock = clock or FakeClock()
    net = Recorded(*routes)
    c = http.Client(lambda s: s == "github", net, clock=clock, sleep=FakeSleep(clock),
                    stream=stream or Stream({}))  # fmt: skip
    return c, net


class Stream:
    """The network's downloads, played back: each URL holding a key's text gets its bytes, given
    to the writer seven at a time (an Answer is answered as it is); `cancel_after` sets the
    download's own Cancel after that many parts."""

    def __init__(self, files, cancel_after=None, cancel=None):
        self.files, self.calls = files, []
        self.cancel_after, self.cancel = cancel_after, cancel

    def __call__(self, url, headers, timeout, write):
        self.calls.append((url, dict(headers)))
        for text, body in self.files.items():
            if text in url:
                if isinstance(body, http.Answer):
                    return body
                for n, at in enumerate(range(0, len(body), 7)):
                    if self.cancel_after is not None and n == self.cancel_after:
                        self.cancel.set()
                    write(body[at : at + 7])
                return http.Answer(200)
        raise OSError(f"no download for {url}")


def asset_of(release, name):
    return release.asset(name)


def parsed(answer=None):
    return update.parse_release((answer or release_answer()).body)


# ---------- what is sent (R16.1, A7.2) ----------


def test_the_check_asks_github_for_musikatas_latest_release_and_nothing_else():
    """R16.1's GitHub row: the request names MusiKata's repository and nothing about the user; it
    carries MusiKata's name (A7.2) and goes to api.github.com over HTTPS."""
    c, net = client((LATEST, http.Answer(404, recorded("github/latest-404").body)))
    assert update.check(c).ok
    ((url, headers),) = net.calls
    assert url == f"https://{LATEST}"
    named = f"MusiKata/{__version__} ( https://github.com/MojoKata/MusiKata )"
    assert headers == {"User-Agent": named, "Accept": "application/json"}
    asset = update.asset_request(764092355)
    assert asset.url == "https://api.github.com/repos/MojoKata/MusiKata/releases/assets/764092355"
    assert asset.headers["Accept"] == "application/octet-stream"
    assert update.REPO == "MojoKata/MusiKata" and MUSIKATA_REPO.endswith(update.REPO)


def test_the_check_isnt_a_lookup_so_the_lookups_gate_never_lets_github_through():
    """R16.2 is the lookups' gate: GitHub is asked only by the check's own client, whatever Allow
    online lookups says; the lookups' gate refuses it even with lookups on."""
    from musikata_core.settings import Online

    gate = http.Gate(Online(allowed=True))
    assert not gate("github")
    net = Recorded(("", http.Answer(200, b"{}")))
    got = update.check(http.Client(gate, net))
    assert got.failure.kind == http.OFF and net.calls == []


# ---------- the check and the release's shapes ----------


def test_musikatas_404_while_it_has_no_release_is_up_to_date():
    c, _ = client((LATEST, recorded("github/latest-404", 404)))
    got = update.check(c)
    assert got.ok and got.value.release is None


def test_a_newer_release_is_offered_with_its_notes_and_files():
    c, _ = client((LATEST, release_answer()))
    got = update.check(c, running="0.1.0")
    release = got.value.release
    assert release.version == V and release.tag == "v0.2.0"
    assert release.page == "https://github.com/MojoKata/MusiKata/releases/tag/v0.2.0"
    assert "### Security Fixes" in release.notes and "\r" not in release.notes
    assert [a.name for a in release.assets] == list(FILES)
    assert release.asset(BUILDS[0]).id == 764092355 and release.asset(BUILDS[0]).size == 58137096


@pytest.mark.parametrize(
    "version, running, offered",
    [
        ("0.1.0", "0.1.0.dev0", True),  # a development build is older than its release
        ("0.1.0", "0.1.0", False),
        ("0.1.0", "0.2.0", False),  # an older release
        ("0.1.1", "0.1.0", True),
        ("0.2.0", "0.10.0", False),  # numbers, not text
        ("1.0", "1.0.0", False),  # trailing zeros
        ("0.1.0.post1", "0.1.0", True),
        ("0.2.0", "not a version", True),
    ],
)
def test_a_release_is_offered_only_when_its_version_is_later(version, running, offered):
    c, _ = client((LATEST, release_answer(version)))
    assert (update.check(c, running=running).value.release is not None) is offered


@pytest.mark.parametrize(
    "change",
    [
        lambda v: v.update(draft=True),
        lambda v: v.update(prerelease=True),
        lambda v: v.update(tag_name="v0.2.0rc1"),
        lambda v: v.update(tag_name="v0.2.0b2"),
        lambda v: v.update(tag_name="v0.2.0.dev3"),
    ],
    ids=["draft", "prerelease", "rc", "beta", "dev"],
)
def test_a_draft_or_a_prerelease_is_never_offered(change):
    c, _ = client((LATEST, release_answer(more=change)))
    assert update.check(c, running="0.1.0").value.release is None


def test_the_releases_fields_are_read_in_the_shapes_they_take():
    """testing.md's Shapes: a tag without its `v` (Cryptomator's), notes null, missing or with
    CRLF; files without a name or a whole id passed by, an id as text, one named twice once, a
    size missing; assets not a list."""
    plain = update.parse_release(recorded("github/latest-cryptomator").body)
    assert plain.version == plain.tag == "1.19.7" and len(plain.assets) == 19

    def shapes(value):
        value["body"] = None
        assets = value["assets"]
        assets[1]["id"] = "764118418"
        assets[2]["name"] = None
        assets[3]["id"] = True
        assets[4]["name"] = assets[0]["name"]
        del assets[5]["size"]
        assets.append("not a file")

    got = parsed(release_answer(more=shapes))
    assert got.notes == ""
    names = [a.name for a in got.assets]
    assert names.count(BUILDS[0]) == 1 and FILES[2] not in names and FILES[3] not in names
    assert got.asset(FILES[1]).id == 764118418 and got.asset(FILES[5]).size == 0
    crlf = parsed(release_answer(more=lambda v: v.update(body="a\r\nb", assets={})))
    assert crlf.notes == "a\nb" and crlf.assets == ()
    gone = parsed(release_answer(more=lambda v: v.pop("body")))
    assert gone.notes == ""


@pytest.mark.parametrize(
    "body",
    [b"[]", b'{"tag_name": null}', b'{"tag_name": "latest"}', b"not json", b'{"message": "x"}'],
)
def test_an_answer_that_isnt_a_release_is_broken(body):
    c, _ = client((LATEST, http.Answer(200, body)))
    got = update.check(c)
    assert got.failure.kind == http.BROKEN


def test_a_check_that_fails_says_so_in_r16_7s_words():
    """No network, GitHub not answering, its limit for this network used up (its 403 with
    X-RateLimit-Remaining: 0, varied from its 404's body), and a refusal."""
    limit = varied("github/latest-404", lambda v: v.update(
        message="API rate limit exceeded for 192.0.2.1.", status="403"), 403)  # fmt: skip
    limited = http.Answer(403, limit.body, {"x-ratelimit-remaining": "0",
                                            "x-ratelimit-reset": "1795935106"})  # fmt: skip
    for answer, kind in (
        (OSError("no route"), http.OFFLINE),
        (http.Answer(502, b""), http.NO_ANSWER),
        (limited, http.LIMITED),
        (http.Answer(429, b"", {"x-ratelimit-remaining": "0"}), http.LIMITED),
        (http.Answer(451, b""), http.REFUSED),
    ):
        c, net = client((LATEST, answer))
        got = update.check(c)
        assert got.failure.kind == kind
        assert len(net.calls) == 1  # a limit used up isn't asked again
    assert "limiting how often" in http.Failure(http.LIMITED, update.HOST).text


def test_a_cancelled_check_is_cancelled():
    cancel = http.Cancel()
    cancel.set()
    c, net = client((LATEST, release_answer()))
    assert update.check(c, cancel=cancel).failure.kind == http.CANCELLED and net.calls == []


# ---------- versions (PEP 440) ----------

ORDERED = ["0.1.0.dev0", "0.1.0a1", "0.1.0b1", "0.1.0rc1", "0.1.0", "0.1.0.post1", "0.1.1.dev1",
           "0.1.1", "0.2.0", "0.10.0", "1.0.0"]  # fmt: skip


def test_versions_are_ordered_as_pep_440_orders_them():
    keys = [update.version_key(v) for v in ORDERED]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert update.version_key("v1.0") == update.version_key("1.0.0") == update.version_key("1")
    assert update.version_key("1.0.0+local.7") == update.version_key("1.0.0")
    assert update.version_key("1.0.0-1") == update.version_key("1.0.0.post1")
    assert update.version_key(" 1.0RC1 ") == update.version_key("1.0rc1")
    for nonsense in ("", "latest", "v", "1..0", "1.0-beta-x", "one"):
        assert update.version_key(nonsense) is None
    assert update.is_prerelease("1.0rc1") and update.is_prerelease("0.1.0.dev0")
    assert not update.is_prerelease("1.0.post2") and not update.is_prerelease("1.0")


@settings(derandomize=True, max_examples=50, deadline=None)
@given(st.permutations(ORDERED))
def test_any_order_of_versions_sorts_back_to_pep_440s(versions):
    assert sorted(versions, key=update.version_key) == ORDERED


@settings(derandomize=True, max_examples=50, deadline=None)
@given(st.text(max_size=30))
def test_any_text_is_a_version_or_none_and_never_fails(text):
    key = update.version_key(text)
    assert key is None or isinstance(key[0], tuple)


# ---------- the weekly check ----------


def test_the_weekly_check_is_due_a_week_after_github_last_answered():
    now = FakeClock().now()
    assert update.due(None, now)
    assert not update.due("2026-11-19T12:00:01Z", now)  # 6 days 23:59:59 ago
    assert update.due("2026-11-18T12:00:00Z", now)
    assert update.due("2026-12-25T12:00:00Z", now)  # a clock set wrong: not for weeks
    assert update.due("2026-11-24T12:00:00", now) and update.due("yesterday", now)
    assert not update.due("2026-11-25T06:00:00-06:00", now)  # in another zone: now


# ---------- this computer's file ----------


@pytest.mark.parametrize(
    "platform, machine, kind, name",
    [
        ("linux", "x86_64", update.APPIMAGE, BUILDS[0]),
        ("linux", "aarch64", "", ""),
        ("win32", "AMD64", update.INSTALLER, BUILDS[1]),
        ("win32", "ARM64", update.INSTALLER, BUILDS[1]),
        ("darwin", "arm64", update.DMG, BUILDS[2]),
        ("darwin", "x86_64", update.DMG, BUILDS[3]),
        ("freebsd14", "amd64", "", ""),
    ],
)
def test_each_computer_takes_its_own_build(platform, machine, kind, name):
    """scripts/publish.sh's `builds`: the AppImage, the installer, a .dmg for each Mac chip."""
    assert update.file_name(V, platform, machine) == (kind, name)
    build = update.build_for(parsed(), platform, machine)
    if not name:
        assert build is None
        return
    assert build.kind == kind and build.file.name == name and build.sha256.name == f"{name}.sha256"
    assert (build.signature is not None) is (kind == update.APPIMAGE)


def test_a_release_without_this_computers_file_or_its_checks_has_none_of_them():
    bare = parsed(release_answer(files=(BUILDS[0], BUILDS[1])))
    build = update.build_for(bare, "linux", "x86_64")
    assert build.sha256 is None and build.signature is None
    assert update.build_for(bare, "darwin", "arm64") is None


# ---------- the .sha256 and the key: their shapes ----------

HASH = "7f0367d8b83fcda665016e1a907683a9037e61589f2493c4206ea850d55fef4e"


@pytest.mark.parametrize(
    "text, found",
    [
        (f"{HASH}  {BUILDS[0]}\n", HASH),  # sha256sum's
        (f"{HASH} *{BUILDS[0]}\n", HASH),  # in binary mode
        (f"{HASH.upper()}  {BUILDS[0]}\r\n", HASH),
        (f"\ufeff{HASH}  build/release/{BUILDS[0]}", HASH),  # a BOM, a folder
        (f"{HASH}\n", HASH),  # a hash alone
        (f"{'0' * 64}  other.exe\n{HASH}  {BUILDS[0]}\n", HASH),
        (f"{'0' * 64}  other.exe\n", None),
        (f"{HASH[:-1]}  {BUILDS[0]}\n", None),
        ("", None),
        (b"\xff\xfe\x00", None),
    ],
)
def test_a_sha256_file_gives_the_files_hash_in_the_shapes_tools_write(text, found):
    data = text if isinstance(text, bytes) else text.encode()
    assert update.sha256_in(data, BUILDS[0]) == found


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    """Two throwaway OpenPGP keys made by gpg for these tests (the release key's stand-in and
    another), each with what signs with it; gpg's agent stopped after."""
    gpg = shutil.which("gpg")
    assert gpg, "the signature tests need gpg (tier 1's container has gnupg)"
    made = {}
    homes = []
    for name in ("release", "other"):
        home = tmp_path_factory.mktemp(f"gnupg-{name}")
        os.chmod(home, 0o700)
        homes.append(home)
        env = {**os.environ, "GNUPGHOME": str(home)}
        run = [gpg, "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", ""]
        subprocess.run([*run, "--quick-gen-key", f"MusiKata test {name} <test@example.invalid>",
                        "ed25519", "sign", "never"], env=env, check=True)  # fmt: skip
        armored = subprocess.run([gpg, "--batch", "--armor", "--export"], env=env, check=True,
                                 capture_output=True).stdout.decode()  # fmt: skip

        def sign(path, run=run, env=env):
            return subprocess.run([*run, "--armor", "--detach-sign", "-o", "-", str(path)],
                                  env=env, check=True, capture_output=True).stdout  # fmt: skip

        made[name] = (armored, sign)
    yield made
    for home in homes:
        subprocess.run(["gpgconf", "--kill", "all"], env={**os.environ, "GNUPGHOME": str(home)},
                       check=False)  # fmt: skip


GPGV = shutil.which("gpgv") or "gpgv"


def test_an_armored_key_is_read_as_its_packets_and_a_broken_one_isnt(keys):
    armored, _sign = keys["release"]
    packets = update.dearmored(armored)
    assert packets[0] & 0x80  # an OpenPGP packet's tag
    with_headers = armored.replace("-----\n\n", "-----\nComment: a comment\n\n", 1)
    assert update.dearmored(with_headers.replace("\n", "\r\n")) == packets
    lines = armored.strip().splitlines()
    crc = next(x for x in lines if x.startswith("="))
    assert update.dearmored(armored.replace(crc + "\n", "")) == packets  # no checksum line
    wrong = base64.b64encode(b"\x00\x00\x00").decode()
    begin, end = "-----BEGIN PGP PUBLIC KEY BLOCK-----", "-----END PGP PUBLIC KEY BLOCK-----"
    for broken in (armored.replace(crc, "=" + wrong), "not a key", armored.replace("-----END", "x"),
                   f"{begin}\n\n!!!\n{end}", f"{begin}\n\n{end}"):  # fmt: skip
        with pytest.raises(ValueError):
            update.dearmored(broken)


def test_a_keys_fingerprint_is_the_one_gpg_shows_for_it(keys):
    """About MusiKata's release key fingerprint (R6.6), read from the key the build carries."""
    for armored, _sign in keys.values():
        shown = subprocess.run(["gpg", "--batch", "--with-colons", "--import-options", "show-only",
                                "--import"], input=armored.encode(), capture_output=True,
                               check=True).stdout.decode()  # fmt: skip
        fpr = next(r.split(":")[9] for r in shown.splitlines() if r.startswith("fpr:"))
        got = update.fingerprint(armored)
        assert got.replace(" ", "") == fpr and len(got.split()) == 10 and "  " in got


def _armored(packets):
    body = base64.b64encode(packets).decode()
    return f"-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n{body}\n-----END PGP PUBLIC KEY BLOCK-----\n"


def test_a_fingerprint_is_read_from_either_header_and_a_v6_key_and_nothing_else():
    v4 = bytes([4]) + b"key material" * 30  # 361 octets: a two-octet length in the new format
    want = hashlib.sha1(b"\x99" + len(v4).to_bytes(2, "big") + v4).hexdigest().upper()
    for head in (bytes([0xC6, 192 + ((len(v4) - 192) >> 8), (len(v4) - 192) & 0xFF]),
                 bytes([0xC6, 255]) + len(v4).to_bytes(4, "big"),
                 bytes([0x99]) + len(v4).to_bytes(2, "big"),  # the old format, two octets
                 bytes([0x9A]) + len(v4).to_bytes(4, "big")):  # fmt: skip
        assert update.fingerprint(_armored(head + v4)).replace(" ", "") == want
    small = bytes([4]) + b"short"
    assert update.fingerprint(_armored(bytes([0x98, len(small)]) + small)).replace(" ", "") == (
        hashlib.sha1(b"\x99" + len(small).to_bytes(2, "big") + small).hexdigest().upper()
    )
    v6 = bytes([6]) + b"key"
    got = update.fingerprint(_armored(bytes([0xC6, len(v6)]) + v6))
    assert (
        got.replace(" ", "")
        == hashlib.sha256(b"\x9b" + (4).to_bytes(4, "big") + v6).hexdigest().upper()
    )
    assert len(got.split()) == 16
    for broken in (bytes([0xC6, len(small)]) + bytes([5]) + small[1:],  # a version 5 key
                   bytes([0xC2, 3]) + b"sig",  # a signature, not a key
                   bytes([0xC6, 10]) + b"cut",  # cut short
                   bytes([0xC6, 230]) + b"x",  # a partial length
                   bytes([0x9B]) + b"x",  # the old format's indeterminate length
                   bytes([0x9A, 0]),  # its length cut short
                   bytes([0xC6, 0]),  # an empty key
                   b"\x00 not a packet"):  # fmt: skip
        with pytest.raises(ValueError):
            update.fingerprint(_armored(broken))


def test_gpgv_takes_the_release_keys_signature_and_nothing_else(keys, tmp_path):
    """build-and-release.md's Signing: the AppImage's .asc checked by the system's gpgv against
    the key the build carries, alone in a keyring of its own."""
    armored, sign = keys["release"]
    other, sign_other = keys["other"]
    path = tmp_path / BUILDS[0]
    path.write_bytes(b"\x7fELF an AppImage")
    good = sign(path)
    assert update.signature_problem(str(path), good, armored, GPGV) == ""
    assert "isn't MusiKata's" in update.signature_problem(
        str(path), sign_other(path), armored, GPGV
    )
    assert "isn't MusiKata's" in update.signature_problem(str(path), good, other, GPGV)
    assert "isn't MusiKata's" in update.signature_problem(str(path), b"junk", armored, GPGV)
    path.write_bytes(b"\x7fELF another AppImage")
    assert "isn't MusiKata's" in update.signature_problem(str(path), good, armored, GPGV)
    assert "can't be read" in update.signature_problem(str(path), good, "not a key", GPGV)
    missing = update.signature_problem(str(path), good, armored, str(tmp_path / "no-gpgv"))
    assert "gpgv couldn't be run" in missing


def test_the_release_key_is_found_beside_the_packages_or_in_the_checkouts_packaging(tmp_path):
    packages = tmp_path / "usr" / "lib" / "musikata"
    packages.mkdir(parents=True)
    assert update.release_key(str(packages)) is None
    (tmp_path / "usr" / "lib" / "packaging").mkdir()
    (tmp_path / "usr" / "lib" / "packaging" / update.KEY_FILE).write_text("checkout's")
    assert update.release_key(str(packages)) == "checkout's"
    (packages / update.KEY_FILE).write_text("build's")
    assert update.release_key(str(packages)) == "build's"
    assert update.packages_folder() == os.path.dirname(os.path.dirname(update.__file__))


def test_where_an_update_goes_is_the_appimages_path_gpgv_and_the_key(monkeypatch):
    monkeypatch.setattr(update, "release_key", lambda: "key")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    got = update.where_of({"APPIMAGE": "/home/ana/Apps/MusiKata.AppImage"}, "/cache/updates")
    assert got == update.Where("/home/ana/Apps/MusiKata.AppImage", "/cache/updates",
                               "/usr/bin/gpgv", "key")  # fmt: skip
    assert update.where_of({}, "f").appimage == ""


# ---------- Update: before anything is downloaded ----------


def appimage_here(tmp_path, keys=None):
    apps = tmp_path / "Apps"
    apps.mkdir(exist_ok=True)
    old = apps / "MusiKata.AppImage"
    old.write_bytes(b"the old AppImage")
    old.chmod(0o750)
    key = keys["release"][0] if keys else "key"
    return update.Where(str(old), str(tmp_path / "cache"), GPGV, key)


def test_update_stops_before_downloading_where_it_cant_install_and_says_why(tmp_path):
    """R1.9's owner's decision: without gpgv, or without the key in this build, Update stops and
    says why; so it does without a file for this computer, its .sha256 or its signature, or an
    AppImage it can replace."""
    release = parsed()
    where = appimage_here(tmp_path)
    build = update.build_for(release, "linux", "x86_64")
    assert update.ready(build, release, where) == ""
    cases = {
        "no file for this computer": (None, where),
        "no SHA-256": (update.Build(build.kind, build.file, None, build.signature), where),
        "wasn't started from its AppImage": (build, update.Where("", where.folder, GPGV, "k")),
        "has no signature": (update.Build(build.kind, build.file, build.sha256, None), where),
        "needs gpgv": (build, update.Where(where.appimage, where.folder, "", "k")),
        "carries no release key": (build, update.Where(where.appimage, where.folder, GPGV, None)),
    }
    for said, (b, w) in cases.items():
        assert said in update.ready(b, release, w), said
    os.chmod(os.path.dirname(where.appimage), 0o500)
    try:
        if not os.access(os.path.dirname(where.appimage), os.W_OK):  # never as root
            assert "can't write to" in update.ready(build, release, where)
    finally:
        os.chmod(os.path.dirname(where.appimage), 0o700)
    windows = update.build_for(release, "win32", "AMD64")
    assert update.ready(windows, release, update.Where("", str(tmp_path), "", None)) == ""
    c, net = client()
    got = update.download(c, release, build, update.Where("", "", GPGV, "k"), lambda d, t: None)
    assert got.failure.kind == update.NO_BUILD and net.calls == []


# ---------- Update: the download and its checks ----------


def build_of(tmp_path, platform, machine, content=b"the new build " * 9, sha_text=None, keys=None,
             signature=None):  # fmt: skip
    release = parsed()
    build = update.build_for(release, platform, machine)
    sha = (
        sha_text
        if sha_text is not None
        else f"{hashlib.sha256(content).hexdigest()}  {build.file.name}\n"
    )
    routes = [(f"assets/{build.sha256.id}", http.Answer(200, sha.encode()))]
    if build.signature is not None and signature is not None:
        routes.append((f"assets/{build.signature.id}", http.Answer(200, signature)))
    files = {f"assets/{build.file.id}": content}
    release, build = sized(release, build, len(content))
    return release, build, routes, files


def sized(release, build, n):
    """The release with its build's size said as `n` bytes (the download's own)."""
    file = update.Asset(build.file.id, build.file.name, n)
    assets = tuple(file if a.id == file.id else a for a in release.assets)
    return update.Release(release.version, release.tag, release.notes, assets), update.Build(
        build.kind, file, build.sha256, build.signature
    )


def test_the_installer_is_downloaded_with_its_progress_and_checked_by_its_sha256(tmp_path):
    content = b"the new installer " * 20
    release, build, routes, files = build_of(tmp_path, "win32", "AMD64", content)
    stream = Stream(files)
    c, net = client(*routes, stream=stream)
    seen = []
    where = update.Where("", str(tmp_path / "cache"), "", None)
    got = update.download(c, release, build, where, lambda d, t: seen.append((d, t)))
    assert got.value == str(tmp_path / "cache" / BUILDS[1])
    assert (tmp_path / "cache" / BUILDS[1]).read_bytes() == content
    assert seen[0] == (7, len(content)) and seen[-1] == (len(content), len(content))
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)
    urls = net.urls + [u for u, _ in stream.calls]
    assert all(u.startswith("https://api.github.com/repos/MojoKata/MusiKata/releases/assets/")
               for u in urls)  # fmt: skip
    assert stream.calls[0][1]["Accept"] == "application/octet-stream"


def test_a_download_that_doesnt_match_its_sha256_is_removed_and_never_installed(tmp_path):
    release, build, routes, files = build_of(
        tmp_path, "darwin", "arm64", sha_text=f"{HASH}  {BUILDS[2]}"
    )
    c, _ = client(*routes, stream=Stream(files))
    where = update.Where("", str(tmp_path), "", None)
    got = update.download(c, release, build, where, lambda d, t: None)
    assert got.failure.kind == update.UNCHECKED and "doesn't match its SHA-256" in got.failure.text
    assert not (tmp_path / BUILDS[2]).exists()
    release, build, routes, files = build_of(tmp_path, "darwin", "arm64", sha_text="no hash here")
    c, net = client(*routes, stream=Stream(files))
    got = update.download(c, release, build, where, lambda d, t: None)
    assert "holds no SHA-256" in got.failure.text and not (tmp_path / BUILDS[2]).exists()


def test_a_download_that_fails_partway_or_comes_short_is_removed(tmp_path):
    content = b"x" * 70
    release, build, routes, files = build_of(tmp_path, "darwin", "x86_64", content)
    where = update.Where("", str(tmp_path), "", None)
    c, _ = client(*routes, stream=Stream({f"assets/{build.file.id}": http.Answer(503, b"")}))
    got = update.download(c, release, build, where, lambda d, t: None)
    assert got.failure.kind == http.NO_ANSWER and not (tmp_path / BUILDS[3]).exists()
    longer, build = sized(release, build, 100)
    c, _ = client(*routes, stream=Stream(files))
    got = update.download(c, longer, build, where, lambda d, t: None)
    assert "cut short" in got.failure.text and not (tmp_path / BUILDS[3]).exists()
    c, _ = client((f"assets/{build.sha256.id}", OSError("down")), stream=Stream(files))
    assert update.download(c, release, build, where, lambda d, t: None).failure.kind == http.OFFLINE


def test_a_cancel_stops_the_download_between_two_parts_and_removes_it(tmp_path):
    release, build, routes, files = build_of(tmp_path, "darwin", "arm64", b"y" * 70)
    cancel = http.Cancel()
    stream = Stream(files, cancel_after=3, cancel=cancel)
    c, _ = client(*routes, stream=stream)
    seen = []
    where = update.Where("", str(tmp_path), "", None)
    got = update.download(c, release, build, where, lambda d, t: seen.append(d), cancel)
    assert got.failure.kind == http.CANCELLED and not (tmp_path / BUILDS[2]).exists()
    assert seen and seen[-1] <= 21


def test_a_download_that_cant_be_written_says_where_and_why(tmp_path):
    release, build, routes, files = build_of(tmp_path, "darwin", "arm64")
    blocked = tmp_path / "file"
    blocked.write_text("a file where the folder would be")
    c, _ = client(*routes, stream=Stream(files))
    where = update.Where("", str(blocked / "updates"), "", None)
    got = update.download(c, release, build, where, lambda d, t: None)
    assert got.failure.kind == update.UNCHECKED and "couldn't be written" in got.failure.text


def test_a_disk_full_while_writing_stops_the_download_and_says_so(tmp_path, monkeypatch):
    release, build, routes, files = build_of(tmp_path, "darwin", "arm64")
    c, _ = client(*routes, stream=Stream(files))
    real_open = open

    class Full:
        def __init__(self, f):
            self.f = f

        def write(self, part):
            raise OSError(28, "No space left on device")

        def close(self):
            self.f.close()

    monkeypatch.setattr("builtins.open", lambda p, m="r", *a, **k: Full(real_open(p, m, *a, **k))
                        if m == "wb" else real_open(p, m, *a, **k))  # fmt: skip
    got = update.download(c, release, build, update.Where("", str(tmp_path), "", None),
                          lambda d, t: None)  # fmt: skip
    assert "No space left on device" in got.failure.text
    assert not (tmp_path / BUILDS[2]).exists()


def test_the_appimage_is_downloaded_beside_itself_and_its_signature_checked(tmp_path, keys):
    """Only a file signed by the release key is kept, beside the AppImage, hidden, for the rename
    over it; one signed by another key, or whose signature can't be had, is removed."""
    _armored, sign = keys["release"]
    content = b"\x7fELF the new AppImage " * 5
    signed = tmp_path / "signed"
    signed.write_bytes(content)
    where = appimage_here(tmp_path, keys)
    release, build, routes, files = build_of(tmp_path, "linux", "x86_64", content,
                                             signature=sign(signed))  # fmt: skip
    c, net = client(*routes, stream=Stream(files))
    got = update.download(c, release, build, where, lambda d, t: None)
    beside = tmp_path / "Apps" / f".{BUILDS[0]}.part"
    assert got.value == str(beside) and beside.read_bytes() == content
    beside.unlink()
    _other, sign_other = keys["other"]
    release, build, routes, files = build_of(tmp_path, "linux", "x86_64", content,
                                             signature=sign_other(signed))  # fmt: skip
    c, _ = client(*routes, stream=Stream(files))
    got = update.download(c, release, build, where, lambda d, t: None)
    assert got.failure.kind == update.UNCHECKED and "isn't MusiKata's release key's" in (
        got.failure.text
    )
    assert not beside.exists()
    release, build, routes, files = build_of(tmp_path, "linux", "x86_64", content)
    routes.append((f"assets/{build.signature.id}", OSError("gone")))
    c, _ = client(*routes, stream=Stream(files))
    got = update.download(c, release, build, where, lambda d, t: None)
    assert got.failure.kind == http.OFFLINE and not beside.exists()


# ---------- after Update ----------


def test_the_appimage_is_replaced_in_one_rename_executable_as_the_old_one_was(tmp_path):
    where = appimage_here(tmp_path)
    new = tmp_path / "Apps" / f".{BUILDS[0]}.part"
    new.write_bytes(b"the new AppImage")
    new.chmod(0o600)
    assert update.replace_appimage(str(new), where.appimage) == ""
    old = tmp_path / "Apps" / "MusiKata.AppImage"
    assert old.read_bytes() == b"the new AppImage" and not new.exists()
    assert stat.S_IMODE(old.stat().st_mode) == 0o750 | stat.S_IRWXU
    new.write_bytes(b"newer")
    gone = str(tmp_path / "gone" / "MusiKata.AppImage")
    assert "couldn't replace" in update.replace_appimage(str(new), gone) and not new.exists()


def test_what_starts_after_update_is_the_appimage_the_installer_or_the_dmg_opened():
    assert update.then(update.APPIMAGE, "/a/.new.part", "/a/MusiKata.AppImage", "linux") == [
        "/a/MusiKata.AppImage"
    ]
    assert update.then(update.INSTALLER, "C:\\c\\setup.exe", "", "win32") == ["C:\\c\\setup.exe"]
    assert update.then(update.DMG, "/c/MusiKata.dmg", "", "darwin") == ["open", "/c/MusiKata.dmg"]


def test_the_downloads_an_earlier_update_left_are_tidied_away(tmp_path):
    (tmp_path / BUILDS[1]).write_bytes(b"old installer")
    (tmp_path / "notes.txt").write_text("not ours")
    update.tidy(str(tmp_path))
    assert sorted(os.listdir(tmp_path)) == ["notes.txt"]
    update.tidy(str(tmp_path / "none"))  # no folder yet: nothing


def test_the_recorded_release_holds_what_its_shapes_say():
    """The recording is GitHub's own: kept as it came, its files as Cryptomator's release has
    them."""
    data = json.loads(recorded("github/latest-cryptomator").body)
    names = {a["name"] for a in data["assets"]}
    assert "cryptomator-1.19.7-x86_64.AppImage.asc" in names and data["draft"] is False
    assert json.loads(recorded("github/latest-404").body)["message"] == "Not Found"
