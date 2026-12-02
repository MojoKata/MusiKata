"""scripts/sign-appimage.sh, the AppImage's signature as CI's `sign` job makes it for a v* tag
(docs/process/build-and-release.md, "Signing"): with release keys made here, as publish.sh key-new
and key-github make the real one, and the system's gpg and gpgv, as Update checks it (R1.9)."""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(ROOT, "scripts", "sign-appimage.sh")
NAME = "MusiKata-0.1.0-x86_64.AppImage"
PASSPHRASE = "the subkey's passphrase, as key-github makes one"

pytestmark = pytest.mark.skipif(
    not (shutil.which("sh") and shutil.which("gpg") and shutil.which("gpgv")),
    reason="runs sign-appimage.sh with gpg and gpgv (tier 1's container has gnupg)",
)


def _gpg(home, *args, data=None):
    env = {**os.environ, "GNUPGHOME": str(home)}
    run = ["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", PASSPHRASE]
    return subprocess.run([*run, *args], env=env, check=True, capture_output=True, input=data)


def _key(home):
    """A release key as publish.sh key-new makes one (a main key that only certifies and a signing
    subkey), its public half armored, and its signing subkey alone, armored, as key-github gives
    CI."""
    home.mkdir(mode=0o700)
    _gpg(
        home, "--quick-gen-key", "MusiKata test <test@example.invalid>", "ed25519", "cert", "never"
    )
    rows = [
        r.split(":") for r in _gpg(home, "--with-colons", "--list-keys").stdout.decode().split()
    ]
    main = next(r[9] for r in rows if r[0] == "fpr")
    _gpg(home, "--quick-add-key", main, "ed25519", "sign", "never")
    rows = [
        r.split(":") for r in _gpg(home, "--with-colons", "--list-keys").stdout.decode().split()
    ]
    sub = [r[9] for r in rows if r[0] == "fpr"][-1]
    public = _gpg(home, "--armor", "--export", main).stdout.decode()
    secret = _gpg(home, "--armor", "--export-secret-subkeys", f"{sub}!").stdout.decode()
    return public, secret, main


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    homes = [tmp_path_factory.mktemp("keys") / name for name in ("release", "other")]
    made = {h.name: _key(h) for h in homes}
    yield made
    for home in homes:
        subprocess.run(["gpgconf", "--kill", "all"], env={**os.environ, "GNUPGHOME": str(home)},
                       check=False)  # fmt: skip


def _built(folder, content=b"\x7fELF an AppImage"):
    """An AppImage and its .sha256, as the appimage job leaves them."""
    folder.mkdir(exist_ok=True)
    (folder / NAME).write_bytes(content)
    done = subprocess.run(["sha256sum", NAME], cwd=folder, check=True, capture_output=True)
    (folder / f"{NAME}.sha256").write_bytes(done.stdout)
    return folder


def _sign(folder, key_file, secret, passphrase=PASSPHRASE):
    env = {**os.environ, "MUSIKATA_SIGNING_KEY": secret, "MUSIKATA_SIGNING_PASSPHRASE": passphrase}
    env.pop("GNUPGHOME", None)
    return subprocess.run(["sh", SCRIPT, "--key", str(key_file), str(folder)], env=env,
                          capture_output=True, text=True, timeout=120)  # fmt: skip


def _gpgv(tmp_path, public, folder):
    """Whether the system's gpgv takes the .asc against `public` alone, as Update checks it."""
    check = tmp_path / "gpgv"
    check.mkdir(mode=0o700, exist_ok=True)
    keyring = check / "key.gpg"
    keyring.unlink(missing_ok=True)
    armored = check / "key.asc"
    armored.write_text(public)
    _gpg(check, "--dearmor", "-o", str(keyring), str(armored))
    signed = [str(folder / f"{NAME}.asc"), str(folder / NAME)]
    done = subprocess.run(["gpgv", "--homedir", str(check), "--keyring", str(keyring), *signed],
                          capture_output=True)  # fmt: skip
    return done.returncode == 0


@pytest.mark.slow
def test_the_appimage_is_signed_by_the_subkey_and_gpgv_takes_it_with_no_secret_shown(
    keys, tmp_path
):
    public, secret, main = keys["release"]
    key_file = tmp_path / "musikata-release-key.asc"
    key_file.write_text(public)
    folder = _built(tmp_path / "release")
    done = _sign(folder, key_file, secret)
    assert done.returncode == 0, done.stderr
    assert sorted(os.listdir(folder)) == [NAME, f"{NAME}.asc", f"{NAME}.sha256"]
    assert (folder / f"{NAME}.asc").read_text().startswith("-----BEGIN PGP SIGNATURE-----")
    assert _gpgv(tmp_path, public, folder)
    assert main in done.stderr  # the release key's fingerprint, which is public
    said = done.stdout + done.stderr
    body = [line for line in secret.splitlines() if len(line) > 20 and "PGP" not in line]
    assert PASSPHRASE not in said and not any(line in said for line in body)


@pytest.mark.slow
def test_a_subkey_that_isnt_the_release_keys_leaves_no_signature(keys, tmp_path):
    public, _secret, _main = keys["release"]
    _other_public, other_secret, _ = keys["other"]
    key_file = tmp_path / "musikata-release-key.asc"
    key_file.write_text(public)
    folder = _built(tmp_path / "release")
    done = _sign(folder, key_file, other_secret)
    assert done.returncode == 1
    assert "isn't the release key's signing subkey" in done.stderr
    assert not (folder / f"{NAME}.asc").exists()


@pytest.mark.slow
def test_a_wrong_passphrase_or_no_key_at_all_signs_nothing(keys, tmp_path):
    public, secret, _main = keys["release"]
    key_file = tmp_path / "musikata-release-key.asc"
    key_file.write_text(public)
    folder = _built(tmp_path / "release")
    done = _sign(folder, key_file, secret, passphrase="not it")
    assert done.returncode == 1 and "gpg didn't sign" in done.stderr
    for missing in ({"secret": ""}, {"passphrase": ""}):
        done = _sign(folder, key_file, missing.get("secret", secret),
                     missing.get("passphrase", PASSPHRASE))  # fmt: skip
        assert done.returncode == 1 and "is empty" in done.stderr
    done = _sign(folder, key_file, "not a key")
    assert done.returncode == 1 and "isn't a key gpg can import" in done.stderr
    assert not (folder / f"{NAME}.asc").exists()


def test_without_the_public_release_key_it_fails_saying_the_key_isnt_made_yet(tmp_path):
    folder = _built(tmp_path / "release")
    done = _sign(folder, tmp_path / "musikata-release-key.asc", "a key")
    assert done.returncode == 1
    assert "the release key isn't made yet" in done.stderr and "genesis.md, 7" in done.stderr
    assert not (folder / f"{NAME}.asc").exists()


@pytest.mark.slow
def test_an_appimage_that_isnt_the_one_built_is_never_signed(keys, tmp_path):
    public, secret, _main = keys["release"]
    key_file = tmp_path / "musikata-release-key.asc"
    key_file.write_text(public)
    folder = _built(tmp_path / "release")
    (folder / NAME).write_bytes(b"\x7fELF another AppImage")
    done = _sign(folder, key_file, secret)
    assert done.returncode == 1 and "doesn't match its .sha256" in done.stderr
    assert not (folder / f"{NAME}.asc").exists()
    (folder / f"{NAME}.sha256").unlink()
    done = _sign(folder, key_file, secret)
    assert done.returncode == 1 and ".sha256 beside it" in done.stderr


def test_it_signs_only_one_appimage_and_says_how_it_is_used(tmp_path):
    key_file = tmp_path / "key.asc"
    key_file.write_text("a key")
    empty = tmp_path / "empty"
    empty.mkdir()
    done = _sign(empty, key_file, "a key")
    assert done.returncode == 1 and "no MusiKata-<version>-x86_64.AppImage" in done.stderr
    two = _built(tmp_path / "two")
    (two / "MusiKata-0.0.9-x86_64.AppImage").write_bytes(b"older")
    done = _sign(two, key_file, "a key")
    assert done.returncode == 1 and "more than one AppImage" in done.stderr
    usage = subprocess.run(["sh", SCRIPT], capture_output=True, text=True)
    assert usage.returncode == 2 and "sign-appimage.sh [--key FILE] DIR" in usage.stdout


def _jobs():
    """ci.yml's jobs, each as its text, by name."""
    with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
        text = f.read()
    jobs = text[text.index("\njobs:\n") :]
    parts = re.split(r"^  ([a-z0-9_-]+):\n", jobs, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_ci_signs_only_a_tag_in_the_release_environment_and_only_the_drafts_write():
    """build-and-release.md's Signing: the signing step runs only for a v* tag, in the release
    environment, after every build passed; the draft is made from its .asc and the four builds.
    Only it and master's `dev` draft (test_scripts_release_dev.py) write to the repository."""
    jobs = _jobs()
    sign, release = jobs["sign"], jobs["release"]
    assert "if: github.ref_type == 'tag'" in sign and "needs: [ci, version]" in sign
    assert "environment: release" in sign and "sh scripts/sign-appimage.sh build/release" in sign
    assert "secrets.MUSIKATA_SIGNING_KEY" in sign and "secrets.MUSIKATA_SIGNING_PASSPHRASE" in sign
    assert "if: github.ref_type == 'tag'" in release and "needs: [sign]" in release
    assert "sh scripts/release-draft.sh" in release
    downloaded = re.findall(r"name: ([a-z0-9_-]+)\n\s+path: build/release", release)
    assert sorted(downloaded) == sorted(["appimage", "windows", "macos-arm64", "macos-x86_64",
                                         "signature"])  # fmt: skip
    assert [n for n, job in jobs.items() if "secrets." in job] == ["sign"]
    assert [n for n, job in jobs.items() if "contents: write" in job] == ["release", "dev"]
    assert "environment: release" not in "".join(j for n, j in jobs.items() if n != "sign")
