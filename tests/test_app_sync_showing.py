"""Sync showing what it does (src/musikata/sync.py, SyncPage.qml, the card's icon in Sidebar.qml,
the tray; #179's S10: A8.19, R20.6, R20.7, R20.8, R20.12, R20.16, R20.18, R20.19, R20.20,
S06-settings-sync, L39-sync-card): the card's tooltip, tone and progress line for each of the
folder's states, as a table; each copy's line with how far behind it is, too far behind and its
color set; Sending and receiving, the speed limit and the shared folder's rows; the bridge's Pause
sync, speed limit, Sync here, color picked, and the folder's calls, over a fake
engine; the tray's Pause sync; and the page and the card in the window.

Why: the engine's folder states reach the user only through these words; a state drawn wrong (a
fill whose card says "Fully synced", a pause forgotten at the next start, a color picked that
never reaches the log, a shared folder with no way to take it over) is invisible to every test
of the engine."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
import tree
from fakes import FakeClock
from test_app_sync import (
    NOW,
    ZONE,
    Maker,
    a_copy,
    bridge,  # noqa: F401  # the bridge over a fake engine, a fixture
    click,
    find,
    open_sync,
    settle,
    shell,  # noqa: F401  # the app over a temporary root, a fixture
    shown,
    snap,
    standing,
    state,
)
from waits import WAIT

from musikata import layout, tour, tray
from musikata import sync as sync_app
from musikata.sync import Peak, Sync, card_of, page_of
from musikata_core import settings
from musikata_core.sync import engine, journal, replica
from musikata_core.sync import log as logs
from musikata_core.sync.peers import Presence

GB = 1_000_000_000
ONLINE = [a_copy("Desktop", Presence.ONLINE, computer="desktop"),
          a_copy("Laptop", Presence.ONLINE, computer="laptop")]  # fmt: skip


def line(name="laptop", **fields):
    values = dict(connected=True)
    values.update(fields)
    return replica.Line(name, **values)


def folder(**fields):
    return replica.Shown(**fields)


def paired(doing="", folder_=None, copies=ONLINE, **fields):
    """A paired State whose folder syncs: `doing` its state (`replica.folder_state`)."""
    return state(snap(copies=copies), cluster=standing(), folder=folder_ or folder(), doing=doing,
                 **fields)  # fmt: skip


def card(given, peak=sync_app.NO_PEAK):
    return card_of(given, True, True, "", peak)


# ---------- the card (R20.7, L39-sync-card) ----------


@pytest.mark.parametrize(
    "doing, folder_, fields, peak, want",
    [
        (replica.SYNCED, folder(lines=(line(),)), {}, Peak(), ("Fully synced", "", False)),
        (replica.CLAIMED, folder(), {"claimed_by": "Desktop"}, Peak(),
         ("Synced by Desktop", "faint", False)),
        (replica.CLAIMED, folder(), {"claimed_by": "Desktop", "claim_away": True}, Peak(),
         ("Desktop, which syncs this folder, can't be reached", "warn", False)),
        (replica.PAUSED, folder(paused=True), {}, Peak(), ("Paused", "faint", False)),
        (replica.ROOM, folder(room_short=18 * GB), {}, Peak(),
         ("Stopped: disk nearly full. 18.0 GB more needed.", "warn", False)),
        (replica.NEWER, folder(newer=("desktop",)), {}, Peak(),
         ("Desktop has a newer version. Update here to keep syncing.", "warn", False)),
        (replica.FILLING, folder(files_left=7106, bytes_left=41 * GB, receiving=("desktop",),
                                 snapshot=replica.FILL), {}, Peak(files=8310),
         ("Receiving from Desktop: 1,204 of 8,310 songs · 41.0 GB to go", "", True)),
        (replica.FILLING, folder(snapshot=replica.FILL), {}, Peak(),
         ("Receiving the library's song list", "", True)),
        (replica.BACK_IN, folder(snapshot=replica.BACK), {}, Peak(),
         ("Comparing this library with the other computers", "", False)),
        (replica.RECEIVING, folder(files_left=1, bytes_left=4_000_000, receiving=("laptop",
                                                                               "desktop")),
         {}, Peak(), ("Receiving from Laptop and Desktop: 0 of 1 song · 4.0 MB to go", "", True)),
        (replica.SENDING, folder(lines=(line(to_send=12),)), {}, Peak(),
         ("Sending to Laptop: 12 changes", "", True)),
        (replica.SENDING, folder(lines=(line(to_send=1), line("desktop", to_send=2),
                                        line("gone", connected=False, to_send=9))), {}, Peak(),
         ("Sending to Laptop and Desktop: 3 changes", "", True)),
        (replica.SENDING, folder(lines=(line(syncing=True),)), {}, Peak(),
         ("Catching up with Laptop", "", True)),
        (replica.ALONE, folder(), {}, Peak(), ("No other computer reachable", "faint", False)),
        (replica.SYNCED, folder(stopped=replica.RAISED), {}, Peak(),
         ("Stopped: changes couldn't be applied. They're tried again at the next scan.", "warn",
          False)),
        (replica.RECEIVING, folder(stopped=replica.RAISED, files_left=3), {}, Peak(),
         ("Stopped: changes couldn't be applied. They're tried again at the next scan.", "warn",
          False)),
    ],
)  # fmt: skip
def test_the_cards_tooltip_tone_and_line_are_the_folders_state_in_words(
    doing, folder_, fields, peak, want
):
    """R20.7, L39, R20.18, R20.19, R20.20: each of the folder's states (`replica.folder_state`)
    in L39's words, its icon faint while it rests or another computer syncs, amber for what needs
    this computer, and the green line only while songs are sent or received; a computer the
    cluster doesn't name is "another computer"."""
    got = card(paired(doing, folder_, **fields), peak)
    assert (got["tip"], got["tone"], got["moving"]) == want
    assert got["shown"]


def test_what_needs_a_look_and_the_linked_folders_away_follow_the_state():
    """R20.7 ("Fully synced · 3 to look at"), R20.16, R20.14: the listings, the holds and the
    names some copy can't make, each once, Couldn't apply's changes and the songs only this copy
    holds; then the linked folders away."""
    listings = replica.listings
    a, b = listings.Listing("a", "year", ()), listings.Listing("b", "deletes", ())
    looked = folder(kept=(a, b), holds=(b,), unnamed=(listings.Listing("c", "name", ()),))
    assert sync_app.look_count(looked) == 3
    assert card(paired(replica.SYNCED, looked))["tip"] == "Fully synced · 3 to look at"
    away = replace(looked, away=("Audiobooks",))
    assert card(paired(replica.PAUSED, away))["tip"] == (
        "Paused · 3 to look at · 1 linked folder away"
    )
    assert sync_app.look_count(replace(looked, alone=("x.flac", "y.flac"))) == 5  # a row each
    assert sync_app.away_text(("a", "b")) == "2 linked folders away"
    assert sync_app.look_count(None) == 0


def test_the_progress_line_is_how_far_the_songs_moving_have_got():
    """R20.7, R20.18: the files received of the most seen left, else the changes sent of the most
    seen left; the most seen starts again once its count is 0."""
    peak = sync_app.peak_after(Peak(), folder(files_left=10))
    assert peak == Peak(files=10)
    peak = sync_app.peak_after(peak, folder(files_left=4))
    assert peak == Peak(files=10)
    fill = paired(replica.RECEIVING, folder(files_left=4, receiving=("desktop",)))
    assert card(fill, peak)["progress"] == pytest.approx(0.6)
    assert sync_app.peak_after(peak, folder()) == Peak()
    sent = sync_app.peak_after(Peak(), folder(lines=(line(to_send=8),)))
    assert sent == Peak(sends=8)
    sending = paired(replica.SENDING, folder(lines=(line(to_send=2),)))
    assert card(sending, sent)["progress"] == pytest.approx(0.75)
    assert sync_app.progress_of(None, Peak()) == 0.0
    assert sync_app.progress_of(paired(replica.SYNCED), Peak()) == 0.0
    assert not card(paired(replica.SYNCED))["moving"]


def test_before_the_folder_syncs_the_card_says_what_peers_say():
    """A8.19: until the folder's side has a state (a copy not yet in its cluster's folder), the
    card's words are the peers' own, as before."""
    assert card(state(snap(copies=ONLINE), cluster=standing()))["tip"] == "Fully synced"
    assert card_of(paired(replica.SYNCED), True, False, "")["tip"] == "Sync is off"


# ---------- the copies (R20.12, S06) ----------


def test_a_copys_line_says_how_far_behind_it_is_and_too_far_behind_in_amber():
    """R20.12, R20.14, S06: "12 changes to send", quiet, while it is connected; too far behind
    and compared back in, in amber in its place; the first that needs a look as before."""
    lines = folder(lines=(line("desktop", to_send=12), line("laptop", far=True, to_send=4),
                          line("media-pc", connected=False, to_send=3)))  # fmt: skip
    copies, _ = sync_app.copies_of(paired(replica.SENDING, lines), NOW, ZONE)
    by = {c["name"]: c for c in copies}
    assert (by["Desktop"]["behind"], by["Desktop"]["detail"]) == ("12 changes to send", "")
    assert (by["Laptop"]["behind"], by["Laptop"]["detail"]) == ("", sync_app.FAR_TEXT)
    assert by["Laptop"]["warn"]
    assert by["Media-PC"]["behind"] == ""  # not connected: not known
    assert sync_app.to_send_text(1) == "1 change to send"
    assert sync_app.to_send_text(1204) == "1,204 changes to send"
    assert sync_app.to_send_text(0) == ""


def test_each_copys_color_is_the_one_set_else_its_orders_and_the_palette_named():
    """R20.12, A8.19: a color set by a `colour` entry is the member's on every copy; one with none
    takes its order's default, the first six in turn; a color this version doesn't know reads as
    the default; this computer's swatch too."""
    given = paired(replica.SYNCED, colors=(("desktop", "pink"), ("studio-pc", "tan"),
                                            ("laptop", "ultraviolet")))  # fmt: skip
    copies, mine = sync_app.copies_of(given, NOW, ZONE)
    assert {c["name"]: c["color"] for c in copies} == {"Desktop": 4, "Laptop": 2, "Media-PC": 3}
    assert mine == 7
    assert sync_app.color_place("", 7) == 1
    assert sync_app.COLORS == ("teal", "blue", "amber", "purple", "pink", "lime", "silver", "tan")
    page = page_of(given, shown(), NOW, ZONE)
    assert page["palette"] == ["Teal", "Blue", "Amber", "Purple", "Pink", "Lime", "Silver", "Tan"]
    assert page["computer"] == "studio-pc"
    theme = tree.qml("Theme.qml")
    assert theme.count('"#', theme.index("computers:")) >= 8  # the palette's eight in QML too


# ---------- Sending and receiving, the speed limit, the shared folder (R20.19, R20.20) ----------


@pytest.mark.parametrize(
    "text, want",
    [
        ("5", 5.0),
        (" 2.5 ", 2.5),
        ("2,5", 2.5),  # a decimal comma
        ("100000", 100000.0),
        ("0", "A number of MB/s above 0, such as 5"),
        ("-1", "A number of MB/s above 0, such as 5"),
        ("100001", "A number of MB/s above 0, such as 5"),
        ("fast", "A number of MB/s above 0, such as 5"),
        ("", "A number of MB/s above 0, such as 5"),
        ("nan", "A number of MB/s above 0, such as 5"),
        ("inf", "A number of MB/s above 0, such as 5"),
    ],
)
def test_a_speed_limit_typed_is_a_number_of_mb_s_above_0_or_says_why_not(text, want):
    assert sync_app.limit_of_text(text) == want


def test_the_rows_of_sending_the_limit_and_the_shared_folder_show_while_paired():
    """R20.6, R20.19, R20.20, S06: Sending and receiving and the speed limit while the library is
    paired, paused saying "Paused." and what Resume does, else what the card says; the limit Off
    or MB/s with its number; the shared folder's row only while another sharer holds the claim,
    in their place, as this computer then sends and receives nothing of its own."""
    off = page_of(state(snap()), shown(), NOW, ZONE)
    assert not off["sending"]["shown"] and not off["limit"]["shown"]
    assert not off["shared"]["shown"]
    run = page_of(paired(replica.SENDING, folder(lines=(line(to_send=3),))), shown(), NOW, ZONE)
    assert run["sending"] == {
        "shown": True, "paused": False, "lead": "", "line": "Sending to Laptop: 3 changes",
        "button": "Pause sync", "tip": sync_app.PAUSE_TIP, "away": [],
    }  # fmt: skip
    assert run["limit"] == {
        "shown": True, "units": ["Off", "MB/s"], "unit": "Off", "off": True, "text": "",
        "error": "", "tip": sync_app.LIMIT_TIP,
    }  # fmt: skip
    config = settings.Sync(on=True, never_reached=False, paused=True, limit=5.0)
    away = folder(paused=True, away=("Audiobooks",))
    held = page_of(paired(replica.PAUSED, away), shown(config=config), NOW, ZONE)
    assert (held["sending"]["lead"], held["sending"]["line"], held["sending"]["button"]) == (
        "Paused.",
        "Resume carries on where it stopped.",
        "Resume",
    )
    assert held["sending"]["away"] == ["Audiobooks is away: its changes wait until its drive is "
                                       "back."]  # fmt: skip
    assert (held["limit"]["unit"], held["limit"]["text"]) == ("MB/s", "5")
    typed = page_of(paired(replica.PAUSED), shown(config=config, typed={"limit": "x",
                    "limitError": "why"}), NOW, ZONE)  # fmt: skip
    assert (typed["limit"]["text"], typed["limit"]["error"]) == ("x", "why")
    claimed = page_of(paired(replica.CLAIMED, claimed_by="DESKTOP"), shown(), NOW, ZONE)
    assert claimed["shared"] == {
        "shown": True, "lead": "Synced by Desktop.", "line": sync_app.SHARED_LINE,
        "tip": "Sync this folder from this computer now; Desktop stops before its next batch",
    }  # fmt: skip
    assert not claimed["sending"]["shown"] and not claimed["limit"]["shown"]  # nothing of its own
    gone = page_of(paired(replica.CLAIMED, claimed_by="desktop", claim_away=True), shown(), NOW,
                   ZONE)  # fmt: skip
    assert (gone["shared"]["lead"], gone["shared"]["line"]) == (
        "Desktop can't be reached.",
        "It was syncing this folder. If it no longer does, sync here.",
    )
    readonly = page_of(paired(replica.CLAIMED, claimed_by="desktop"),
                       shown(blocked=sync_app.READ_ONLY), NOW, ZONE)  # fmt: skip
    assert not readonly["shared"]["shown"] and not readonly["sending"]["shown"]
    assert sync_app.limit_text(2.5) == "2.5" and sync_app.limit_text(None) == ""


def test_a_shared_folders_claim_is_said_once_away_and_once_taken():
    """R20.20: the other sharer that can't be reached is said once while its claim stands, its
    connection coming and going; the claim taken as it said it syncs the folder no longer, once."""
    held = paired(replica.CLAIMED, claimed_by="desktop")
    away = paired(replica.CLAIMED, claimed_by="desktop", claim_away=True)
    mine, took = paired(), paired(took_from="desktop")
    told, heard = "", []
    before = None
    for after in (held, away, away, held, away, mine, held, away, took, took):
        words, told = sync_app.claim_said(before, after, told)
        heard.append(words)
        before = after
    gone = "Desktop was syncing this folder and can't be reached. To sync it here: Settings › Sync"
    now_here = "Desktop no longer syncs this folder: this computer does now"
    assert heard == ["", gone, "", "", "", "", "", gone, now_here, ""]


def test_the_song_that_stopped_is_the_one_playing_before_another_or_none():
    """A8.17: the song that stopped playing, its changes set aside tried again."""
    assert sync_app.stopped_playing("a.flac", "b.flac") == "a.flac"
    assert sync_app.stopped_playing("a.flac", "") == "a.flac"
    assert sync_app.stopped_playing("", "b.flac") == ""
    assert sync_app.stopped_playing("a.flac", "a.flac") == ""


# ---------- the bridge, over a fake engine ----------


class Journal:
    """What the bridge logs a color through: each Wrote, and a Logged as the journal's."""

    def __init__(self, stopped=""):
        self.logged, self.stopped = [], stopped

    def log(self, wrote):
        self.logged += list(wrote)
        return journal.Logged(stopped=self.stopped)


def test_pause_and_the_limit_are_kept_given_to_the_engine_and_made_with_it(bridge):  # noqa: F811
    """R20.19 ("a pause lasts across restarts"), A8.19: Pause sync and Resume, the limit's menu
    and its number, each kept in the shared settings' `sync` group and given to the engine; an
    engine made later is made paused, at the limit; a number that can't be one says why."""
    bridge.setPaused(True)
    bridge.setLimit("2.5")
    assert {"paused": True} in bridge.kept and {"limit": 2.5} in bridge.kept
    bridge.setOn(True)
    made = bridge.maker.made[0]
    assert (made.config.paused, made.config.limit) == (True, 2.5)
    bridge.setPaused(True)  # as it is: nothing asked
    bridge.setPaused(False)
    bridge.setLimit("fast")
    assert bridge.property("pageShown")["limit"]["error"] == "A number of MB/s above 0, such as 5"
    bridge.setLimitUnit("Off")
    bridge.setLimitUnit("MB/s")  # the number last kept
    bridge.setLimitUnit("Off")
    bridge.setLimit("7")
    assert [c for c in made.calls if c[0] in ("set_paused", "set_limit")] == [
        ("set_paused", False), ("set_limit", None), ("set_limit", 2.5), ("set_limit", None),
        ("set_limit", 7.0),
    ]  # fmt: skip
    assert bridge.config.limit == 7.0 and not bridge.config.paused


def test_mb_s_chosen_at_first_is_5_and_a_number_typed_while_off_is_taken(qapp):
    maker = Maker()
    b = Sync(settings.Sync(on=True), "Studio-PC", maker, clock=FakeClock(NOW))
    try:
        b.setLimitUnit("MB/s")
        assert b.config.limit == sync_app.LIMIT_DEFAULT
        b.setLimitUnit("Off")
        b._typed(limit="3")
        b.setLimitUnit("MB/s")
        assert b.config.limit == 3.0
        b.setLimitUnit("Kb/s")  # none of the menu's: nothing
        assert b.config.limit == 3.0
    finally:
        b.close()


def test_sync_from_here_the_folders_calls_and_the_names_reach_the_engine(bridge):  # noqa: F811
    """R20.20, A8.17, A8.19: Sync here; each scan of the folder ended; the song
    that stopped playing; Retry; the cluster's names for Change history; nothing before the
    engine is made."""
    bridge.syncFromHere()
    bridge.scanned()
    bridge.playing("a.flac")
    bridge.retry(["a.flac"])
    bridge.setOn(True)
    made = bridge.maker.made[0]
    bridge.syncFromHere()
    bridge.scanned()
    bridge.playing("b.flac")
    bridge.playing("")
    bridge.retry()
    assert made.calls[-5:] == [
        ("sync_from_here",), ("scan",), ("stopped_playing", "a.flac"),
        ("stopped_playing", "b.flac"), ("retry", ()),
    ]  # fmt: skip
    bridge._take(paired(replica.SYNCED))
    assert bridge.member_names()["laptop"] == "Laptop"
    assert bridge.runs_paired()


def test_a_color_picked_is_a_color_entry_of_the_log_naming_the_computer(qapp):
    """R20.12, A8.19: a color picked logs a `colour` entry naming the member and the palette's
    color, which reaches every copy; nothing while the library isn't paired, for a place outside
    the palette, or without the journal."""
    logged = Journal()
    b = Sync(settings.Sync(on=True), "Studio-PC", Maker(), journal_=logged)
    try:
        b.setColor("Laptop", 4)  # not paired yet
        b._take(paired(replica.SYNCED))
        b.setColor("Laptop", 4)
        b.setColor("laptop", 8)
        b.setColor("", 1)
        assert logged.logged == [
            journal.Wrote(logs.COLOR, {"computer": "laptop", "colour": "pink"})
        ]
        logged.stopped = "the log is full"
        b.setColor("desktop", 0)  # logged as far as it could be, and said in the App log
    finally:
        b.close()
    none = Sync(settings.Sync(on=True), "Studio-PC", Maker())
    none._take(paired(replica.SYNCED))
    none.setColor("laptop", 1)  # no journal: nothing
    none.close()


def test_the_peak_follows_each_state_from_the_engine(bridge):  # noqa: F811
    """R20.7: the card's "of 8,310" is the most files seen left since they began coming."""
    bridge.setOn(True)
    fill = folder(files_left=10, receiving=("desktop",))
    bridge._take(paired(replica.RECEIVING, fill))
    bridge._take(paired(replica.RECEIVING, replace(fill, files_left=4)))
    assert bridge.card()["tip"].startswith("Receiving from Desktop: 6 of 10 songs")
    assert bridge.card()["progress"] == pytest.approx(0.6)
    assert not bridge.card()["pinned"]


def test_the_trays_pause_sync_shows_once_sync_runs_and_asks_the_bridge():
    """R20.8, R20.19: Pause sync / Resume shows once sync runs in a paired library, Resume while
    paused; chosen, it asks."""
    t = tray.Tray()
    asked = []
    t.pauseAsked.connect(lambda: asked.append(1))
    t.act(tray.PAUSE)  # hidden: nothing
    t.set_sync(True, False)
    assert [i["text"] for i in t.property("menu") if i["visible"]] == [
        "Open", "Play", "Pause sync", "Quit"
    ]  # fmt: skip
    t.act(tray.PAUSE)
    t.set_sync(True, True)
    assert [i["text"] for i in t.property("menu")][2] == "Resume"
    t.set_sync(True, True)  # as it is
    assert asked == [1]


# ---------- the app's wiring ----------


def test_the_real_engine_is_given_the_folders_side(tmp_path):
    """A8.19: the engine is made with the app's journal, the trash, the tags' writer, whether the
    history is kept and a fill's plan's taker, as given."""
    calls = []
    made = sync_app.engine_maker(
        str(tmp_path), "id", None, finder=lambda: None, journal=None,
        history_on=lambda: calls.append(1) or False,
    )  # fmt: skip
    e = made(engine.Config(), lambda s: None, lambda: None)
    assert isinstance(e, engine.Engine)
    assert e._history_on() is False and calls == [1]


def test_the_write_options_are_the_roots_tags_settings_as_they_are_now(tmp_path):
    """R4.7.1, R4.7.2, R10.4.1: sync's writes of tags take the ID3 version, the modification times
    and the rating scale Settings has now."""
    from musikata import app

    class Live:
        class root:  # noqa: N801
            tags = settings.RootTags(id3_version="2.3", keep_modified_times=True)

    got = app.write_options(Live)  # type: ignore[arg-type]
    assert got == {"id3_version": "2.3", "keep_mtime": True,
                   "rating_scale": settings.RootTags().rating_scale}  # fmt: skip


def test_the_apps_engine_is_given_the_folders_side_with_the_roots_settings(tmp_path, qapp):
    """A8.19, R13.3, R4.7.2: the engine the app makes for its root is given the app's journal,
    the system's trash, the batch writer's tags written with the root's settings, and whether the
    root's history is kept, as Settings has it when asked."""
    from concurrent.futures import ThreadPoolExecutor

    from fakes import FakeEngine

    from musikata import app
    from musikata_core import art

    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    try:
        made = s.sync._make(engine.Config(), lambda state: None, lambda: None)
        assert isinstance(made, engine.Engine)
        assert made.journal is s.sync.journal is s.changes.journal
        assert made._trash is art.to_trash_at and made._write_tags is not None
        assert made._history_on() is True
        assert made._index is s.index and made._held() == ()  # R2.10.1's held songs: none
        s.prefs.set("tags.history", False)
        assert made._history_on() is False
    finally:
        s.close()


@pytest.mark.slow
def test_the_apps_scans_and_songs_and_the_tray_reach_sync(shell, qtbot):  # noqa: F811
    """A8.19, A8.17: a scan of the folder ended reaches the engine; the song that stopped playing
    too; the history's lines name the cluster's computers."""
    b = shell.sync
    b.setOn(True)
    made = b._make.made[0]
    shell.library.rescan()
    qtbot.waitUntil(lambda: ("scan",) in made.calls, timeout=WAIT)
    shell.player.nowPlaying.emit("A/B/01 C.flac")
    shell.player.nowPlaying.emit("")
    assert ("stopped_playing", "A/B/01 C.flac") in made.calls
    b._take(paired(replica.SYNCED))
    assert shell.changes._members["laptop"] == "Laptop"


# ---------- in the window ----------


S06_PAUSED = paired(
    replica.PAUSED,
    folder(paused=True, lines=(line("desktop", connected=False), line("laptop", far=True))),
    copies=[a_copy("Desktop", seen=NOW - timedelta(days=2), computer="desktop"),
            a_copy("Laptop", Presence.ONLINE, computer="laptop"),
            a_copy("Media-PC", Presence.ONLINE, computer="media-pc", clock_off=True,
                   offset_ms=3 * 3600_000)],
    colors=(("desktop", "blue"),),
)  # fmt: skip


@pytest.mark.slow
def test_the_pages_new_rows_draw_and_do_what_they_say(shell, qtbot, qtlog):  # noqa: F811
    """S06, R20.19, R20.20: Sending and receiving paused and running, the speed limit at 5 MB/s,
    and the shared folder, in both themes at the mockups' size and the design point, every text
    in its box; Pause and Resume, the limit typed, Sync here and a color picked
    reach the bridge."""
    open_sync(shell, qtbot)
    b = shell.sync
    b.journal = Journal()
    b.setOn(True)
    made = b._make.made[0]
    states = {
        "paused": (S06_PAUSED, dict(paused=True, limit=5.0)),
        "sending": (paired(replica.SENDING, folder(lines=(line(to_send=12),))), {}),
        "claimed": (
            paired(replica.CLAIMED, folder(away=("Audiobooks",)), claimed_by="desktop"),
            {},
        ),  # fmt: skip
    }
    for theme in ("dark", "light"):
        shell.prefs.setTheme(theme)
        for size in (tour.SHOT, tour.DESIGN):
            shell.window.resize(*size)
            qtbot.waitUntil(
                lambda s=size: (shell.window.width(), shell.window.height()) == s, timeout=WAIT
            )
            for name, (given, config) in states.items():
                b._shown = replace(b._shown, config=replace(settings.Sync(on=True), **config))
                b._state = given
                b.changed.emit()
                settle(shell, qtbot)
                assert layout.faults(shell.window) == [], (theme, size, name)
    b._take(S06_PAUSED)
    b._shown = replace(b._shown, config=replace(b.config, paused=True))
    b.changed.emit()
    settle(shell, qtbot)
    for name in ("sendingRow", "limitRow", "syncPause", "syncLimit", "syncLimitUnit"):
        assert find(shell, name).isVisible(), name
    assert not find(shell, "sharedRow").isVisible()
    assert (
        find(shell, "syncSendingLine")
        .property("text")
        .endswith("Resume carries on where it stopped.")
    )
    click(shell, find(shell, "syncPause"))
    qtbot.waitUntil(lambda: ("set_paused", False) in made.calls, timeout=WAIT)
    box = find(shell, "syncLimit")
    b.setLimitUnit("MB/s")
    settle(shell, qtbot)
    assert box.property("text") == "5"
    b._take(paired(replica.CLAIMED, claimed_by="desktop"))
    settle(shell, qtbot)
    assert "Synced by Desktop." in find(shell, "syncSharedLine").property("text")
    click(shell, find(shell, "syncFromHere"))
    qtbot.waitUntil(lambda: ("sync_from_here",) in made.calls, timeout=WAIT)
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


def test_the_page_reads_its_new_words_from_the_bridge_and_the_picker_sets_a_color():
    """QML only lays out (coding.md, "QML"): the rows' words are the bridge's; a swatch opens the
    picker, its colors named in their tooltips, the one chosen checked, a click setting the
    color through the bridge; the card's line as long as the songs have got."""
    page = tree.qml("SyncPage.qml")
    for word in ("page.shown.sending.line", "page.shown.sending.button", "page.shown.limit.units",
                 "page.shown.limit.text", "page.shown.shared.lead", "page.shown.shared.tip",
                 "page.shown.palette[choice.index]", "page.sync.setColor(picker.computer",
                 "page.sync.setPaused(", "page.sync.setLimit(text)", "page.sync.setLimitUnit(",
                 "page.sync.syncFromHere()", "copyRow.modelData.behind"):  # fmt: skip
        assert word in page, word
    side = tree.qml("Sidebar.qml")
    assert "syncIcon.look.progress" in side and "syncIcon.look.pinned" in side


@pytest.mark.slow
def test_the_cards_line_is_as_long_as_the_songs_have_got_and_its_tooltip_pinned(shell, qtbot):  # noqa: F811
    """R20.7, L39: the green line along the card's foot while songs move, as long as they have
    got; gone once they stop; the tour shows the tooltip without the pointer."""
    settle(shell, qtbot)
    b = shell.sync
    b.setOn(True)
    fill = folder(files_left=10, bytes_left=GB, receiving=("desktop",))
    b._take(paired(replica.RECEIVING, fill))
    b._take(paired(replica.RECEIVING, replace(fill, files_left=5)))
    bar, icon = find(shell, "rootSyncLine"), find(shell, "rootSync")
    qtbot.waitUntil(lambda: bar.isVisible(), timeout=WAIT)
    whole = icon.parentItem().width() - 2
    assert bar.width() == pytest.approx(whole * 0.5, abs=1)
    b.go(paired(replica.RECEIVING, fill), tip=True, peak=Peak(files=20))
    settle(shell, qtbot)
    assert b.card()["pinned"] and bar.width() == pytest.approx(whole * 0.5, abs=1)
    b._pinned = False
    b._take(paired(replica.SYNCED))
    qtbot.waitUntil(lambda: not bar.isVisible(), timeout=WAIT)


# ---------- the tour's screens (S06, its inset, L39, X11, X12) ----------


def test_the_tours_syncing_screens_draw_what_their_mockups_draw(bridge):  # noqa: F811
    """A1.6, S06, L39: S06 paused at 5 MB/s, Attic-PC too far behind, Garage-PC a newer version,
    Desktop's color set; its inset on Den-PC, Synced by Studio-PC with Sync here;
    L39's card filling from Desktop, its tooltip shown."""
    bridge.go(*tour.sync_shown("S06", NOW), **tour.sync_going("S06"))
    page = bridge.property("pageShown")
    assert (page["sending"]["lead"], page["sending"]["button"]) == ("Paused.", "Resume")
    assert (page["limit"]["unit"], page["limit"]["text"]) == ("MB/s", "5")
    by = {c["name"]: c for c in page["copies"]}
    assert by["Attic-PC"]["detail"] == sync_app.FAR_TEXT
    assert by["Garage-PC"]["detail"].startswith("Garage-PC has a newer version")
    assert by["Desktop"]["color"] == sync_app.COLORS.index("blue")
    assert bridge.card()["tip"] == "Paused" and bridge.card()["tone"] == "faint"
    bridge.go(*tour.sync_shown("S06-shared", NOW))
    page = bridge.property("pageShown")
    assert page["shared"]["lead"] == "Synced by Studio-PC." and page["name"] == "Den-PC"
    assert bridge.card()["tip"] == "Synced by Studio-PC"
    bridge.go(*tour.sync_shown("L39", NOW), **tour.sync_going("L39"))
    shown_card = bridge.card()
    assert shown_card["tip"] == "Receiving from Desktop: 1,204 of 8,310 songs · 41.0 GB to go"
    assert shown_card["pinned"] and shown_card["moving"]
    assert shown_card["progress"] == pytest.approx(1204 / 8310)
    assert tour.sync_going("S09") == {}
    assert bridge.maker.made == []


def test_the_tours_change_history_draws_x11s_entries_and_x12s_question(qapp):
    """A1.6, X11, X12: the received batch named by its sender, the scan's finds, the choice that
    wrote no file, this computer's save and yesterday's batch undone; X12's question over them."""
    from musikata import history as history_bridge

    shown_ = tour.history_shown("X11", NOW)
    rows = history_bridge.view_rows(shown_["rows"], shown_["undone"], NOW, None, "Desktop",
                                    shown_["names"], ZONE)  # fmt: skip
    entries = [(r["text"], r["line"].split(" · ", 1)[1]) for r in rows if r["kind"] == "entry"]
    assert entries == [
        ("From Laptop: tags of 12 songs, 3 songs added", "Laptop · 15 files"),
        ("Found on Desktop: 3 songs added", "Desktop · 3 files"),
        ("Kept 2018 for Year of Small Hours", "Desktop · 0 files"),
        ("Edited tags", "Desktop · 2 files"),
        ("From Media-PC: ratings of 4 songs", "Media-PC · 4 files"),
    ]
    files = [r["fields"] for r in rows if r["kind"] == "file"]
    assert files[:2] == ["Year, Genre", "Added"]
    assert tour.history_shown("X11", NOW)["question"] == {}
    question = tour.history_shown("X12", NOW)["question"]
    assert question["title"] == "Remove the 3 songs Laptop added?"
    assert [x["file"] for x in question["lines"]] == [
        "07 Lanternlight.flac", "08 Undertow.flac", "09 Low Tide Lights.flac"
    ]  # fmt: skip
    assert tour.history_shown("X03", NOW) is None


def test_other_copies_dismissals_are_handed_on_once_each_time_they_change(qapp):
    """R20.24: to Needs attention (`dismissing`), which tells the engine those it took."""
    sync = Sync(settings.Sync(), "Laptop", lambda *a: None)
    told = []
    sync.dismissing.connect(told.append)
    sync.took({"k": True})  # with no engine: nothing
    for waiting in ((("k", True),), (("k", True),), ()):
        sync.go(paired(folder_=folder(dismissals=waiting)), "Laptop")
    assert told == [{"k": True}, {}]
    sync.close()
