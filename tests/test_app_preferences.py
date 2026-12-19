"""The Settings dialog (src/musikata/preferences.py, SettingsDialog.qml; R13, S01-settings-tags,
R6.6's ⋮ › Settings… and Theme): its rows and what a change writes as plain functions; the bridge
over stand-in hooks, each change in effect at once and kept in its file; and the dialog in the
window, opened by Ctrl+, and the ⋮ menu, its changes reaching what they change: the next save's
ID3 version, the history, the sort keys, the playlists, the folders skipped, the theme, the tints,
the device and ReplayGain.

Why: a setting that is shown but not read, read but not kept, kept in the wrong file, or kept but
taking effect only at the next start breaks R13.1's "changes take effect at once" in front of the
user; and a file rewritten with a value it couldn't use, or over a newer MusiKata's, loses what
another computer wrote (R13.9, A2.10)."""

import json
import logging
import os
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import tree
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtQml import QQmlProperty
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, layout, palettes, preferences, scaling, tour
from musikata.miniplayer import MARGIN
from musikata.preferences import ROOT, SHARED, Change, Hooks, Preferences, State
from musikata_core import albums, db, nowplaying, settings
from musikata_core import folders as index_folders
from musikata_core.genres import BUILT_IN as BUILT_IN_GENRES


def state(**root_groups):
    """A State over a root's settings.json of `root_groups`."""
    found = settings.parse_root(json.dumps({"format": 1, **root_groups}))
    return State(found, settings.shared_values(settings.Shared()), "/home/ana/Music", "/home/ana")


def row(group, key, s=None):
    return next(r for r in preferences.rows_of(group, s or state()) if r["key"] == key)


# ---------- the rows (R13.2 to R13.8, R13.10, R13.11) ----------


def test_the_groups_are_s01s_in_its_order_and_each_row_has_a_name_a_line_and_a_control():
    assert [n for _, n, _ in preferences.GROUPS] == [
        "General", "Tags", "Path patterns", "Album art", "Playlists", "Playback", "Appearance",
        "Online", "Lyrics", "Sync",
    ]  # fmt: skip
    kinds = {"choice", "switch", "number", "text", "list", "buttons", "menu", "palette"}
    for group, _, _ in preferences.GROUPS:
        rows = preferences.rows_of(group, state())
        assert rows or group == "sync", group  # Sync's page is its own (musikata.sync)
        for r in rows:
            assert r["name"] and r["about"] and r["kind"] in kinds and r["file"] in (ROOT, SHARED)


def test_tags_are_s01s_rows_with_r13_3s_defaults():
    rows = preferences.rows_of("tags", state())
    assert [r["name"] for r in rows] == [
        "ID3 version for MP3", "Write ratings into the files", "Rating scale in files",
        "Keep a history of tag changes", "Days the history keeps a save", "Genre list",
        "Articles skipped when sorting", "Leave file modification times alone",
    ]  # fmt: skip
    values = {r["key"]: r.get("value") for r in rows}
    assert values["tags.id3_version"] == "2.4" and values["tags.write_ratings"] is True
    assert values["tags.rating_scale"] == "windows-media" and values["tags.history"] is True
    assert values["tags.history_days"] == 90 and values["tags.keep_modified_times"] is False
    assert [o["label"] for o in row("tags", "tags.rating_scale")["options"]] == [
        "Windows Media", "MusiKata"]  # fmt: skip
    assert [i["text"] for i in row("tags", "tags.articles")["items"]] == ["The", "A", "An"]
    assert row("tags", "tags.history")["about"].endswith("for 90 days.")
    off = state(tags={"history": False, "history_days": 30})
    assert not row("tags", "tags.history_days", off)["enabled"]
    assert row("tags", "tags.history", off)["about"].endswith("for 30 days.")


def test_every_group_says_which_file_its_rows_are_in_and_general_says_it_row_by_row():
    """R13.9: General holds the configured root and Watch (shared) beside the folders to skip
    (the root's own), then the two switches of R20.8 (shared); every other group is one file's.
    With no music folder General still says it row by row, as S04 draws it."""
    s = state()
    files = {g: preferences.file_of(g, s) for g, _, _ in preferences.GROUPS}
    assert files == {
        "general": "", "tags": ROOT, "patterns": ROOT, "art": ROOT, "playlists": ROOT,
        "playback": SHARED, "appearance": SHARED, "online": SHARED, "lyrics": ROOT,
        "sync": SHARED,
    }  # fmt: skip
    assert [r["file"] for r in preferences.rows_of("general", s)] == [
        SHARED, SHARED, ROOT, SHARED, SHARED]  # fmt: skip
    assert preferences.file_of("general", no_folder()) == ""
    assert preferences.pill_of(ROOT) == {"label": "Root", "tip": preferences.PILLS[ROOT][1],
                                         "tone": "quiet"}  # fmt: skip
    assert preferences.pill_of(SHARED)["label"] == "Shared"
    assert preferences.pill_of("") == {"label": "", "tip": "", "tone": ""}
    assert preferences.pill_of(ROOT, "it can't be written") == {
        "label": "Read-only", "tip": "it can't be written", "tone": "warn"}  # fmt: skip
    assert all(len(p[0].split()) == 1 for p in preferences.PILLS.values())  # one word (Chip.qml)


def test_text_sizes_row_offers_its_steps():
    """R13.8: 80, 90, 100, 110, 125, 150, 175 and 200 %, a choice; no size between them is taken."""
    row = {r["key"]: r for r in preferences.rows_of("appearance", state())}["appearance.text_size"]
    assert row["kind"] == "choice" and row["value"] == 100
    assert [o["label"] for o in row["options"]] == [
        "80 %", "90 %", "100 %", "110 %", "125 %", "150 %", "175 %", "200 %"
    ]  # fmt: skip
    assert isinstance(preferences.change("appearance.text_size", 120, state()), str)  # why not
    assert not isinstance(preferences.change("appearance.text_size", 175, state()), str)


def test_cymatic_sand_is_a_row_under_analyzer_speed_offering_the_three_its_gear_does(qapp):
    """R13.8, R11.6.3 (S05): Cymatic sand, Fine, Medium or Coarse, Medium to start, under Analyzer
    speed, its tooltip saying it is Now Playing's Cymatic's; kept in the shared settings'
    appearance as the gear keeps it; a change made elsewhere (the gear) shown in it, not kept
    again."""
    rows = preferences.rows_of("appearance", state())
    keys = [r["key"] for r in rows]
    assert keys.index("appearance.cymatic_sand") == keys.index("appearance.analyzer_seconds") + 1
    r = row("appearance", "appearance.cymatic_sand")
    assert (r["name"], r["kind"], r["file"], r["value"], r["later"]) == (
        "Cymatic sand", "choice", SHARED, "medium", "")  # fmt: skip
    assert [(o["value"], o["label"]) for o in r["options"]] == [
        ("fine", "Fine"), ("medium", "Medium"), ("coarse", "Coarse")]  # fmt: skip
    assert [o["value"] for o in r["options"]] == list(settings.CYMATIC_SANDS)
    assert "Now Playing's Cymatic" in r["tip"]
    assert preferences.change("appearance.cymatic_sand", "coarse", state()) == Change(
        SHARED, "appearance", {"cymatic_sand": "coarse"})  # fmt: skip
    assert preferences.change("appearance.cymatic_sand", "gravel", state()) == (
        "One of Fine, Medium, Coarse")  # fmt: skip
    seen = []
    prefs = Preferences(state(), Hooks(shared_changed=lambda g, f: seen.append((g, dict(f)))))
    prefs.follow("appearance", {"cymatic_sand": "fine", "analyzer_bands": 96})
    shown = {x["key"]: x for x in preferences.rows_of("appearance", prefs.state)}
    assert shown["appearance.cymatic_sand"]["value"] == "fine" and seen == []  # not kept again
    prefs.follow("appearance", {"cymatic_sand": "fine"})  # the same: nothing
    prefs.set("appearance.cymatic_sand", "coarse")
    assert seen == [("appearance", {"cymatic_sand": "coarse"})]
    choice = tree.qml("SettingsDialog.qml")
    assert 'modelData.tip || segments.of.tip || ""' in choice


def test_cycle_pattern_and_cymatic_cycle_are_rows_beside_cymatic_sand(qapp):
    """R13.8, R11.6.5: Cycle pattern, a switch, off to start, the same setting as Cymatic's gear's
    check item; then Cymatic cycle, 10, 15, 30 or 60 seconds, 15 to start, set only here; both
    kept in the shared settings' appearance; a change made on the gear shown, not kept again."""
    keys = [r["key"] for r in preferences.rows_of("appearance", state())]
    sand = keys.index("appearance.cymatic_sand")
    assert keys[sand + 1 : sand + 3] == [
        "appearance.cymatic_cycle", "appearance.cymatic_cycle_seconds"]  # fmt: skip
    r = row("appearance", "appearance.cymatic_cycle")
    assert (r["name"], r["kind"], r["file"], r["value"], r["later"]) == (
        "Cycle pattern", "switch", SHARED, False, "")  # fmt: skip
    assert "gear" in r["tip"] and "Radial cymatic" in r["tip"]
    every = row("appearance", "appearance.cymatic_cycle_seconds")
    assert (every["name"], every["kind"], every["file"], every["value"], every["later"]) == (
        "Cymatic cycle", "choice", SHARED, 15, "")  # fmt: skip
    assert [(o["value"], o["label"]) for o in every["options"]] == [
        (10, "10 s"), (15, "15 s"), (30, "30 s"), (60, "60 s")]  # fmt: skip
    assert len(r["name"].split()) <= 2 and len(every["name"].split()) <= 2
    assert "MusiKata" not in r["about"] + r["tip"] + every["about"]
    assert preferences.change("appearance.cymatic_cycle", True, state()) == Change(
        SHARED, "appearance", {"cymatic_cycle": True})  # fmt: skip
    assert preferences.change("appearance.cymatic_cycle", "on", state()) == "On or off"
    assert preferences.change("appearance.cymatic_cycle_seconds", 30.0, state()) == Change(
        SHARED, "appearance", {"cymatic_cycle_seconds": 30})  # fmt: skip
    assert preferences.change("appearance.cymatic_cycle_seconds", 20, state()) == (
        "One of 10 s, 15 s, 30 s, 60 s")  # fmt: skip
    seen = []
    prefs = Preferences(state(), Hooks(shared_changed=lambda g, f: seen.append((g, dict(f)))))
    prefs.follow("appearance", {"cymatic_cycle": True, "cymatic_cycle_seconds": 15})
    shown = {x["key"]: x for x in preferences.rows_of("appearance", prefs.state)}
    assert shown["appearance.cymatic_cycle"]["value"] is True and seen == []  # not kept again
    prefs.set("appearance.cymatic_cycle_seconds", 60)
    prefs.set("appearance.cymatic_cycle", False)
    assert seen == [("appearance", {"cymatic_cycle_seconds": 60}),
                    ("appearance", {"cymatic_cycle": False})]  # fmt: skip


def test_the_colour_palette_is_a_row_of_cards_under_theme_ember_to_start():
    """R6.2.3, R13.8, #218: the seventeen palettes, a card each, kept in the shared settings."""
    keys = [r["key"] for r in preferences.rows_of("appearance", state())]
    assert keys[:2] == ["appearance.theme", "appearance.palette"]
    r = row("appearance", "appearance.palette")
    assert (r["name"], r["kind"], r["file"], r["value"], r["later"], r["wide"]) == (
        "Color palette", "palette", SHARED, "ember", "", True)  # fmt: skip
    assert r["options"] == palettes.cards()
    assert preferences.change("appearance.palette", "volt", state()) == Change(
        SHARED, "appearance", {"palette": "volt"})  # fmt: skip
    assert preferences.change("appearance.palette", "dusk", state()).startswith("One of Ember, Ne")


def test_rotate_palette_is_a_row_under_the_cards_with_how_often_and_how_the_next_is_picked():
    """R6.2.4, R13.8: Never, Hourly or Daily, Never to start; beside it Random or Cycle, Random to
    start, dimmed and not to be changed while it is Never."""
    keys = [r["key"] for r in preferences.rows_of("appearance", state())]
    assert keys[1:3] == ["appearance.palette", "appearance.palette_rotate"]
    r = row("appearance", "appearance.palette_rotate")
    assert (r["name"], r["kind"], r["file"], r["value"]) == (
        "Rotate palette", "choice", SHARED, "never")  # fmt: skip
    assert [(o["value"], o["label"]) for o in r["options"]] == [
        ("never", "Never"), ("hourly", "Hourly"), ("daily", "Daily")]  # fmt: skip
    assert [o["value"] for o in r["options"]] == list(settings.PALETTE_ROTATES)
    then = r["second"]
    assert (then["key"], then["value"], then["enabled"]) == (
        "appearance.palette_next", "random", False)  # fmt: skip
    assert [(o["value"], o["label"]) for o in then["options"]] == [
        ("random", "Random"), ("cycle", "Cycle")]  # fmt: skip
    assert [o["value"] for o in then["options"]] == list(settings.PALETTE_NEXTS)
    assert all(o["tip"] for o in [*r["options"][1:], *then["options"]])
    assert preferences.change("appearance.palette_next", "cycle", state()) == (
        "This can't be changed now")  # fmt: skip
    found = preferences.change("appearance.palette_rotate", "hourly", state())
    assert found == Change(SHARED, "appearance", {"palette_rotate": "hourly"})
    turning = preferences.applied(state(), found)
    assert row("appearance", "appearance.palette_rotate", turning)["second"]["enabled"]
    assert preferences.change("appearance.palette_next", "cycle", turning) == Change(
        SHARED, "appearance", {"palette_next": "cycle"})  # fmt: skip
    assert preferences.change("appearance.palette_rotate", "weekly", state()) == (
        "One of Never, Hourly, Daily")  # fmt: skip


def test_a_root_whose_settings_cant_be_changed_shows_them_unchanged_and_says_why():
    """R1.5.2, A2.10."""
    assert "can't be written" in preferences.locked_text("~/usb", False, False)
    assert "newer MusiKata" in preferences.locked_text("~/usb", True, True)
    assert preferences.locked_text("~/usb", True, False) == ""
    s = replace(state(), locked="it can't be written")
    assert not any(r["enabled"] for r in preferences.rows_of("tags", s))
    assert all(r["enabled"] for r in preferences.rows_of("playback", s))
    assert preferences.change("tags.history", False, s) == "it can't be written"
    assert preferences.listed("tags.articles", "add", -1, "Die", s) == "it can't be written"


def test_text_size_works_now_reduce_motion_is_kept_for_later_and_onlines_rows_work():
    """R13.8: Text size takes effect (R18.3: no Later pill), and Reduce motion is kept and shown,
    its effect R18.5's, later; R13.10: Online's switches are kept and nothing of it waits on a
    later version, so the group has no note and no row a Later pill: checking for updates is built
    (R1.9). Allow online lookups says what it gates, which isn't the update check."""
    look = {r["key"]: r for r in preferences.rows_of("appearance", state())}
    assert not look["appearance.text_size"]["later"] and look["appearance.reduce_motion"]["later"]
    assert not look["appearance.theme"]["later"] and not look["appearance.tint"]["later"]
    online = preferences.rows_of("online", state())
    assert [r["name"] for r in online] == [
        "Allow online lookups", "MusicBrainz", "Cover Art Archive", "AcoustID", "LRCLIB",
        "Save MusicBrainz ids in tags", "Clear lookup cache", "Check for updates weekly",
    ]  # fmt: skip
    assert all(not r["enabled"] for r in online[1:5])  # each service under Allow, while it's off
    assert "0 bytes" in online[6]["about"]
    assert "online" not in preferences.NOTES and not any(r["later"] for r in online)
    assert "never goes online" not in online[0]["about"] and "looked up" in online[0]["about"]
    assert (
        online[7]["about"] == "Asks GitHub for MusiKata's latest release, and sends nothing else."
    )


def test_only_rows_whose_effect_isnt_built_carry_the_later_pill():
    """Every row of every group is built but Reduce motion, whose effect is R18.5's, out of the
    first release (#123): it alone carries the one-word Later pill, the detail in its tooltip
    (Chip.qml's tip), and every other row none."""
    later = {
        r["key"]: r["later"]
        for group, _name, _icon in preferences.GROUPS
        for r in preferences.rows_of(group, state())
        if r["later"]
    }
    assert later == {"appearance.reduce_motion": preferences.LATER_TIP}
    pill = tree.qml_item(tree.qml("SettingsDialog.qml"), "later_")
    assert 'label: qsTr("Later")' in pill and "tip: row.modelData.later" in pill
    assert 'visible: row.modelData.later !== ""' in pill


def test_the_device_menu_offers_the_default_each_output_and_a_chosen_one_gone():
    """R7.7, R13.7."""
    outputs = (("pa:1", "Speakers"), ("pa:2", "USB DAC"))
    assert preferences.device_options(outputs, None) == [
        {"value": "", "label": "System default"}, {"value": "pa:1", "label": "Speakers"},
        {"value": "pa:2", "label": "USB DAC"},
    ]  # fmt: skip
    gone = preferences.device_options(outputs, "pa:9")
    assert gone[-1] == {"value": "pa:9", "label": "pa:9 (not connected)"}
    s = replace(state(), devices=outputs)
    assert row("playback", "playback.device", s)["value"] == ""


def test_the_folders_to_skip_are_the_settings_then_those_a_musikataignore_keeps_out():
    s = replace(state(skip=["_Incoming"]), ignored=("Old", "_Incoming"))
    items = preferences.skipped_items(s)
    assert [(i["text"], i["source"]) for i in items] == [("_Incoming", "skip"), ("Old", "ignore")]
    assert items[1]["tip"].startswith("Excluded")


def test_what_is_typed_is_checked_as_r3_2_r12_1_r13_5_and_r8_1_say():
    assert preferences.pattern_problem("") == "" and preferences.layout_problem(" ") == ""
    assert "token" in preferences.pattern_problem("{artist}/{albm}")
    assert "names nothing" in preferences.layout_problem("{*}/{title}")
    assert preferences.folder_problem("Lists/Mine") == ""
    assert "under the music folder" in preferences.folder_problem("/etc")
    s = replace(state(), typed={"patterns.organize": "{albumartist", "album_art.file_name": "x"})
    assert "brace" in row("patterns", "patterns.organize", s)["error"]
    assert row("patterns", "patterns.organize", s)["value"] == "{albumartist"
    assert ".jpg" in row("art", "album_art.file_name", s)["error"]


def test_the_layouts_example_is_where_it_puts_a_song_of_the_library(tmp_path):
    index = db.Index(str(tmp_path / "musikata.db"))
    try:
        c = index.read()
        assert preferences.example_of(c, "") == ""  # an empty library
        fill(index, [{"path": "x/04 Signal Fires.flac", "title": "Signal Fires",
                      "artist": "Lumen Drift", "album": "Glass Harbor", "track": 4,
                      "year": 2022}])  # fmt: skip
        assert (
            preferences.example_of(c, "")
            == "Lumen Drift/2022 - Glass Harbor/04 - Signal Fires.flac"
        )
        assert preferences.example_of(c, "{artist}/{title}") == "Lumen Drift/Signal Fires.flac"
        assert preferences.example_of(c, "{albm}") == ""
    finally:
        index.close()


def test_the_theme_is_dark_unless_light_is_chosen_or_the_system_says_light():
    """R6.2: dark is the design target."""
    assert preferences.dark_of("dark", "light") and not preferences.dark_of("light", "dark")
    assert preferences.dark_of("system", "dark") and preferences.dark_of("system", "")
    assert not preferences.dark_of("system", "light")


# ---------- a change (what a row's control writes) ----------


@pytest.mark.parametrize(
    ("key", "value", "want"),
    [
        ("tags.id3_version", "2.3", Change(ROOT, "tags", {"id3_version": "2.3"})),
        ("tags.history", False, Change(ROOT, "tags", {"history": False})),
        ("tags.history_days", 30.0, Change(ROOT, "tags", {"history_days": 30})),
        ("album_art.embed_max", "800", Change(ROOT, "album_art", {"embed_max": 800})),
        ("album_art.file_name", " folder.jpg ", Change(ROOT, "album_art",
                                                      {"file_name": "folder.jpg"})),
        ("patterns.organize", "", Change(ROOT, "patterns", {"organize": None})),
        ("playlists.encoding", "m3u", Change(ROOT, "playlists", {"encoding": "m3u"})),
        ("lyrics.save", "both", Change(ROOT, "lyrics", {"save": "both"})),
        ("library.watch", False, Change(SHARED, "library", {"watch": False})),
        ("playback.device", "", Change(SHARED, "playback", {"device": None})),
        ("playback.replaygain_default", -9, Change(SHARED, "playback",
                                                   {"replaygain_default": -9.0})),
        ("appearance.analyzer_bands", 128.0, Change(SHARED, "appearance",
                                                    {"analyzer_bands": 128})),
        ("appearance.theme", "light", Change(SHARED, "appearance", {"theme": "light"})),
        ("online.check_updates", True, Change(SHARED, "online", {"check_updates": True})),
        ("tags.id3_version", "2.2", "One of 2.3, 2.4"),
        ("tags.history", "no", "On or off"),
        ("tags.history_days", 0, "From 1 to 3650 days"),
        ("tags.history_days", 1.5, "From 1 to 3650 days"),
        ("album_art.jpeg_quality", "high", "From 1 to 100"),
        ("album_art.jpeg_quality", True, "From 1 to 100"),
        ("album_art.file_name", "cover.png", "The cover is written as a JPEG: end it in .jpg"),
        ("playlists.folder", "../out", "A folder under the music folder, not hidden, such as"
                                       " Playlists"),
        ("appearance.analyzer_bands", True, "One of 48, 96, 128"),
        ("tags.genres", "x", "Genre list isn't set this way"),
        ("nothing.here", 1, "no such setting: nothing.here"),
    ],
)  # fmt: skip
def test_a_rows_change_writes_its_field_in_its_file_or_says_why_it_cant(key, value, want):
    assert preferences.change(key, value, state()) == want


def test_a_service_is_switched_on_its_own_once_lookups_are_allowed():
    allowed = preferences.applied(state(), Change(SHARED, "online", {"allowed": True}))
    got = preferences.change("online.services.lrclib", False, allowed)
    assert isinstance(got, Change) and got.fields["services"]["lrclib"] is False
    assert got.fields["services"]["musicbrainz"] is True
    assert preferences.change("online.services.lrclib", 0, allowed) == "On or off"


@pytest.mark.parametrize(
    ("key", "action", "index", "text", "want"),
    [
        ("tags.articles", "add", -1, " Die ", ("The", "A", "An", "Die")),
        ("tags.articles", "add", -1, "the", "the is in the list already"),
        ("tags.articles", "add", -1, "La Le", "One word, such as Die"),
        ("tags.articles", "remove", 0, "", ("A", "An")),
        ("tags.articles", "remove", 5, "", "No such item"),
        ("patterns.user", "add", -1, "{artist}/{title}", ("{artist}/{album}", "{title}",
                                                          "{artist}/{title}")),
        ("patterns.user", "add", -1, "", "Type a pattern"),
        ("patterns.user", "add", -1, "{artist}/{titl}", "{titl} isn't a token"),
        ("patterns.user", "add", -1, "{title}", "That pattern is in the list already"),
        ("patterns.user", "down", 0, "", ("{title}", "{artist}/{album}")),
        ("patterns.user", "up", 1, "", ("{title}", "{artist}/{album}")),
        ("patterns.user", "up", 0, "", "It can't move further"),
        ("skip", "add", -1, "_Incoming\\Unsorted/", ("Old", "_Incoming/Unsorted")),
        ("skip", "add", -1, "/etc", "A folder under the music folder, such as _Incoming/Unsorted"),
        ("skip", "add", -1, "Old", "Old is skipped already"),
        ("skip", "remove", 0, "", ()),
        ("skip", "sort", 0, "", "no such action: sort"),
        ("tags.genres", "add", -1, "x", "no such list: tags.genres"),
    ],
)  # fmt: skip
def test_a_lists_add_remove_and_moves_write_the_whole_list_or_say_why_not(
    key, action, index, text, want
):
    """R13.2, R13.3 (Add and remove), R13.4 (Add, reorder and remove, R3.2's errors)."""
    s = state(patterns={"user": ["{artist}/{album}", "{title}"]}, skip=["Old"])
    got = preferences.listed(key, action, index, text, s)
    if isinstance(want, str):
        assert got == want
    else:
        assert isinstance(got, Change) and got.file == ROOT and list(got.fields.values()) == [want]


def test_a_change_applied_is_the_file_as_it_would_read_and_the_shared_values_with_it():
    s = preferences.applied(state(), Change(ROOT, "tags", {"articles": ("Die",)}))
    assert s.root.tags.articles == ("Die",) and s.root.data["tags"] == {"articles": ["Die"]}
    s = preferences.applied(s, Change(ROOT, "", {"skip": ("A",)}))
    assert s.root.skip == ("A",) and s.root.tags.articles == ("Die",)
    s = preferences.applied(s, Change(SHARED, "appearance", {"tint": False}))
    assert s.shared["appearance"]["tint"] is False and s.shared["appearance"]["theme"] == "system"


def test_the_genre_lists_sheet_is_one_genre_a_line_the_built_in_one_until_set():
    """R9.6, R13.3."""
    assert preferences.genre_text(state()).splitlines() == list(BUILT_IN_GENRES)
    assert preferences.genre_text(state(tags={"genres": ["Rock", "Jazz"]})) == "Rock\nJazz"
    assert preferences.genres_of(" Rock \n\nJazz\nRock\n") == ("Rock", "Jazz")
    assert preferences.genres_of("\n".join(BUILT_IN_GENRES)) is None
    assert preferences.genres_of("") == ()
    assert preferences.same_of("Hip-Hop; Hip Hop, hiphop\nRock\n, ,") == (
        ("Hip-Hop", "Hip Hop", "hiphop"),)  # fmt: skip
    s = state(tags={"same_genres": [["Electronic", "Electronica"]]})
    assert preferences.same_text(s) == "Electronic, Electronica"


# ---------- the bridge over stand-in hooks ----------


class Seen:
    """Stand-in hooks: what each was given."""

    def __init__(self):
        self.root, self.kept, self.shared, self.unignored, self.calls = [], [], [], [], []

    def hooks(self, **more):
        return Hooks(
            root_changed=self.root.append, keep_root=self.kept.append,
            shared_changed=lambda g, f: self.shared.append((g, dict(f))),
            devices=lambda: [("pa:1", "Speakers")], ignored=lambda skip: ["Old"],
            unignore=self.unignored.append, example=lambda layout: f"e.g. {layout or 'default'}",
            rescan=lambda: self.calls.append("rescan"),
            equalizer=lambda: self.calls.append("equalizer"), **more,
        )  # fmt: skip


@pytest.fixture
def bridge(qapp):
    made = []

    def make(s=None, system=lambda: ""):
        seen = Seen()
        b = Preferences(s or state(), seen.hooks(), system)
        made.append(b)
        return b, seen

    yield make
    for b in made:
        b.shut()


def looked(b, qtbot):
    qtbot.waitUntil(lambda: b.state.ignored == ("Old",), timeout=WAIT)


def test_clear_lookup_cache_shows_its_size_found_as_it_opens_and_empties_it(qapp, qtbot):
    """R13.10, A7.7: the cache's size, found off the GUI thread as the dialog opens, in its
    row's line; Clear empties it there and says what it held, and a clear that fails says so."""
    held = [251_000]

    def clear():
        if held[0] < 0:
            raise OSError("the index is gone")
        was, held[0] = held[0], 0
        return was

    b = Preferences(state(), Seen().hooks(cache_size=lambda: held[0], clear_cache=clear))
    try:
        b.open()
        b.choose("online")
        qtbot.waitUntil(lambda: b.state.cache == 251_000, timeout=WAIT)
        cache = next(r for r in b.property("rows") if r["key"] == "online.cache")
        assert cache["about"] == "Answers kept to save asking again: 251 KB."
        b.act("online.cache", "clear")
        qtbot.waitUntil(lambda: b.property("message") == "Cleared 251 KB of lookups", timeout=WAIT)
        assert b.state.cache == 0 and held == [0]
        b.act("online.cache", "clear")
        qtbot.waitUntil(lambda: b.property("message") == preferences.EMPTY_CACHE, timeout=WAIT)
        held[0] = -1
        b.act("online.cache", "clear")
        qtbot.waitUntil(lambda: "couldn't be cleared" in b.property("message"), timeout=WAIT)
    finally:
        b.shut()


def test_it_opens_at_tags_finding_the_outputs_and_the_folders_ignored(bridge, qtbot):
    b, seen = bridge()
    assert not b.property("opened") and b.property("group") == "tags"
    b.open()
    assert b.property("opened") and b.property("title") == "Tags"
    assert b.state.devices == (("pa:1", "Speakers"),)
    looked(b, qtbot)
    assert b.state.example == "e.g. default"
    assert [g["chosen"] for g in b.property("groups")][:2] == [False, True]
    assert b.property("pill")["label"] == "Root" and b.property("note").startswith("Changes")
    b.choose("general")
    assert b.property("title") == "General" and b.property("pill")["label"] == ""
    assert b.property("rows")[0]["about"] == "~/Music"  # the root's path, as its card shows it
    assert b.property("rowPills")[SHARED]["label"] == "Shared"
    b.choose("nothing")
    assert b.property("group") == "general"
    b.close()
    assert not b.property("opened")


def test_a_root_change_is_given_to_its_consumers_and_kept_in_its_file_at_once(bridge, qtbot):
    """R13.1: no Save button."""
    b, seen = bridge()
    with qtbot.waitSignal(b.changed, timeout=WAIT):
        b.set("tags.id3_version", "2.3")
    assert [r.tags.id3_version for r in seen.root] == ["2.3"]
    assert seen.kept == [Change(ROOT, "tags", {"id3_version": "2.3"})]
    assert b.state.root.tags.id3_version == "2.3" and b.property("message") == ""
    b.set("tags.history_days", 0)
    assert b.property("message") == "From 1 to 3650 days" and len(seen.kept) == 1
    b.set("patterns.organize", "{albumartist")  # a text not yet a layout: kept as typed
    assert b.state.typed == {"patterns.organize": "{albumartist"} and len(seen.kept) == 1
    b.set("patterns.organize", "{artist}/{title}")
    assert b.state.typed == {} and seen.kept[-1].fields == {"organize": "{artist}/{title}"}
    qtbot.waitUntil(lambda: b.state.example == "e.g. {artist}/{title}", timeout=WAIT)


def test_a_palette_chosen_is_given_to_the_theme_and_a_theme_chosen_leaves_it(bridge, qtbot):
    b, seen = bridge(system=lambda: "dark")
    assert b.property("palette") == palettes.of("ember")
    with qtbot.waitSignal(b.paletteChanged, timeout=WAIT):
        b.set("appearance.palette", "ocean")
    assert b.property("palette") == palettes.of("ocean")
    assert seen.shared == [("appearance", {"palette": "ocean"})]
    with qtbot.assertNotEmitted(b.paletteChanged):
        b.setTheme("light")
        b.set("appearance.palette", "dusk")
    assert b.property("palette") == palettes.of("ocean") and len(seen.shared) == 2


class Wall:
    """A clock on the wall, moved by hand."""

    def __init__(self):
        self.now = datetime(2026, 12, 19, 12, 10, tzinfo=UTC)

    def __call__(self):
        return self.now


def test_the_palette_takes_its_turn_by_the_clock_and_nothing_is_written_for_it(qapp, qtbot):
    """R6.2.4: each turn reaches the theme and the picker's card, and is kept nowhere; a palette
    chosen, or Cycle, goes on from what shows; Never keeps it and stops looking at the clock."""
    seen, wall = Seen(), Wall()
    b = Preferences(state(), seen.hooks(), clock=wall, zone=UTC)

    def card():
        rows = b.property("rows")
        return next(r["value"] for r in rows if r["key"] == "appearance.palette")

    def later(minutes):
        wall.now += timedelta(minutes=minutes)
        b.turnPalette()
        return next(n for n in settings.PALETTES if palettes.of(n) == b.property("palette"))

    b.choose("appearance")
    b.open()
    assert not b._turning.isActive() and later(600) == "ember"
    b.set("appearance.palette_rotate", "hourly")
    assert b._turning.isActive() and b._turning.interval() <= 60_020 and card() == "ember"
    b.set("appearance.palette_next", "cycle")
    kept = len(seen.shared)
    with qtbot.assertNotEmitted(b.paletteChanged):
        assert later(49) == "ember"
    with qtbot.waitSignals([b.paletteChanged, b.changed], timeout=WAIT):
        assert later(1) == "neon"
    assert card() == "neon" and len(seen.shared) == kept  # worked out, not written
    b.choose("tags")
    with qtbot.assertNotEmitted(b.changed):  # what is typed in another group's rows stays
        assert later(60) == "ocean"
    b.choose("appearance")
    assert card() == "ocean"
    b.set("appearance.palette", "volt")
    assert card() == "volt" and later(60) == "brass"
    b.set("appearance.palette_rotate", "never")
    assert seen.shared[-1] == ("appearance", {"palette": "brass", "palette_rotate": "never"})
    assert not b._turning.isActive() and later(60 * 24) == "brass" == card()
    b.shut()


def test_a_rotation_goes_on_after_a_restart_by_the_turns_that_passed(qapp):
    """R6.2.4: opened again two days later, the palette two further on, with no word of it."""
    look = {"palette": "ruby", "palette_rotate": "daily", "palette_next": "cycle",
            "palette_since": "2026-12-17T20:00:00Z"}  # fmt: skip
    seen = Seen()
    b = Preferences(preferences.applied(state(), Change(SHARED, "appearance", look)),
                    seen.hooks(), clock=Wall(), zone=UTC)  # fmt: skip
    assert b.property("palette") == palettes.of("citrine") and seen.shared == []
    assert b._turning.isActive()
    b.shut()
    assert not b._turning.isActive()


def test_a_shared_change_is_given_to_the_app_and_the_theme_follows_the_system(bridge, qtbot):
    scheme = ["dark"]
    b, seen = bridge(system=lambda: scheme[0])
    assert b.property("dark")
    assert [t["checked"] for t in b.property("themes")] == [True, False, False]
    with qtbot.waitSignal(b.darkChanged, timeout=WAIT):
        b.setTheme("light")
    assert not b.property("dark") and seen.shared == [("appearance", {"theme": "light"})]
    assert [t["key"] for t in b.property("themes") if t["checked"]] == ["light"]
    b.setTheme("system")
    assert b.property("dark")
    scheme[0] = "light"
    with qtbot.waitSignal(b.darkChanged, timeout=WAIT):
        b.systemChanged()
    assert not b.property("dark")
    b.open()
    b.set("playback.device", "pa:1")
    assert seen.shared[-1] == ("playback", {"device": "pa:1"}) and seen.root == []


def test_smooth_scrolling_and_open_on_double_click_are_shared_switches_on_to_start_in_appearance():
    """R6.13, R6.12.2, R13.8 (S05): Smooth scrolling and Open on double-click are switches in the
    shared settings (this computer's, as Appearance's are), on to start, in Appearance in that
    order just above Reduce motion, each with S05's line; Open on double-click's tooltip says what
    off does. Nothing is kept out of the dialog now."""
    rows = preferences.rows_of("appearance", state())
    assert [r["key"] for r in rows][-3:] == [
        "appearance.smooth_scrolling", "appearance.open_on_double_click",
        "appearance.reduce_motion"]  # fmt: skip
    r = row("appearance", "appearance.smooth_scrolling")
    assert (r["name"], r["kind"], r["file"], r["value"], r["later"]) == (
        "Smooth scrolling", "switch", SHARED, True, "")  # fmt: skip
    assert r["about"] == "Glide when the wheel scrolls; faster when it turns quickly"
    assert preferences.change("appearance.smooth_scrolling", False, state()) == Change(
        SHARED, "appearance", {"smooth_scrolling": False})  # fmt: skip
    assert isinstance(preferences.change("appearance.smooth_scrolling", "off", state()), str)
    r = row("appearance", "appearance.open_on_double_click")
    assert (r["name"], r["kind"], r["file"], r["value"], r["later"]) == (
        "Open on double-click", "switch", SHARED, True, "")  # fmt: skip
    assert r["about"] == "A click selects a folder, album, artist or genre; a double click opens it"
    assert r["tip"] == "Off: a click opens a folder, album, artist or genre"
    assert preferences.change("appearance.open_on_double_click", False, state()) == Change(
        SHARED, "appearance", {"open_on_double_click": False})  # fmt: skip
    assert isinstance(preferences.change("appearance.open_on_double_click", 0, state()), str)
    assert frozenset() == preferences.SHOWN_LATER


def test_open_on_double_click_reaches_the_views_at_once(bridge, qtbot):
    """R6.12.2: the bridge's `openOnDoubleClick`, which the views' clicks pass on, follows the
    switch as it changes, kept in the shared settings; a bridge over a file that says off starts
    off."""
    b, seen = bridge()
    b.choose("appearance")
    assert "appearance.open_on_double_click" in [r["key"] for r in b.property("rows")]
    assert b.property("openOnDoubleClick") is True
    with qtbot.waitSignal(b.changed, timeout=WAIT):
        b.set("appearance.open_on_double_click", False)
    assert b.property("openOnDoubleClick") is False
    assert seen.shared[-1] == ("appearance", {"open_on_double_click": False})
    shared = settings.shared_values(
        settings.Shared(appearance=settings.Appearance(open_on_double_click=False))
    )
    b2, _ = bridge(replace(state(), shared=shared))
    assert b2.property("openOnDoubleClick") is False


def test_smooth_scrolling_and_reduce_motion_reach_the_views_at_once(bridge, qtbot):
    """R6.13, R18.5: the bridge's `scrolling`, which every view's SmoothWheel reads, follows the
    switch and Reduce motion as they change, each kept in the shared settings; a bridge over a
    file that says off starts off."""
    b, seen = bridge()
    b.choose("appearance")
    assert "appearance.smooth_scrolling" in [r["key"] for r in b.property("rows")]
    wheel = b.property("scrolling")
    assert wheel.property("on") and not wheel.property("instant")
    with qtbot.waitSignal(wheel.changed, timeout=WAIT):
        b.set("appearance.smooth_scrolling", False)
    assert not wheel.property("on")
    assert seen.shared[-1] == ("appearance", {"smooth_scrolling": False})
    with qtbot.waitSignal(wheel.changed, timeout=WAIT):
        b.set("appearance.reduce_motion", "on")
    assert wheel.property("instant") and not wheel.property("on")
    shared = settings.shared_values(settings.Shared(appearance=settings.Appearance(
        smooth_scrolling=False, reduce_motion="on")))  # fmt: skip
    b2, _ = bridge(replace(state(), shared=shared))
    assert not b2.property("scrolling").property("on")
    assert b2.property("scrolling").property("instant")


def test_lists_buttons_and_the_genre_sheet_act(bridge, qtbot):
    b, seen = bridge(state(skip=["_Incoming"]))
    b.open()
    looked(b, qtbot)
    b.act("tags.articles", "add", -1, "Die")
    assert seen.kept[-1] == Change(ROOT, "tags", {"articles": ("The", "A", "An", "Die")})
    b.act("tags.articles", "add", -1, "die")
    assert b.property("message") == "die is in the list already"
    b.act("skip", "remove", 1, "")  # Old, kept out by its .musikataignore: let back in
    assert (
        seen.unignored == ["Old"] and b.state.ignored == () and b.state.root.skip == ("_Incoming",)
    )
    b.act("skip", "remove", 0, "")  # _Incoming, skipped by the settings
    assert b.state.root.skip == () and seen.kept[-1] == Change(ROOT, "", {"skip": ()})
    b.act("library.root", "rescan")
    with qtbot.waitSignal(b.pickRoot, timeout=WAIT):
        b.act("library.root", "change")
    assert not b.property("opened")
    b.open()
    b.act("playback.equalizer", "equalizer")
    assert seen.calls == ["rescan", "equalizer"] and not b.property("opened")
    b.act("online.cache", "clear")
    qtbot.waitUntil(lambda: b.property("message") == preferences.EMPTY_CACHE, timeout=WAIT)
    b.act("tags.genres", "edit")
    assert b.property("genreSheet")
    assert b.property("genreText").splitlines() == list(BUILT_IN_GENRES)
    b.saveGenres("Rock\nJazz", "Electronic, Electronica\nAlone")
    assert not b.property("genreSheet") and b.state.root.tags.genres == ("Rock", "Jazz")
    assert b.state.root.tags.same_genres == (("Electronic", "Electronica"),)
    assert b.property("sameText") == "Electronic, Electronica"
    b.editGenres()
    b.closeGenres()
    assert not b.property("genreSheet")
    b.resetGenres("")
    assert b.state.root.tags.genres is None and b.state.root.tags.same_genres == ()
    assert seen.kept[-1].fields == {"genres": None, "same_genres": ()}


def test_a_locked_root_changes_nothing_and_says_why(bridge, qtbot):
    b, seen = bridge(replace(state(skip=["A"]), locked="it can't be written"))
    b.open()
    looked(b, qtbot)
    b.set("tags.history", False)
    b.act("skip", "remove", 1, "")
    b.saveGenres("Rock", "")
    assert seen.kept == seen.root == seen.unignored == []
    assert b.property("message") == "it can't be written" == b.property("locked")
    assert b.property("pill")["label"] == "Read-only"


# ---------- the first start's, with no music folder (R13.1) ----------


def no_folder():
    """The first start's State: the shared settings, no music folder."""
    return State(shared=settings.shared_values(settings.Shared()), home="/home/ana", folder=False)


def test_with_no_music_folder_the_folders_groups_wait_and_the_shared_ones_have_their_rows():
    """R13.1: on the first start's window Playback, Appearance and Online work as in the main
    window; every group with a row of the root's settings says "Choose your music folder first"
    in place of its rows, and General says it in place of its folder's rows (Change…, Rescan,
    Watch, the folders to skip), its two switches of R20.8 working."""
    for group, _, _ in preferences.GROUPS:
        with_folder = preferences.rows_of(group, state())
        has_root_row = any(r["file"] == ROOT for r in with_folder)
        rows = preferences.rows_of(group, no_folder())
        if group in preferences.FOLDER_GROUPS:
            assert rows == [] and preferences.file_of(group, no_folder()) == ""
            assert preferences.waiting_of(group, no_folder()) == "Choose your music folder first"
        elif group == "general":
            assert [r["key"] for r in rows] == ["sync.keep_running", "sync.start_at_login"]
            assert [r["key"] for r in with_folder][:3] == list(preferences.FOLDER_ROWS)
            assert {r["file"] for r in rows} == {SHARED} and all(r["enabled"] for r in rows)
            assert preferences.waiting_of(group, no_folder()) == "Choose your music folder first"
        else:
            assert not has_root_row, group  # a group with a root's row waits for the folder
            assert [r["key"] for r in rows] == [r["key"] for r in with_folder], group
            assert {r["file"] for r in rows} == {SHARED}
            assert preferences.waiting_of(group, no_folder()) == ""
        assert preferences.waiting_of(group, state()) == ""
    assert [g for g, _, _ in preferences.GROUPS if g not in preferences.FOLDER_GROUPS] == [
        "general", "playback", "appearance", "online"]  # fmt: skip
    # the Equalizer panel is over what plays: shown, faded, saying when it opens
    eq = row("playback", "playback.equalizer", no_folder())
    assert not eq["enabled"] and eq["about"] == preferences.NO_EQUALIZER
    assert row("playback", "playback.equalizer")["enabled"]
    for key in ("playback.device", "playback.replaygain", "online.allowed", "online.cache",
                "appearance.text_size", "appearance.theme"):  # fmt: skip
        assert row(key.partition(".")[0], key, no_folder())["enabled"], key


def test_with_no_music_folder_a_folders_setting_says_it_waits_and_a_shared_one_is_written():
    s = no_folder()
    for key, value in (("tags.id3_version", "2.3"), ("lyrics.save", "both"),
                       ("library.watch", False), ("patterns.organize", "{title}"),
                       ("skip", ["a"])):  # fmt: skip
        assert preferences.change(key, value, s) == preferences.FOLDER_FIRST, key
    assert preferences.listed("tags.articles", "add", -1, "Die", s) == preferences.FOLDER_FIRST
    assert preferences.change("nothing.here", 1, s) == "no such setting: nothing.here"
    assert preferences.change("appearance.theme", "light", s) == Change(
        SHARED, "appearance", {"theme": "light"})  # fmt: skip
    assert preferences.change("sync.keep_running", True, s) == Change(
        SHARED, "sync", {"keep_running": True})  # fmt: skip
    assert preferences.change("sync.start_at_login", True, s) == Change(
        SHARED, "sync", {"start_at_login": True})  # fmt: skip
    assert preferences.change("appearance.text_size", 125, s) == Change(
        SHARED, "appearance", {"text_size": 125})  # fmt: skip
    assert preferences.change("playback.device", "pa:1", replace(s, devices=(("pa:1", "S"),))) \
        == Change(SHARED, "playback", {"device": "pa:1"})  # fmt: skip
    assert preferences.change("online.services.lrclib", False, s) == Change(
        SHARED, "online", {"services": {**s.shared["online"]["services"], "lrclib": False}}
    )


def test_with_no_music_folder_it_opens_at_general_and_acts_only_on_the_shared_settings(
    bridge, qtbot
):
    """R13.1, R13.10: it opens at General, as S04 draws it, its folder's rows waiting and its
    two switches working; the folder's groups wait, their note too; the equalizer and the genre
    sheet do nothing; Clear lookup cache says there is nothing to clear (no folder, no cache);
    a shared change is given to the app as in the main window."""
    b, seen = bridge(no_folder())
    assert b.property("group") == "general"
    assert b.property("waiting") == preferences.FOLDER_FIRST
    b.open()
    assert b.property("opened") and b.state.devices == (("pa:1", "Speakers"),)
    assert [r["key"] for r in b.property("rows")] == ["sync.keep_running", "sync.start_at_login"]
    assert b.property("pill")["label"] == ""  # each row says Shared, as S04 draws it
    b.set("sync.keep_running", True)
    b.set("sync.start_at_login", True)
    assert seen.shared == [("sync", {"keep_running": True}), ("sync", {"start_at_login": True})]
    assert [r["value"] for r in b.property("rows")] == [True, True]
    seen.shared.clear()
    b.choose("tags")
    assert b.property("waiting") == preferences.FOLDER_FIRST and b.property("rows") == []
    assert b.property("note") == "" and b.property("pill")["label"] == ""
    b.saveGenres("Rock", "")
    assert b.property("message") == preferences.FOLDER_FIRST
    for key, action in (("playback.equalizer", "equalizer"), ("library.root", "rescan"),
                        ("library.root", "change"), ("tags.genres", "edit")):  # fmt: skip
        b.act(key, action)
    assert seen.calls == [] and not b.property("genreSheet") and b.property("opened")
    b.act("tags.articles", "add", -1, "Die")
    assert seen.kept == seen.root == [] and b.property("message") == preferences.FOLDER_FIRST
    b.choose("online")
    assert b.property("waiting") == "" and b.property("note") == ""
    b.act("online.cache", "clear")
    qtbot.waitUntil(lambda: b.property("message") == preferences.EMPTY_CACHE, timeout=WAIT)
    b.choose("appearance")
    b.set("appearance.text_size", 125)
    b.setTheme("light")
    assert seen.shared == [("appearance", {"text_size": 125}), ("appearance", {"theme": "light"})]
    assert not b.property("dark") and b.property("message") == ""


def test_a_tours_step_opens_a_group_and_any_other_closes_it(bridge):
    b, _ = bridge(replace(state(), locked="the demo library is mounted read-only"))
    b.go({"view": "albums", "settings": "patterns"})
    assert b.property("opened") and b.property("group") == "patterns"
    assert b.property("locked") == ""  # as S01 draws it
    b.go({"view": "albums"})
    assert not b.property("opened")


# ---------- in the window ----------


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    fill(s.index, [
        {"path": "Lumen Drift/Glass Harbor/04 Signal Fires.flac", "title": "Signal Fires",
         "artist": "The Lumen Drift", "album": "Glass Harbor", "track": 4, "year": 2022,
         "length": 200.0},
    ])  # fmt: skip
    s.library.reload()
    s.window.show()
    s.music = str(root)
    yield s
    s.close()


def find(shell, name):
    return tree.one(shell.window.contentItem(), name)


def smooth_wheels(window):
    """The window's SmoothWheels (R6.13): its views' wheel handlers, items' children."""
    from PySide6.QtCore import QObject

    return [o for o in window.findChildren(QObject)
            if o.metaObject().className().startswith("SmoothWheel")]  # fmt: skip


@pytest.mark.slow
def test_every_views_smooth_wheel_in_the_window_follows_the_switch_at_once(shell, qtbot):
    """R6.13: the window's views read Settings' `scrolling`; switched off, each of them is
    disabled at once, its view scrolling as Qt has it, and on again, those with anything to
    scroll take the wheel again."""
    settle(shell, qtbot)
    wheels = smooth_wheels(shell.window)
    assert len(wheels) > 3
    scrolling = shell.prefs.property("scrolling")
    assert all(w.property("scrolling") is scrolling for w in wheels)
    side = next(w for w in wheels if w.property("parent").objectName() == "sideScroll")
    shell.window.resize(1280, 300)  # the sidebar too short for its entries: it scrolls
    qtbot.waitUntil(lambda: side.property("enabled"), timeout=WAIT)
    shell.prefs.set("appearance.smooth_scrolling", False)
    assert not any(w.property("enabled") for w in wheels)
    shell.prefs.set("appearance.smooth_scrolling", True)
    assert side.property("enabled")


def settle(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)


def click(shell, item):
    at = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at)


@pytest.mark.slow
def test_every_group_loads_with_no_warning_and_its_text_in_its_boxes(shell, qtbot, qtlog):
    """S01 and the rest, at the mockups' size and the design point (R6.2.1), in both themes."""
    prefs = shell.prefs
    for theme in ("dark", "light"):
        prefs.setTheme(theme)
        for size in (tour.SHOT, tour.DESIGN):
            shell.window.resize(*size)
            qtbot.waitUntil(lambda s=size: (shell.window.width(), shell.window.height()) == s,
                            timeout=WAIT)  # fmt: skip
            for group, _, _ in preferences.GROUPS:
                prefs.go({"settings": group})
                settle(shell, qtbot)
                assert layout.faults(shell.window) == [], (theme, size, group)
    prefs.editGenres()
    settle(shell, qtbot)
    assert find(shell, "genreSheet").isVisible() and layout.faults(shell.window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_a_palettes_card_recolours_the_window_at_once_and_is_kept(shell, qtbot, tmp_path, qtlog):
    """R6.2.3, R13.8: a click on a card, or Space on it, which keeps the focus; the window's icon
    and what is in the accent follow, in both themes; the shared settings.json says which."""
    prefs = shell.prefs
    prefs.setTheme("dark")
    prefs.go({"settings": "appearance"})
    settle(shell, qtbot)

    def edge(name):
        return QQmlProperty(find(shell, f"palette_{name}"), "border.color").read().name()

    def icon():  # the sidebar's tile at its left edge, the dialog closed over it
        prefs.close()
        logo = find(shell, "sideLogo")
        at = logo.mapToScene(QPointF(0.5, logo.height() / 2)).toPoint()
        drawn = shell.window.grabWindow().pixelColor(at)
        prefs.open()
        return drawn

    def near(colour, wanted):
        rgb = zip(colour.getRgb()[:3], QColor(wanted).getRgb()[:3], strict=True)
        return all(abs(a - b) <= 20 for a, b in rgb)  # a pixel or two into the gradient

    ember, neon, volt = (palettes.of(n) for n in ("ember", "neon", "volt"))
    assert edge("ember") == ember["dark"]["accent"]
    assert near(icon(), ember["icon"][0])
    click(shell, find(shell, "palette_neon"))
    qtbot.waitUntil(lambda: edge("neon") == neon["dark"]["accent"], timeout=WAIT)
    assert near(icon(), neon["icon"][0]) and edge("ember") != ember["dark"]["accent"]
    prefs.setTheme("light")
    qtbot.waitUntil(lambda: edge("neon") == neon["light"]["accent"], timeout=WAIT)
    assert near(icon(), neon["icon"][0])  # the same in both themes
    find(shell, "palette_volt").forceActiveFocus()
    QTest.keyClick(shell.window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: find(shell, "palette_volt").hasActiveFocus(), timeout=WAIT)
    assert prefs.property("palette") == volt and near(icon(), volt["icon"][0])

    def kept():
        path = settings.shared_path(shell_env(tmp_path))
        return settings.load(path, str(tmp_path)).appearance.palette == "volt"

    qtbot.waitUntil(kept, timeout=WAIT)  # written on the keeping thread
    for size in (tour.SHOT, (960, 600)):  # six cards to a row, then four
        shell.window.resize(*size)
        settle(shell, qtbot)
        assert layout.faults(shell.window) == [], size
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_rotate_palettes_two_buttons_are_clicked_beside_each_other_and_kept(
    shell, qtbot, tmp_path, qtlog
):
    """R6.2.4, R13.8: Random and Cycle take no click while it is Never; with Hourly they do, both
    kept in the shared settings.json; where the window is narrow the second is under the first."""
    prefs = shell.prefs
    prefs.go({"settings": "appearance"})
    settle(shell, qtbot)

    def part(name):
        return find(shell, f"choice_appearance.palette_{name}")

    def kept():
        look = settings.load(settings.shared_path(shell_env(tmp_path)), str(tmp_path)).appearance
        return look.palette_rotate, look.palette_next, look.palette, look.palette_since is not None

    click(shell, part("next_cycle"))
    assert not part("next_cycle").isEnabled() and not part("next_cycle").property("chosen")
    click(shell, part("rotate_hourly"))
    qtbot.waitUntil(lambda: part("rotate_hourly").property("chosen"), timeout=WAIT)
    settle(shell, qtbot)
    click(shell, part("next_cycle"))
    qtbot.waitUntil(lambda: part("next_cycle").property("chosen"), timeout=WAIT)
    qtbot.waitUntil(lambda: kept() == ("hourly", "cycle", "ember", True), timeout=WAIT)

    def right(name):  # where a button ends: its last segment's end and the 3 px round it
        last = find(shell, f"choice_appearance.{name}")
        return last.mapToScene(QPointF(last.width() + 3, 0)).x()

    line = find(shell, "row_appearance.theme")
    ends = line.mapToScene(QPointF(line.width(), 0)).x()
    assert [right(n) for n in ("theme_light", "palette_next_cycle", "analyzer_bands_128")] == [
        pytest.approx(ends, abs=1)] * 3  # fmt: skip

    def beside():  # both buttons on one line, or the second under the first
        often, following = (part(n).mapToScene(QPointF(0, 0)) for n in
                            ("rotate_daily", "next_random"))  # fmt: skip
        return following.y() == often.y() and following.x() > often.x()

    for size, one_line in ((tour.SHOT, True), ((960, 600), True), ((860, 600), False)):
        shell.window.resize(*size)
        settle(shell, qtbot)
        qtbot.waitUntil(lambda wanted=one_line: beside() == wanted, timeout=WAIT)
        assert layout.faults(shell.window) == [], size
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []


@pytest.mark.slow
def test_tab_leaves_the_genre_lists_boxes_for_the_next_control_and_types_no_tab(shell, qtbot):
    """R18.2, R6.9: the keyboard leaves a box of several lines as it came in."""
    prefs = shell.prefs
    prefs.open()
    prefs.editGenres()
    settle(shell, qtbot)
    genres, same = find(shell, "genreText"), find(shell, "sameText")
    qtbot.waitUntil(lambda: genres.hasActiveFocus(), timeout=WAIT)
    before = genres.property("text"), same.property("text")
    QTest.keyClick(shell.window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: same.hasActiveFocus(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Tab)
    built_in = find(shell, "genresBuiltIn")
    qtbot.waitUntil(lambda: built_in.hasActiveFocus(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: same.hasActiveFocus(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: genres.hasActiveFocus(), timeout=WAIT)
    assert (genres.property("text"), same.property("text")) == before
    assert "\t" not in genres.property("text") + same.property("text")
    prefs.closeGenres()


@pytest.mark.slow
def test_ctrl_comma_opens_it_and_esc_the_x_and_a_click_beside_close_it(shell, qtbot):
    """R13.1, R6.9: ⌘, on macOS, Qt's Ctrl."""
    prefs = shell.prefs
    settle(shell, qtbot)
    QTest.keyClick(shell.window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: prefs.property("opened"), timeout=WAIT)
    qtbot.waitUntil(lambda: find(shell, "settingsDialog").hasActiveFocus(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not prefs.property("opened"), timeout=WAIT)
    prefs.open()
    settle(shell, qtbot)
    click(shell, find(shell, "closeSettings"))
    qtbot.waitUntil(lambda: not prefs.property("opened"), timeout=WAIT)
    prefs.open()
    settle(shell, qtbot)
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0),
                     QPointF(8, 8).toPoint())  # fmt: skip
    qtbot.waitUntil(lambda: not prefs.property("opened"), timeout=WAIT)


@pytest.mark.slow
def test_a_group_a_segment_and_a_switch_clicked_change_their_setting(shell, qtbot):
    prefs = shell.prefs
    prefs.open()
    settle(shell, qtbot)
    click(shell, find(shell, "group_lyrics"))
    qtbot.waitUntil(lambda: prefs.property("group") == "lyrics", timeout=WAIT)
    settle(shell, qtbot)
    find(shell, "choice_lyrics.save_both").forceActiveFocus()  # the keyboard's way (R18.2)
    QTest.keyClick(shell.window, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: prefs.state.root.lyrics == "both", timeout=WAIT)
    find(shell, "group_tags").forceActiveFocus()
    QTest.keyClick(shell.window, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: prefs.property("group") == "tags", timeout=WAIT)
    settle(shell, qtbot)
    click(shell, find(shell, "switch_tags.write_ratings"))
    qtbot.waitUntil(lambda: not prefs.state.root.tags.write_ratings, timeout=WAIT)
    qtbot.waitUntil(
        lambda: find(shell, "switch_tags.write_ratings").hasActiveFocus(), timeout=WAIT
    )  # the switch used keeps the focus as the rows are made again
    assert prefs.property("pill")["label"] == "Root"


def test_the_more_menu_offers_settings_and_the_theme_after_the_sleep_timer():
    """R6.6: Settings…, then the theme (Match system, Dark, Light), then Show app log; read from
    the source, as a menu (a Popup) isn't touched from Python (testing.md)."""
    with open(os.path.join(os.path.dirname(app.QML), "ViewHeader.qml"), encoding="utf-8") as f:
        header = f.read()
    menu = header[header.index('objectName: "moreMenu"') :]
    order = [menu.index(n) for n in ('"sleepItem"', '"settingsItem"', '"themeItem"',
                                     '"showAppLog"')]  # fmt: skip
    assert order == sorted(order)
    item = menu[menu.index('"settingsItem"') :]
    assert 'qsTr("Settings…")' in item and "header.settings.open()" in item
    theme = menu[menu.index('"themeItem"') : menu.index('"showAppLog"')]
    assert "header.settings.themes" in theme and "header.settings.setTheme(modelData.key)" in theme
    with open(app.QML, encoding="utf-8") as f:
        main = f.read()
    assert "settings: win.settings" in main and 'sequence: "Ctrl+,"' in main
    assert 'Binding { target: Theme; property: "dark"; value: win.settings.dark }' in main


@pytest.mark.slow
def test_root_changes_reach_what_writes_with_them_at_once(shell, qtbot):
    """R13.3 to R13.6, R13.11: the next save, sort, plan or playlist is made with the change, and
    the root's settings.json says it, written on the keeping thread."""
    prefs, root = shell.prefs, shell.music
    prefs.set("tags.id3_version", "2.3")
    prefs.set("tags.history_days", 30)
    prefs.set("tags.history", False)
    prefs.set("tags.write_ratings", False)
    prefs.set("tags.keep_modified_times", True)
    prefs.set("tags.rating_scale", "musikata")
    tags_now = shell.edit._settings
    assert (tags_now.id3_version, tags_now.keep_modified_times, tags_now.rating_scale) == (
        "2.3",
        True,
        "musikata",
    )  # what the next save writes with (R4.7.1, R4.7.2, R10.4.1)
    assert shell.changes._settings == tags_now and not shell.changes._settings.history
    assert shell.changes._settings.history_days == 30
    assert not shell.ratings._write._write_ratings  # every rating in ratings.json (R10.3)
    qtbot.waitUntil(lambda: shell.index.read().execute(
        "SELECT everything FROM rating_rule").fetchone() == (1,), timeout=WAIT)  # fmt: skip
    assert not shell.encodings._undoable and not shell.infer._undoable
    assert not shell.names._undoable and not shell.genres._undoable
    prefs.act("tags.articles", "remove", 0, "")  # The: no longer skipped
    qtbot.waitUntil(lambda: albums.articles_of(shell.index.read()) == ("A", "An"), timeout=WAIT)
    qtbot.waitUntil(lambda: shell.index.read().execute("SELECT artist_key FROM album").fetchone()
                    == ("the lumen drift",), timeout=WAIT)  # fmt: skip
    prefs.set("patterns.organize", "{artist}/{title}")
    assert shell.organize.property("layout") == "{artist}/{title}"
    prefs.set("album_art.file_name", "folder.jpg")
    prefs.set("album_art.embed_max", 800)
    assert shell.art._fresh_options().side == 800
    prefs.set("album_art.attention_min", 300)
    assert shell.art._fresh_options().name == "folder.jpg"
    assert shell.library.property("attention").min_side == 300
    prefs.set("playlists.encoding", "m3u")
    prefs.set("playlists.relative", False)
    prefs.set("playlists.folder", "Lists")
    made = shell.playlists._store.create(name="Car")
    assert os.path.isfile(os.path.join(root, "Lists", "Car.m3u"))
    prefs.set("lyrics.save", "tags")
    assert shell.lyrics._setting() == "tags"
    prefs.act("patterns.user", "add", -1, "{artist}/{album}/{track} - {title}")
    qtbot.waitUntil(
        lambda: (
            index_folders.user_patterns(shell.index.read())
            == ["{artist}/{album}/{track} - {title}"]
        ),
        timeout=WAIT,
    )  # tried first from now on (R3.3)
    prefs.saveGenres("Rock\nJazz", "Electronic, Electronica")
    assert shell.edit._genre_list == ("Rock", "Jazz") == shell.equalizer._genre_list  # R9.6
    assert shell.genres._same == [("Electronic", "Electronica")]  # R9.5
    assert shell.library.property("attention").same == [("Electronic", "Electronica")]
    qtbot.waitUntil(lambda: os.path.isfile(settings.root_path(root)), timeout=WAIT)

    def kept():  # the last two changes written: the pattern, then the genres saved after it
        with open(settings.root_path(root), encoding="utf-8") as f:
            doc = json.load(f)
        return doc.get("patterns", {}).get("user") == ["{artist}/{album}/{track} - {title}"] and (
            doc.get("tags", {}).get("same_genres") == [["Electronic", "Electronica"]]
        )

    qtbot.waitUntil(kept, timeout=WAIT)
    with open(settings.root_path(root), encoding="utf-8") as f:
        doc = json.load(f)
    assert doc["tags"] == {
        "id3_version": "2.3", "history_days": 30, "history": False, "write_ratings": False,
        "keep_modified_times": True, "rating_scale": "musikata", "articles": ["A", "An"],
        "genres": ["Rock", "Jazz"], "same_genres": [["Electronic", "Electronica"]],
    }  # fmt: skip
    assert doc["album_art"] == {"file_name": "folder.jpg", "embed_max": 800, "attention_min": 300}
    assert doc["playlists"] == {"encoding": "m3u", "relative": False, "folder": "Lists"}
    assert doc["lyrics"] == {"save": "tags"} and doc["patterns"]["organize"] == "{artist}/{title}"
    assert made.name == "Car"


@pytest.mark.slow
def test_shared_changes_reach_what_plays_and_shows_at_once(shell, qtbot, tmp_path):
    """R13.2, R13.7, R13.8: Watch, the device and ReplayGain, the tints, minimizing, the
    analyzer; the shared settings.json says them, written on the keeping thread."""
    prefs = shell.prefs
    prefs.set("library.watch", False)
    assert not shell.library.watching and shell.library.watcher is None
    prefs.set("playback.replaygain", "track")
    prefs.set("playback.replaygain_default", -9)
    prefs.set("playback.resume", False)
    assert shell.player.playback.replaygain == "track"
    assert shell.player.playback.replaygain_default == -9.0 and not shell.player.playback.resume
    assert shell.now._replaygain == "track"
    prefs.hooks.devices = lambda: [("pa:test", "Test output")]
    prefs.open()
    prefs.set("playback.device", "pa:test")
    assert shell.player.playback.device == "pa:test"
    song = shell.index.read().execute("SELECT id FROM song").fetchone()[0]
    shell.player.play_songs([song], "")  # the playback thread hears it as it starts
    qtbot.waitUntil(lambda: shell.player._engine.device == "pa:test", timeout=WAIT)
    prefs.close()
    prefs.set("appearance.tint", False)
    assert not shell.tints.on and shell.tints.of("image://covers/x") == ""
    prefs.set("appearance.analyzer_bands", 48)
    prefs.set("appearance.analyzer_seconds", 1.5)
    assert shell.now.property("analyzerBands") == 48
    assert shell.now.property("analyzerSeconds") == 1.5
    prefs.set("appearance.cymatic_sand", "fine")  # R11.6.3, R13.8: the gear says it at once
    assert shell.now.property("sand") == "fine"
    shell.now.setMode("cymatic")
    assert shell.now.property("gearText") == "Sand: Fine"
    shell.now.setSand("coarse")  # and back: the gear's choice shown in Settings' row
    shown = {r["key"]: r for r in preferences.rows_of("appearance", prefs.state)}
    assert shown["appearance.cymatic_sand"]["value"] == "coarse"
    # R11.6.5, R13.8: Cycle pattern and Cymatic cycle reach Now Playing at once, and the gear's
    # check item is shown in Settings' row
    prefs.set("appearance.cymatic_cycle", True)
    prefs.set("appearance.cymatic_cycle_seconds", 30)
    assert shell.now.property("cycle") and shell.now.property("cycleSeconds") == 30
    assert shell.now.property("gearText") == "Sand: Coarse"  # its box says only the sand
    shell.now.toggleCycle()
    shown = {r["key"]: r for r in preferences.rows_of("appearance", prefs.state)}
    assert shown["appearance.cymatic_cycle"]["value"] is False
    assert shown["appearance.cymatic_cycle_seconds"]["value"] == 30

    def cycle_kept():
        look = settings.load(settings.shared_path(shell_env(tmp_path)), str(tmp_path)).appearance
        return (look.cymatic_cycle, look.cymatic_cycle_seconds) == (False, 30)

    qtbot.waitUntil(cycle_kept, timeout=WAIT)  # written on the keeping thread
    shell.now.setBands(128)  # the gear's bands too
    shown = {r["key"]: r for r in preferences.rows_of("appearance", prefs.state)}
    assert shown["appearance.analyzer_bands"]["value"] == 128
    prefs.set("library.watch", True)
    assert shell.library.watching
    prefs.open()
    prefs.act("playback.equalizer", "equalizer")  # Equalizer… (R13.7, R19.2)
    assert shell.equalizer.property("opened") and not prefs.property("opened")


def shell_env(tmp_path):
    return {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}


@pytest.mark.slow
def test_text_size_scales_the_whole_interface_of_both_windows_at_once(shell, qtbot, tmp_path):
    """R13.8, R18.3: Settings' Text size scales the window in both its modes, its sizes and
    spacing with its text, without a restart; as the mini player the window grows with it; the
    size is kept in the shared settings.json and a new window opens at it."""
    window, mini = shell.window, shell.mini
    shell.prefs.set("appearance.text_size", 125)
    assert scaling.scale_of(window) == 1.25
    assert window.contentItem().width() == pytest.approx(window.width() / 1.25)
    shell.prefs.set("appearance.text_size", 100)
    mini.open()
    qtbot.waitUntil(lambda: mini.property("opened"), timeout=WAIT)
    small = window.width()
    shell.prefs.set("appearance.text_size", 125)
    assert scaling.scale_of(window) == 1.25
    qtbot.waitUntil(lambda: window.width() > small, timeout=WAIT)
    assert window.minimumWidth() == mini.property("limits")["minimumWidth"] > small - 2 * MARGIN
    path = settings.shared_path(shell_env(tmp_path))
    qtbot.waitUntil(lambda: settings.load(path, str(tmp_path)).appearance.text_size == 125,
                    timeout=WAIT)  # fmt: skip
    mini.full()
    again = app.load(str(tmp_path / "Music"), shell_env(tmp_path), FakeClock(),
                     lambda: ThreadPoolExecutor(1), FakeEngine)  # fmt: skip
    assert scaling.scale_of(again.window) == 1.25 and again.zoom.text_size == 125
    again.close()


@pytest.mark.slow
def test_the_zoom_keys_step_the_text_size_keep_it_as_settings_does_and_say_it(
    shell, qtbot, tmp_path
):
    """R13.8, R18.3, R6.9: in the main window Ctrl+= (Ctrl++'s key without Shift), Ctrl++ and the
    keypad's + step Text size a step up (80, 90, 100, 110, 125, 150, 175, 200), Ctrl+− and the
    keypad's − a step down, held at 80 and 200, and Ctrl+0 sets it back to 100; each size kept as
    Settings keeps it (its row, the shared settings.json, the window as the mini player too) and
    said in the message at the view's foot."""
    window, history, prefs = shell.window, shell.changes, shell.prefs
    path = settings.shared_path(shell_env(tmp_path))
    window.requestActivate()
    qtbot.waitUntil(lambda: window.isActive(), timeout=WAIT)
    ctrl, keypad = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.KeypadModifier

    def press(key, size, modifiers=ctrl):
        QTest.keyClick(window, key, modifiers)
        assert scaling.scale_of(window) == size / 100 and shell.zoom.text_size == size
        assert prefs.state.shared["appearance"]["text_size"] == size  # Settings' row shows it
        assert history.property("message")["text"] == f"Text size {size} %"

    press(Qt.Key.Key_Equal, 110)
    press(Qt.Key.Key_Plus, 125)
    press(Qt.Key.Key_Plus, 150, ctrl | keypad)
    press(Qt.Key.Key_Plus, 175)
    press(Qt.Key.Key_Plus, 200)
    press(Qt.Key.Key_Plus, 200)  # held at its most, the size said again
    qtbot.waitUntil(lambda: settings.load(path, str(tmp_path)).appearance.text_size == 200,
                    timeout=WAIT)  # fmt: skip
    press(Qt.Key.Key_Minus, 175)
    press(Qt.Key.Key_Minus, 150, ctrl | keypad)
    press(Qt.Key.Key_0, 100)
    press(Qt.Key.Key_Minus, 90)
    press(Qt.Key.Key_Minus, 80)
    press(Qt.Key.Key_Minus, 80)  # held at its least
    qtbot.waitUntil(lambda: settings.load(path, str(tmp_path)).appearance.text_size == 80,
                    timeout=WAIT)  # fmt: skip
    shell.mini.open()  # the window as the mini player at the same size
    qtbot.waitUntil(lambda: shell.mini.property("opened"), timeout=WAIT)
    assert scaling.scale_of(window) == 0.8
    shell.mini.full()


def test_onlines_switches_are_the_lookups_gate_at_once_and_its_cache_is_the_roots(
    shell, qtbot, monkeypatch, tmp_path
):
    """R13.10, R16.2, A7.7, A7.8: the app's client asks nothing while Allow online lookups is off
    (the network's own calls watched); Settings' switches reach its gate at once; its cache is
    the index's lookup table and the cache folder beside the thumbnails, which Clear lookup cache
    shows and empties."""
    from musikata_core.online import cache as lookup_cache
    from musikata_core.online import http as online_http
    from musikata_core.online import lrclib

    made = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: made.append(a) or [])
    monkeypatch.setattr(socket.socket, "connect", lambda self, *a: made.append(a))
    client, prefs = shell.lookups, shell.prefs
    got = lrclib.get(client, "The Lumen Drift", "Signal Fires", "Glass Harbor", 200)
    assert got.failure.kind == online_http.OFF and made == []
    gate = client._allowed
    prefs.set("online.allowed", True)
    assert gate("lrclib") and gate("musicbrainz")
    prefs.set("online.services.lrclib", False)
    assert not gate("lrclib") and gate("musicbrainz")
    prefs.set("online.allowed", False)
    assert not gate("musicbrainz")
    store = client._store
    assert isinstance(store, lookup_cache.Cache)
    thumbnails = app.cache_of(shell.index, {"MUSIKATA_DATA": str(tmp_path / "data")})
    assert store.folder == os.path.join(os.path.dirname(thumbnails), "lookup")
    store.put("https://lrclib.net/api/get?x", b"x" * 3000, image=False)
    prefs.open()
    prefs.choose("online")
    qtbot.waitUntil(lambda: prefs.state.cache == 3000, timeout=WAIT)
    prefs.act("online.cache", "clear")
    qtbot.waitUntil(lambda: prefs.property("message") == "Cleared 3.0 KB of lookups", timeout=WAIT)
    assert store.size() == 0
    prefs.close()


def test_a_new_roots_settings_are_copied_from_the_configured_roots_as_it_opens(tmp_path, caplog):
    """R13.9.1, through the app: a root opened for the first time takes the configured root's, a
    root that isn't there the defaults, and every value it can't use is logged (R13.9)."""
    caplog.set_level(logging.INFO)
    first = tmp_path / "Music"
    (first / ".musikata").mkdir(parents=True)
    (first / ".musikata" / "settings.json").write_text(
        json.dumps({"format": 1, "tags": {"id3_version": "2.3", "history_days": "x"}})
    )
    usb = tmp_path / "usb"
    usb.mkdir()
    found = app.root_settings(str(usb), str(first), False)
    assert found.tags.id3_version == "2.3" and found.tags.history_days == 90
    assert (
        "starts with" in caplog.text and "tags.history_days isn't a number of days" in caplog.text
    )
    assert (usb / ".musikata" / "settings.json").is_file()
    assert app.root_settings(str(tmp_path / "gone"), str(first), True) == settings.Root()
    assert app.root_writable(str(usb))


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0,
                    reason="permissions: POSIX, not as root")  # fmt: skip
def test_a_root_whose_musikata_cant_be_written_isnt_writable(tmp_path):
    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    os.chmod(root / ".musikata", 0o500)
    try:
        assert not app.root_writable(str(root))
    finally:
        os.chmod(root / ".musikata", 0o700)


def test_resume_off_starts_with_an_empty_queue_and_on_brings_it_back(
    tmp_path, qapp, caplog, monkeypatch
):
    """R1.8, R13.7: Resume where I left off; either way, what plays is kept from now on."""
    caplog.set_level(logging.INFO)
    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    index = db.Index(str(tmp_path / "index.db"))
    restored = []
    real = nowplaying.restore
    monkeypatch.setattr(nowplaying, "restore", lambda *a: restored.append(1) or real(*a))
    try:
        for resume in (False, True):
            shared = settings.Shared(playback=settings.Playback(resume=resume))
            player = app.Player(str(root), FakeEngine(), read=index.read)
            try:
                app.keep_playing(player, str(root), index, shared, env, FakeClock())
                assert player._keeping is not None and len(player.queue) == 0
            finally:
                player.close()
            assert restored == ([1] if resume else [])
        assert "Resume where I left off is off" in caplog.text
    finally:
        index.close()


@pytest.mark.slow
def test_the_folders_to_skip_go_to_each_scan_and_one_let_back_in_is_scanned(
    shell, qtbot, monkeypatch
):
    """R13.2, R2.3.1, R2.11.1: the folders the root's settings skip are passed by from the scan
    the change starts; a folder whose .musikataignore is taken away is scanned again."""
    from musikata import bridges

    seen = []
    real = bridges.scanner.scan
    monkeypatch.setattr(bridges.scanner, "scan", lambda *a, **k: seen.append(k["skip"]) or real(
        *a, **k))  # fmt: skip
    root = shell.music
    os.makedirs(os.path.join(root, "Old"))
    open(os.path.join(root, "Old", ".musikataignore"), "w").close()
    prefs = shell.prefs
    prefs.open()
    qtbot.waitUntil(lambda: prefs.state.ignored == ("Old",), timeout=WAIT)
    prefs.act("skip", "add", -1, "_Incoming")
    qtbot.waitUntil(lambda: ("_Incoming",) in seen, timeout=WAIT)
    qtbot.waitUntil(lambda: not shell.library.scanning, timeout=WAIT)
    prefs.act("skip", "remove", 1, "")  # Old: its .musikataignore taken away, then a scan
    assert not os.path.exists(os.path.join(root, "Old", ".musikataignore"))
    qtbot.waitUntil(lambda: len(seen) >= 2, timeout=WAIT)


@pytest.mark.slow
def test_a_root_that_isnt_there_shows_its_settings_unchanged_and_makes_nothing(tmp_path, qapp):
    """R2.10, R1.5.2: nothing is made in the place of a root that isn't there."""
    gone = tmp_path / "usb" / "Music"
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(gone), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    try:
        assert s.prefs.property("locked") == preferences.MISSING_LOCKED
        s.prefs.set("lyrics.save", "both")
        assert s.prefs.property("message") == preferences.MISSING_LOCKED
        assert not os.path.exists(tmp_path / "usb")
    finally:
        s.close()
