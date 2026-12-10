"""Updates in the running app (src/musikata/updates.py, UpdateDialog.qml; R1.9, R13.10, R6.6,
R16.3, R16.7): ⋮ › Check for updates… and its dialog, up to date or the newer version with its
notes made safe, Update with its progress and Cancel, what it starts once MusiKata has closed on
each platform, its failures in plain words with the release's page; and the weekly check at start,
quiet unless there is a newer release, when GitHub answered kept in the shared settings.

GitHub is played back: its recorded answers (tests/data/online/github/, see test_online_update.py
for their source and date) through the client, and in the window as the tour plays it
(tour.Services). Nothing here starts a process: what Update starts is handed to a fake `finish`,
and gpgv's run is a fake where the signature isn't what the test is of (test_online_update.py runs
the real one).

Why: Update replaces the program. One that installs without being pressed, starts the new
MusiKata while this one still runs, or offers a release where it can't install it would break
R1.9's promises; notes that fetched a remote image would send what R16.1 says the check never
sends."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import FakeClock, FakeSleep, Recorded, recorded, varied
from hypothesis import given, settings
from hypothesis import strategies as st
from waits import WAIT

from musikata import app, tour, updates
from musikata.updates import Then, Updates
from musikata_core import settings as core_settings
from musikata_core import update
from musikata_core.online import http

LATEST = "api.github.com/repos/MojoKata/MusiKata/releases/latest"
V = "0.2.0"
APPIMAGE = f"MusiKata-{V}-x86_64.AppImage"
FILES = (APPIMAGE, f"MusiKata-{V}-setup.exe", f"MusiKata-{V}-arm64.dmg", f"MusiKata-{V}-x86_64.dmg")
CONTENT = b"the new build " * 10


class Inline:
    """An executor that runs each job as it is given, on the GUI thread."""

    def __init__(self):
        self.shut = False

    def submit(self, fn):
        fn()

    def shutdown(self, wait=True):
        self.shut = True


SIZE = len(CONTENT)


def release_answer(version=V, size=SIZE):
    """Cryptomator's recorded release made MusiKata's (as test_online_update.py does), its builds
    the size of CONTENT."""

    def change(value):
        value["tag_name"] = f"v{version}"
        names = [*FILES, *(f"{n}.sha256" for n in FILES), f"{FILES[0]}.asc"]
        pairs = enumerate(zip(value["assets"], names, strict=False))
        value["assets"] = [dict(a, name=n.replace(V, version), size=size if i < 4 else 120)
                           for i, (a, n) in pairs]  # fmt: skip

    return varied("github/latest-cryptomator", change)


def ids():
    data = json.loads(release_answer().body)
    return {a["name"]: a["id"] for a in data["assets"]}


class Stream:
    """The downloads, played back ten bytes at a time; `on_part` is called before each part (a
    Cancel pressed as it comes)."""

    def __init__(self, files, on_part=None):
        self.files, self.on_part, self.calls = files, on_part, []

    def __call__(self, url, headers, timeout, write):
        self.calls.append(url)
        for text, body in self.files.items():
            if text in url:
                for at in range(0, len(body), 10):
                    if self.on_part is not None:
                        self.on_part()
                    write(body[at : at + 10])
                return http.Answer(200)
        raise OSError(f"no download for {url}")


def client(*routes, files=None, clock=None):
    clock = clock or FakeClock()
    net = Recorded(*routes)
    c = http.Client(lambda s: s == update.SERVICE, net, clock=clock, sleep=FakeSleep(clock),
                    stream=Stream(files or {}))  # fmt: skip
    return c, net


def good_routes(name):
    found = ids()
    sha = f"{__import__('hashlib').sha256(CONTENT).hexdigest()}  {name}\n".encode()
    routes = [
        (LATEST, release_answer()),
        (f"assets/{found[name + '.sha256']}", http.Answer(200, sha)),
    ]
    if name == APPIMAGE:
        routes.append((f"assets/{found[name + '.asc']}", http.Answer(200, b"a signature")))
    return routes, {f"assets/{found[name]}": CONTENT}


class Ran:
    """gpgv's run, faked: it says the signature is good (or not), and what it was asked."""

    def __init__(self, good=True):
        self.good, self.asked = good, []

    def __call__(self, argv):
        import subprocess

        self.asked.append(list(argv))
        out = b"[GNUPG:] VALIDSIG ABCD\n" if self.good else b"[GNUPG:] BADSIG ABCD\n"
        return subprocess.CompletedProcess(argv, 0 if self.good else 1, out, b"gpgv: BAD")


def bridge(c=None, where=None, platform="linux", machine="x86_64", **kw):
    kept, finished, opened = [], [], []
    kw.setdefault("executor", Inline())
    place = where or update.Where()
    u = Updates(c, lambda: place, keep=kept.append, finish=finished.append,
                clock=FakeClock(), running="0.1.0", open_url=opened.append, platform=platform,
                machine=machine, **kw)  # fmt: skip
    return u, kept, finished, opened


# ---------- what it says (plain) ----------


def test_what_the_dialog_says_in_each_state():
    release = update.Release(V, f"v{V}")
    assert updates.title_text(updates.CHECKING, None, "0.1.0") == "Check for updates"
    assert updates.title_text(updates.CURRENT, None, "0.1.0") == "MusiKata is up to date (0.1.0)"
    assert updates.title_text(updates.NEWER, release, "0.1.0") == "MusiKata 0.2.0 is out"
    assert updates.title_text(updates.FAILED, None, "0.1.0") == "Check for updates"
    assert updates.about_text(updates.NEWER, release, "0.1.0") == "You have 0.1.0."
    assert "no newer release" in updates.about_text(updates.CURRENT, None, "0.1.0")
    assert updates.about_text(updates.CHECKING, None, "0.1.0") == ""
    assert updates.progress_text(34_000_000, 120_000_000, APPIMAGE) == (
        f"Downloading {APPIMAGE}: 34.0 MB of 120 MB"
    )
    assert updates.progress_text(5000, 0, APPIMAGE) == f"Downloading {APPIMAGE}: 5.0 KB"
    limited = http.Failure(http.LIMITED, update.HOST)
    assert "Try again in an hour" in updates.failure_text(limited)
    offline = http.Failure(http.OFFLINE, update.HOST)
    assert updates.failure_text(offline) == (
        "Couldn't reach api.github.com. Check the connection and try again."
    )


# ---------- the notes, made safe ----------


def test_the_notes_are_rich_text_with_no_image_and_their_html_shown_as_text(qapp):
    """R1.9's notes as GitHub gives them (Markdown): headings, lists, code and links shown; an
    image is its words, never fetched; HTML is text; Qt's colours and fonts are the dialog's."""
    html = updates.notes_html(
        '### New\n* **Bold** and `code <b>` and <img src="https://x.test/a.png"> raw\n'
        "![a cover](https://x.test/c.png) and [![badge](https://x.test/b.svg)](https://x.test/)\n"
        "[the page](https://github.com/MojoKata/MusiKata/releases)\n\n```\na < b\n```\n"
    )
    assert "<img" not in html and "background-image" not in html
    assert "https://x.test/c.png" not in html
    assert "a cover" in html and "badge" in html
    assert "&lt;img src=" in html and "&lt;b&gt;" in html and "a &lt; b" in html
    assert '<a href="https://github.com/MojoKata/MusiKata/releases">' in html
    assert "text-decoration: underline" in html and "color:" not in html
    assert '<body style="' not in html and "<h3" in html


def test_the_notes_links_take_the_themes_colour_and_follow_it(qapp):
    """Rich text takes no link colour from its Text, so the dialog gives the theme's
    (UpdateDialog.qml's Binding) and the notes are made again when it changes."""
    html = updates.notes_html("[the page](https://x.test/)", "#a78bfa")
    assert "color:#a78bfa" in html and "text-decoration: underline" in html
    assert "color:" not in updates.notes_html("[the page](https://x.test/)", "not a colour")
    c, _net = client((LATEST, release_answer()))
    u, *_ = bridge(c)
    u.check()
    assert "color:" not in u.property("notes")
    u.setProperty("linkColour", "#a78bfa")
    assert "color:#a78bfa" in u.property("notes") and u.property("linkColour") == "#a78bfa"


def test_a_bare_address_is_linked_whole_as_github_links_it_but_never_in_code(qapp):
    """GitHub's own notes end with a compare's address (`v0.1.0...v0.2.0`), which Qt's reader
    alone would stop at its dots; trailing punctuation stays outside the link."""
    html = updates.notes_html(
        "**Full Changelog**: https://github.com/MojoKata/MusiKata/compare/v0.1.0...v0.2.0\n\n"
        "See https://x.test/a. Then [b](https://x.test/b) and `https://x.test/code`.\n\n"
        "```\nhttps://x.test/fenced\n```\n"
    )
    assert 'href="https://github.com/MojoKata/MusiKata/compare/v0.1.0...v0.2.0"' in html
    assert 'href="https://x.test/a"' in html and 'href="https://x.test/b"' in html
    assert 'href="https://x.test/code"' not in html and 'href="https://x.test/fenced"' not in html
    assert updates._autolinked("<https://x.test/c> and (https://x.test/d)") == (
        "<https://x.test/c> and (https://x.test/d)"
    )


def test_the_recorded_notes_show_whole_and_safe(qapp):
    notes = json.loads(recorded("github/latest-cryptomator").body)["body"]
    html = updates.notes_html(notes)
    assert "Security Fixes" in html and "SHA-256 checksums" in html and "<img" not in html
    assert "f88ff8f38f698ba96b360cda9118de7a6aa158e36276a9291aad02b2e6f82b5c" in html


@settings(derandomize=True, max_examples=50, deadline=None)
@given(st.text(alphabet=st.sampled_from(list("![]()<>`*_ \n#imgsrc=\"'/:hts.x\\")), max_size=80))
def test_no_notes_at_all_make_an_image(qapp, text):
    html = updates.notes_html(text)
    assert "<img" not in html and "background-image" not in html


def test_only_an_https_link_of_the_notes_is_opened(qapp):
    u, _kept, _finished, opened = bridge()
    u.openLink("https://github.com/MojoKata/MusiKata/compare/v0.1.0...v0.2.0")
    u.openLink("file:///etc/passwd")
    u.openLink("javascript:alert(1)")
    assert opened == ["https://github.com/MojoKata/MusiKata/compare/v0.1.0...v0.2.0"]
    assert updates.safe_link("https://x.test/") and not updates.safe_link("http://x.test/")


# ---------- ⋮ › Check for updates… ----------


def test_check_for_updates_opens_the_dialog_and_says_musikata_is_up_to_date(qapp):
    """R1.9 with MusiKata's own answer today: its 404, no release yet; GitHub answered, so the
    time is kept (A2.10)."""
    c, net = client((LATEST, recorded("github/latest-404", 404)))
    u, kept, finished, _ = bridge(c)
    u.check()
    assert u.property("opened") and u.property("state") == updates.CURRENT
    assert u.property("title") == "MusiKata is up to date (0.1.0)"
    assert u.property("notes") == "" and not u.property("newer")
    assert u.property("sent") == ("Asks api.github.com for MusiKata's latest release, and sends "
                                  "nothing else.")  # fmt: skip
    assert kept == ["2026-11-25T12:00:00Z"] and finished == [] and len(net.calls) == 1
    u.later()
    assert not u.property("opened")


def test_a_newer_release_shows_its_notes_later_and_update_and_installs_nothing_unpressed(qapp):
    c, net = client((LATEST, release_answer()))
    u, kept, finished, opened = bridge(c)
    u.check()
    assert u.property("state") == updates.NEWER and u.property("newer")
    assert (
        u.property("title") == "MusiKata 0.2.0 is out" and u.property("about") == "You have 0.1.0."
    )
    assert "Security Fixes" in u.property("notes") and u.property("known")
    assert finished == [] and len(net.calls) == 1  # nothing downloaded until Update
    u.openPage()
    assert opened == ["https://github.com/MojoKata/MusiKata/releases/tag/v0.2.0"]
    u.later()
    assert not u.property("opened") and finished == []


def test_a_check_that_fails_says_why_with_the_releases_page_and_try_again(qapp):
    c, net = client((LATEST, OSError("no network")))
    u, kept, _finished, opened = bridge(c)
    u.check()
    assert u.property("state") == updates.FAILED and kept == []
    assert (
        u.property("message")
        == "Couldn't reach api.github.com. Check the connection and try again."
    )
    u.openPage()
    assert opened == [update.RELEASES]
    net.routes = [(LATEST, [recorded("github/latest-404", 404)])]
    u.tryAgain()
    assert u.property("state") == updates.CURRENT and u.property("message") == ""


def test_cancel_stops_a_check_and_closes_the_dialog(qapp):
    c, _net = client((LATEST, release_answer()))
    pool = []

    class Held:
        def submit(self, fn):
            pool.append(fn)

        def shutdown(self, wait=True):
            pass

    u, kept, _f, _o = bridge(c, executor=Held())
    u.check()
    assert u.property("busy") and u.property("progress")["text"] == "Asking api.github.com…"
    u.cancel()
    assert not u.property("opened") and u.property("state") == ""
    pool[0]()  # the check's answer comes after the Cancel: let go of
    assert not u.property("opened") and kept == []


def test_without_a_client_a_check_says_it_failed(qapp):
    u, kept, _f, _o = bridge(None)
    u.check()
    assert u.property("state") == updates.FAILED and kept == []


# ---------- Update ----------


@pytest.mark.parametrize(
    "platform, machine, name, then",
    [
        ("win32", "AMD64", FILES[1], lambda cache, apps: [os.path.join(cache, FILES[1])]),
        ("darwin", "arm64", FILES[2], lambda cache, apps: ["open", os.path.join(cache, FILES[2])]),
        ("darwin", "x86_64", FILES[3], lambda cache, apps: ["open", os.path.join(cache, FILES[3])]),
        (
            "linux",
            "x86_64",
            APPIMAGE,
            lambda cache, apps: [os.path.join(apps, "MusiKata.AppImage")],
        ),
    ],
)
def test_update_downloads_checks_and_starts_this_computers_build_once_musikata_closes(
    qapp, tmp_path, platform, machine, name, then
):
    """R1.9: the AppImage replaces itself and restarts, the installer runs, the .dmg opens: each
    handed to `finish` (main starts it after the session has closed, `Then`), never started here."""
    routes, files = good_routes(name)
    c, _net = client(*routes, files=files)
    apps, cache = tmp_path / "Apps", tmp_path / "cache"
    apps.mkdir()
    (apps / "MusiKata.AppImage").write_bytes(b"old")
    where = update.Where(str(apps / "MusiKata.AppImage"), str(cache), "/usr/bin/gpgv",
                         update_key())  # fmt: skip
    ran = Ran()
    replaced = []

    def replace(new, appimage):
        replaced.append((new, appimage))
        return update.replace_appimage(new, appimage)

    u, kept, finished, _ = bridge(c, where, platform, machine, run=ran, replace=replace)
    u.check()
    u.update()
    assert finished == [then(str(cache), str(apps))]
    assert u.property("state") == updates.CLOSING and u.property("title") == "MusiKata 0.2.0 is out"
    assert u.property("progress")["text"] == "Closing MusiKata to finish the update…"
    if name == APPIMAGE:
        assert (apps / "MusiKata.AppImage").read_bytes() == CONTENT
        assert replaced == [(str(apps / f".{APPIMAGE}.part"), str(apps / "MusiKata.AppImage"))]
        assert ran.asked and ran.asked[0][0] == "/usr/bin/gpgv"
    else:
        assert (cache / name).read_bytes() == CONTENT and ran.asked == [] and replaced == []
    u.later()  # closing: Later does nothing more
    assert u.property("state") == updates.CLOSING


def test_update_stops_and_says_why_where_it_cant_install_with_the_releases_page(qapp, tmp_path):
    """R1.9, the owner's decision: without gpgv or the release key the AppImage isn't updated,
    and the dialog says why with the release's page; nothing is downloaded."""
    routes, files = good_routes(APPIMAGE)
    apps = tmp_path / "Apps"
    apps.mkdir()
    for where, said in (
        (update.Where(str(apps / "MusiKata.AppImage"), "", "", "KEY"), "needs gpgv"),
        (
            update.Where(str(apps / "MusiKata.AppImage"), "", "/usr/bin/gpgv", None),
            "no release key",
        ),
        (update.Where("", "", "/usr/bin/gpgv", "KEY"), "wasn't started from its AppImage"),
    ):
        c, net = client(*routes, files=files)
        u, _kept, finished, opened = bridge(c, where)
        u.check()
        u.update()
        assert u.property("state") == updates.FAILED and said in u.property("message")
        assert finished == [] and len(net.calls) == 1 and c._stream.calls == []
        u.openPage()
        assert opened == ["https://github.com/MojoKata/MusiKata/releases/tag/v0.2.0"]
    c, _net = client(*routes, files=files)
    u, *_ = bridge(c, update.Where(), "linux", "aarch64")
    u.check()
    u.update()
    assert "no file for this computer" in u.property("message")


def test_a_download_that_fails_its_check_is_never_installed_and_try_again_asks_again(
    qapp, tmp_path
):
    routes, files = good_routes(APPIMAGE)
    apps = tmp_path / "Apps"
    apps.mkdir()
    (apps / "MusiKata.AppImage").write_bytes(b"old")
    where = update.Where(str(apps / "MusiKata.AppImage"), "", "/usr/bin/gpgv", update_key())
    c, _net = client(*routes, files=files)
    u, _kept, finished, _ = bridge(c, where, run=Ran(good=False))
    u.check()
    u.update()
    assert u.property("state") == updates.FAILED and "isn't MusiKata's" in u.property("message")
    assert finished == [] and (apps / "MusiKata.AppImage").read_bytes() == b"old"
    assert os.listdir(apps) == ["MusiKata.AppImage"]
    u._run = Ran()
    u.tryAgain()
    assert finished == [[str(apps / "MusiKata.AppImage")]]


def update_key():
    """An armored key's shape, enough for the faked gpgv (the real one is test_online_update's)."""
    import base64

    body = base64.b64encode(b"\x99\x00\x01k").decode()
    return f"-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n{body}\n-----END PGP PUBLIC KEY BLOCK-----\n"


def test_an_appimage_that_cant_be_replaced_says_so(qapp, tmp_path):
    routes, files = good_routes(APPIMAGE)
    apps = tmp_path / "Apps"
    apps.mkdir()
    where = update.Where(str(apps / "MusiKata.AppImage"), "", "/usr/bin/gpgv", update_key())
    c, _net = client(*routes, files=files)
    u, _kept, finished, _ = bridge(c, where, run=Ran(), replace=lambda new, old: "it's in use")
    u.check()
    u.update()
    assert u.property("state") == updates.FAILED and u.property("message") == "it's in use"
    assert finished == []


def test_a_download_shows_its_progress_as_its_parts_come(qapp, qtbot, tmp_path):
    """R1.9's progress, on the threads Update runs on: its bar and its words as each part comes,
    with Cancel in place of Later."""
    import threading

    routes, files = good_routes(FILES[1])
    c, _net = client(*routes, files=files)
    first, go_on = threading.Event(), threading.Event()
    parts = []

    def held():
        parts.append(1)
        if len(parts) == 2:
            first.set()
            go_on.wait(WAIT / 1000)

    c._stream.on_part = held
    u, _kept, finished, _ = bridge(c, update.Where("", str(tmp_path), "", None), "win32", "AMD64",
                                   executor=ThreadPoolExecutor(1))  # fmt: skip
    try:
        u.check()
        qtbot.waitUntil(lambda: u.property("state") == updates.NEWER, timeout=WAIT)
        u.update()
        assert u.property("busy") and u.property("state") == updates.DOWNLOADING
        assert first.wait(WAIT / 1000)
        qtbot.waitUntil(lambda: u.property("progress")["text"] == (
            f"Downloading {FILES[1]}: 10 bytes of 140 bytes"), timeout=WAIT)  # fmt: skip
        assert u.property("progress")["fraction"] == pytest.approx(10 / 140)
        go_on.set()
        qtbot.waitUntil(lambda: u.property("state") == updates.CLOSING, timeout=WAIT)
        assert finished == [[os.path.join(str(tmp_path), FILES[1])]]
    finally:
        go_on.set()
        u.shut()


def test_cancel_stops_a_download_and_shows_the_release_again(qapp, tmp_path):
    routes, files = good_routes(FILES[1])
    c, _net = client(*routes, files=files)
    where = update.Where("", str(tmp_path), "", None)
    u, _kept, finished, _ = bridge(c, where, "win32", "AMD64")
    u.check()
    c._stream.on_part = u.cancel  # Cancel pressed as the first part comes
    u.update()
    assert u.property("state") == updates.NEWER and finished == []
    assert not (tmp_path / FILES[1]).exists()


# ---------- the weekly check (R1.9, R13.10) ----------


def test_the_weekly_check_asks_only_when_on_and_due_and_opens_only_for_a_newer_release(
    qapp, tmp_path
):
    c, net = client((LATEST, release_answer()))
    old = tmp_path / FILES[1]
    old.write_bytes(b"an earlier update's installer")
    u, kept, _f, _o = bridge(c, update.Where("", str(tmp_path), "", None))
    assert not u.weekly(False, None) and net.calls == []  # off (its default)
    assert not old.exists()  # the earlier download tidied away
    assert not u.weekly(True, "2026-11-20T12:00:00Z") and net.calls == []  # 5 days ago
    assert u.weekly(True, "2026-11-18T12:00:00Z")
    assert u.property("opened") and u.property("state") == updates.NEWER
    assert kept == ["2026-11-25T12:00:00Z"]


def test_the_weekly_check_is_quiet_when_up_to_date_or_failing(qapp):
    c, net = client((LATEST, recorded("github/latest-404", 404)))
    u, kept, _f, _o = bridge(c)
    assert u.weekly(True, None)
    assert not u.property("opened") and kept == ["2026-11-25T12:00:00Z"]
    c, net = client((LATEST, http.Answer(503, b"")))
    u, kept, _f, _o = bridge(c)
    assert u.weekly(True, None)
    assert not u.property("opened") and kept == []  # not answered: asked again next start


def test_main_reads_the_weekly_switch_and_the_last_answer_from_the_shared_settings(tmp_path):
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    asked = []

    class Fake:
        def weekly(self, on, checked):
            asked.append((on, checked))
            return on

    assert not app.weekly(None, env)
    assert not app.weekly(Fake(), env) and asked == [(False, None)]
    path = core_settings.shared_path(env)
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        online = {"check_updates": True, "updates_checked": "2026-11-20T08:00:00Z"}
        json.dump({"format": 1, "online": online}, f)
    assert app.weekly(Fake(), env) and asked[-1] == (True, "2026-11-20T08:00:00Z")


# ---------- after Update: once MusiKata has closed ----------


def test_what_update_hands_over_starts_only_after_musikata_has_closed():
    started = []
    then = Then(started.append)
    assert not then.run() and started == []
    then.set(("/home/ana/Apps/MusiKata.AppImage",))
    assert started == []  # not while MusiKata runs: main runs it after the session closes
    assert then.run() and started == [["/home/ana/Apps/MusiKata.AppImage"]]

    def refused(argv):
        raise PermissionError(13, "Permission denied")

    then = Then(refused)
    then.set(["/x"])
    assert not then.run()


def test_shut_stops_what_runs_and_starts_nothing_after(qapp):
    c, net = client((LATEST, release_answer()))
    u, kept, _f, _o = bridge(c)
    executor = u._executor
    u.shut()
    assert executor.shut
    u.check()
    assert kept == [] and net.calls == []


def test_the_tours_step_checks_and_a_step_without_it_closes_the_dialog(qapp):
    c, _net = client((LATEST, release_answer()))
    u, *_ = bridge(c)
    u.go({"view": "albums", "updates": True})
    assert u.property("state") == updates.NEWER
    u.go({"view": "albums"})
    assert not u.property("opened")


def test_the_tours_github_offers_the_next_minor_version_in_githubs_shape():
    got = update.parse_release(json.dumps(tour.release_of("0.1.0.dev0")).encode())
    assert got.version == "0.2.0" and update.newer(got, "0.1.0.dev0")
    assert {a.name for a in got.assets} >= {APPIMAGE, f"{APPIMAGE}.asc", f"{FILES[1]}.sha256"}
    assert "Check for updates…" in got.notes and "v0.1.0.dev0...v0.2.0" in got.notes
    assert tour.release_of("1.4.2").get("tag_name") == "v1.5.0"
    services = tour.Services(lambda: None)
    answer = services(f"https://{LATEST}", {}, 30.0)
    assert json.loads(answer.body)["tag_name"] == tour.release_of(update.__version__)["tag_name"]


# ---------- in the window ----------


def test_the_more_menu_offers_check_for_updates_after_show_app_log():
    """R6.6's order, read from the source, as a menu (a Popup) isn't touched from Python
    (testing.md)."""
    with open(os.path.join(os.path.dirname(app.QML), "ViewHeader.qml"), encoding="utf-8") as f:
        header = f.read()
    menu = header[header.index('objectName: "moreMenu"') :]
    assert 0 < menu.index('"showAppLog"') < menu.index('"checkForUpdates"')
    item = menu[menu.index('"checkForUpdates"') :]
    assert 'qsTr("Check for updates…")' in item and "header.updates.check()" in item
    with open(app.QML, encoding="utf-8") as f:
        main = f.read()
    assert "updates: win.updates" in main and "|| win.updates.opened" in main


@pytest.mark.slow
def test_the_dialog_loads_in_the_window_with_its_text_in_its_boxes(tmp_path, qapp, qtbot, qtlog):
    """⋮ › Check for updates… in the window, GitHub played back as the tour plays it: a newer
    release, its notes, Release page, Later and Update; every text in its box and no QML warning;
    when GitHub answered kept in the shared settings, on the keeping thread (A2.10)."""
    import tree

    from musikata import layout

    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1),
                 services=tour.Services)  # fmt: skip
    try:
        s.window.show()
        u = s.updates
        header = tree.one(s.window.contentItem(), "header")
        assert header.property("updates") is u
        u.check()  # the menu item's call (ViewHeader.qml)
        qtbot.waitUntil(lambda: u.property("state") == updates.NEWER, timeout=WAIT)
        s.window.grabWindow()

        def visible(name):
            return tree.named(s.window.contentItem(), name, visible=True)

        assert visible("updateDialog") and visible("updateNotesText")
        assert visible("updateNow") and visible("updatePage") and visible("updateLater")
        assert not visible("updateAgain") and not visible("updateProgress")
        assert layout.faults(s.window) == []
        path = core_settings.shared_path(env)

        def kept():
            try:
                return core_settings.load(path, str(tmp_path)).online.updates_checked
            except OSError:
                return None

        qtbot.waitUntil(lambda: kept() is not None, timeout=WAIT)
        u.later()
        assert not visible("updateDialog")
        assert not [m for m in qtlog.records if "qml" in m.message.lower()]
    finally:
        s.close()
