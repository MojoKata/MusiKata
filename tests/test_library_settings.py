"""The shared settings (src/musikata_core/settings.py; R13.9, A2.10, R1.5): where they are on each
platform, the configured root read from whatever a person, a sync tool or another version left in
settings.json, and written back keeping everything it doesn't know; this computer's id, made when
it has none; shuffle and repeat (R7.3), read and written the same way.

Why: settings.json is hand-editable (R13.9) and outlives the version that wrote it (A2.10), so it is
data from outside: each shape testing.md's "Shapes" lists for `settings` has its test here."""

import json
import logging
import os
import sys
from datetime import UTC, datetime

import jsonschema
import pytest

from musikata_core import settings

HOME = os.path.join(os.sep, "home", "ana")
SCHEMA = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "src", "musikata_core", "schemas",
    "shared-settings.v1.schema.json",
)  # fmt: skip


def parse(doc):
    return settings.parse(doc if isinstance(doc, str) else json.dumps(doc), HOME)


def test_the_shared_settings_folder_is_r1_5s_on_each_platform():
    env = {"HOME": "/home/ana", "USERPROFILE": "C:\\Users\\ana"}
    assert settings.shared_dir(env, "linux") == os.path.join("/home/ana", ".musikata")
    assert settings.shared_dir(env, "win32") == os.path.join("C:\\Users\\ana", ".musikata")
    assert settings.shared_dir(env, "darwin") == os.path.join(
        "/home/ana", "Library", "Application Support", "MusiKata"
    )
    assert settings.shared_dir({**env, "MUSIKATA_DATA": "/d"}, "linux") == os.path.join(
        "/d", "settings"
    )
    assert settings.shared_path(env, "linux").endswith(os.path.join(".musikata", "settings.json"))


def test_no_file_is_the_first_start_with_nothing_configured(tmp_path):
    got = settings.load(str(tmp_path / "settings.json"), HOME)
    assert got == settings.Shared() and got.root is None and got.watch is True


def test_a2_10s_example_gives_its_root_watch_and_computer():
    got = parse({"format": 1, "computer": {"id": "b2c4", "name": "Studio-PC"},
                 "library": {"root": "/home/ana/Music", "watch": False}})  # fmt: skip
    assert (got.root, got.watch, got.computer_id, got.computer_name) == (
        os.path.normpath("/home/ana/Music"), False, "b2c4", "Studio-PC"
    )  # fmt: skip
    assert got.problems == () and got.newer is False


@pytest.mark.parametrize("text", ["", "{", '{"format": 1, "library": {"root": "/ho', "\x00\x00"])
def test_a_file_empty_or_cut_short_by_a_sync_takes_the_defaults_and_says_so(text):
    got = parse(text)
    assert got.root is None and got.data == {} and "isn't JSON" in got.problems[0]


@pytest.mark.parametrize("doc", [[], '"Music"', 1, None])
def test_a_file_that_isnt_an_object_takes_the_defaults(doc):
    got = parse(doc)
    assert got.root is None and "isn't a JSON object" in got.problems[0]


def test_a_bom_from_notepad_is_read_past():
    got = parse("\ufeff" + json.dumps({"format": 1, "library": {"root": "/m"}}))
    assert got.root == os.path.normpath("/m") and got.problems == ()


def test_fields_in_another_order_and_unknown_ones_are_read_and_kept():
    doc = {"online": {"allowed": True}, "library": {"skip_me": 1, "root": "/m"}, "format": 1,
           "later_group": {"x": [1]}}  # fmt: skip
    got = parse(doc)
    assert got.root == os.path.normpath("/m") and got.data == doc


def test_a_newer_format_is_read_for_what_it_can_and_marked_never_to_be_written():
    got = parse({"format": 2, "library": {"root": "/m"}})
    assert got.newer and got.root == os.path.normpath("/m")
    assert "newer MusiKata" in got.problems[0]


@pytest.mark.parametrize("fmt", ["1", 1.0, True, None])
def test_a_format_missing_or_not_a_number_is_read_as_this_one(fmt):
    doc = {"library": {"root": "/m"}} if fmt is None else {"format": fmt, "library": {"root": "/m"}}
    got = parse(doc)
    assert got.root == os.path.normpath("/m") and not got.newer
    assert (got.problems == ()) == (fmt is None)


@pytest.mark.parametrize(
    "library, root, problem",
    [
        ({}, None, ""),
        ({"root": None}, None, ""),
        ({"root": ""}, None, ""),
        ({"root": 42}, None, "isn't a path"),
        ({"root": ["/m"]}, None, "isn't a path"),
        ({"root": "Music"}, None, "isn't a whole path"),
        ({"root": "~/Music"}, os.path.join(HOME, "Music"), ""),
        ({"root": "~"}, HOME, ""),
        ({"root": "/media/usb/Music/"}, os.path.normpath("/media/usb/Music"), ""),
        ("Music", None, "library isn't a group"),
    ],
)
def test_the_root_missing_null_empty_not_text_relative_or_with_a_tilde(library, root, problem):
    got = parse({"format": 1, "library": library})
    assert got.root == root
    assert (problem in got.problems[0]) if problem else got.problems == ()


@pytest.mark.parametrize("watch, problems", [(True, 0), (False, 0), ("yes", 1), (1, 1), (None, 1)])
def test_watch_that_isnt_true_or_false_is_on(watch, problems):
    got = parse({"format": 1, "library": {"watch": watch}})
    assert got.watch is (watch if isinstance(watch, bool) else True)
    assert len(got.problems) == problems


def test_a2_10s_playback_gives_the_device_replaygain_and_its_pre_amp():
    example = {"device": None, "replaygain": "album", "replaygain_default": -6.0, "resume": True,
               "shuffle": False, "repeat": "off"}  # fmt: skip
    got = parse({"format": 1, "playback": example})
    assert got.playback == settings.Playback(None, "album", -6.0) == settings.Shared().playback
    dac = "alsa_output.usb-DAC.analog-stereo"
    chosen = parse({"format": 1, "playback": {"device": dac, "replaygain": "track",
                                              "replaygain_default": -9}})  # fmt: skip
    assert chosen.playback == settings.Playback(dac, "track", -9.0)
    assert chosen.problems == () and parse({"format": 1}).playback == settings.Playback()


@pytest.mark.parametrize(
    "playback, want, problem",
    [
        ("loud", settings.Playback(), "playback isn't a group"),
        ({"device": 3}, settings.Playback(), "isn't a device's id"),
        ({"device": ""}, settings.Playback(), "isn't a device's id"),
        ({"replaygain": " Track "}, settings.Playback(replaygain="track"), ""),
        ({"replaygain": "OFF"}, settings.Playback(replaygain="off"), ""),
        ({"replaygain": "smart"}, settings.Playback(), "isn't album, track or off"),
        ({"replaygain": None}, settings.Playback(), "isn't album, track or off"),
        ({"replaygain_default": "-8.5 dB"}, settings.Playback(replaygain_default=-8.5), ""),
        ({"replaygain_default": "-3"}, settings.Playback(replaygain_default=-3.0), ""),
        ({"replaygain_default": "quiet"}, settings.Playback(), "isn't a number of dB"),
        ({"replaygain_default": True}, settings.Playback(), "isn't a number of dB"),
        ({"replaygain_default": None}, settings.Playback(), "isn't a number of dB"),
    ],
)
def test_playback_values_broken_in_another_case_or_as_text(playback, want, problem):
    got = parse({"format": 1, "playback": playback})
    assert got.playback == want
    assert (problem in got.problems[0]) if problem else got.problems == ()


def test_a_pre_amp_that_isnt_finite_takes_its_default():
    got = parse('{"format": 1, "playback": {"replaygain_default": NaN}}')  # Python's json reads it
    assert got.playback.replaygain_default == -6.0 and "isn't a number of dB" in got.problems[0]


@pytest.mark.parametrize("computer, cid", [({"id": "x"}, "x"), ({"id": ""}, None),
                                           ({"id": 7}, None), ("x", None), ({}, None)])  # fmt: skip
def test_a_computer_missing_or_with_a_broken_id_has_none(computer, cid):
    assert parse({"format": 1, "computer": computer}).computer_id == cid


def test_choosing_a_root_writes_a_file_valid_under_its_schema_with_a_new_computer_id(tmp_path):
    path = str(tmp_path / "s" / "settings.json")
    assert settings.choose_root(path, HOME, "/home/ana/Music", "Studio-PC")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert doc["library"] == {"root": "/home/ana/Music"} and doc["format"] == 1
    assert doc["computer"]["name"] == "Studio-PC" and len(doc["computer"]["id"]) == 36
    assert settings.load(path, HOME).root == os.path.normpath("/home/ana/Music")
    assert os.listdir(tmp_path / "s") == ["settings.json"]  # no temporary file left


def test_choosing_a_root_keeps_what_it_doesnt_know_and_the_computers_id():
    read = parse({"format": 1, "computer": {"id": "b2c4", "name": "Studio-PC", "x": 1},
                  "library": {"root": "/old", "watch": False, "later": [1]},
                  "appearance": {"theme": "light"}, "later_group": {"y": 2}})  # fmt: skip
    doc = settings.with_root(read, "/new", "Other", lambda: "never")
    assert doc == {"format": 1, "computer": {"id": "b2c4", "name": "Studio-PC", "x": 1},
                   "library": {"root": "/new", "watch": False, "later": [1]},
                   "appearance": {"theme": "light"}, "later_group": {"y": 2}}  # fmt: skip


def test_a_broken_computer_or_library_is_replaced_when_the_root_is_written():
    read = parse({"format": "1", "computer": {"id": 7}, "library": "Music"})
    doc = settings.with_root(read, "/new", "Studio-PC", lambda: "made")
    assert doc["format"] == 1 and doc["library"] == {"root": "/new"}
    assert doc["computer"] == {"id": "made", "name": "Studio-PC"}


def test_a_newer_formats_file_is_never_written(tmp_path, caplog):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 2, "library": {"root": "/m"}}))
    with caplog.at_level(logging.WARNING):
        assert not settings.choose_root(str(path), HOME, "/other", "PC")
    assert json.loads(path.read_text())["format"] == 2
    assert "newer MusiKata" in caplog.text


def test_a_broken_file_is_logged_and_written_anew(tmp_path, caplog):
    path = tmp_path / "settings.json"
    path.write_text('{"format": 1, "libr')
    with caplog.at_level(logging.WARNING):
        assert settings.choose_root(str(path), HOME, "/m", "PC")
    assert "isn't JSON" in caplog.text and "written anew" in caplog.text
    assert settings.load(str(path), HOME).root == os.path.normpath("/m")


def test_a_sync_tools_conflicted_copy_beside_it_is_not_read(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"format": 1, "library": {"root": "/a"}}))
    (tmp_path / "settings (Studio-PC's conflicted copy).json").write_text(
        json.dumps({"format": 1, "library": {"root": "/b"}})
    )
    assert settings.load(str(tmp_path / "settings.json"), HOME).root == os.path.normpath("/a")


def test_a_file_that_cant_be_read_or_written_is_logged(tmp_path, caplog):
    folder = tmp_path / "settings.json"
    folder.mkdir()  # a folder where the file should be: neither read nor replaced
    with caplog.at_level(logging.WARNING):
        got = settings.load(str(folder), HOME)
        assert not settings.save(str(folder), {"format": 1}, "a test")
    assert got.root is None and "couldn't be read" in got.problems[0]
    assert "couldn't read" in caplog.text and "couldn't write" in caplog.text


# ---------- shuffle and repeat (R7.3), and this computer's id (A2.8) ----------


def test_shuffle_and_repeat_are_read_from_playback():
    got = parse({"format": 1, "playback": {"shuffle": True, "repeat": "all"}})
    assert got.playback == settings.Playback(shuffle=True, repeat="all") and got.problems == ()
    assert (settings.Playback().shuffle, settings.Playback().repeat) == (False, "off")


@pytest.mark.parametrize(
    "playback, want, problem",
    [
        ({"shuffle": "yes"}, settings.Playback(), "playback.shuffle isn't true or false"),
        ({"shuffle": 1}, settings.Playback(), "playback.shuffle isn't true or false"),
        ({"shuffle": None}, settings.Playback(), "playback.shuffle isn't true or false"),
        ({"repeat": " One "}, settings.Playback(repeat="one"), ""),
        ({"repeat": "ALL"}, settings.Playback(repeat="all"), ""),
        ({"repeat": "twice"}, settings.Playback(), "isn't off, all or one"),
        ({"repeat": True}, settings.Playback(), "isn't off, all or one"),
        ({"repeat": None}, settings.Playback(), "isn't off, all or one"),
    ],
)
def test_shuffle_and_repeat_broken_in_another_case_or_type(playback, want, problem):
    got = parse({"format": 1, "playback": playback})
    assert got.playback == want
    assert (problem in got.problems[0]) if problem else got.problems == ()


def test_shuffle_or_repeat_set_keeps_the_rest_of_the_file_valid_under_its_schema(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "format": 1, "computer": {"id": "b2c4", "name": "Studio-PC"},
        "library": {"root": "/home/ana/Music"}, "later_group": {"y": 2},
        "playback": {"device": "dac", "replaygain": "track", "later": [1]},
    }))  # fmt: skip
    assert settings.set_playback(str(path), HOME, "Other", shuffle=True)
    assert settings.set_playback(str(path), HOME, "Other", repeat="one")
    doc = json.loads(path.read_text())
    assert doc == {
        "format": 1, "computer": {"id": "b2c4", "name": "Studio-PC"},
        "library": {"root": "/home/ana/Music"}, "later_group": {"y": 2},
        "playback": {"device": "dac", "replaygain": "track", "later": [1], "shuffle": True,
                     "repeat": "one"},
    }  # fmt: skip
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert settings.load(str(path), HOME).playback == settings.Playback(
        "dac", "track", shuffle=True, repeat="one"
    )


def test_shuffle_set_with_no_file_makes_one_with_this_computers_id(tmp_path):
    path = str(tmp_path / "s" / "settings.json")
    assert settings.set_playback(path, HOME, "Studio-PC", shuffle=True)
    got = settings.load(path, HOME)
    assert got.playback.shuffle and got.computer_name == "Studio-PC" and got.computer_id


def test_shuffle_and_repeat_never_go_into_a_newer_or_unreadable_file(tmp_path, caplog):
    newer, cut = tmp_path / "newer.json", tmp_path / "cut.json"
    newer.write_text(json.dumps({"format": 2, "library": {"root": "/m"}}))
    cut.write_text('{"format": 1, "library": {"root": "/home/ana/Mus')  # a sync in progress
    with caplog.at_level(logging.WARNING):
        assert not settings.set_playback(str(newer), HOME, "PC", shuffle=True)
        assert not settings.set_playback(str(cut), HOME, "PC", repeat="all")
    assert json.loads(newer.read_text())["format"] == 2
    assert cut.read_text() == '{"format": 1, "library": {"root": "/home/ana/Mus'
    assert "newer MusiKata" in caplog.text and "left as it is" in caplog.text


def test_the_visualization_is_read_from_appearance_waveform_by_default():
    got = parse({"format": 1, "appearance": {"theme": "dark", "visualization": "none"}})
    assert got.appearance == settings.Appearance("none", theme="dark") and got.problems == ()
    assert parse({"format": 1}).appearance.visualization == "waveform"


@pytest.mark.parametrize(
    "appearance, want, problem",
    [
        ({"visualization": " Analyzer "}, "analyzer", ""),
        ({"visualization": "NONE"}, "none", ""),
        ({"visualization": "Radial_Wave"}, "radial_wave", ""),  # R11.5, #170
        ({"visualization": "radial"}, "waveform", "isn't waveform, analyzer, radial_breath"),
        ({"visualization": "3d"}, "waveform", "isn't waveform, analyzer, radial_breath"),
        ({"visualization": " Cymatic"}, "cymatic", ""),  # R11.6, #172
        ({"visualization": 2}, "waveform", "cymatic or none"),
        ({"visualization": None}, "waveform", "cymatic or none"),
        ([], "waveform", "appearance isn't a group"),
    ],
)
def test_the_visualization_broken_in_another_case_or_type(appearance, want, problem):
    got = parse({"format": 1, "appearance": appearance})
    assert got.appearance.visualization == want
    assert (problem in got.problems[0]) if problem else got.problems == ()


def test_the_visualization_set_keeps_the_rest_of_the_file_valid_under_its_schema(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "format": 1, "computer": {"id": "b2c4", "name": "Studio-PC"},
        "appearance": {"theme": "dark", "tint": False, "later": 1},
    }))  # fmt: skip
    assert settings.set_appearance(str(path), HOME, "Other", visualization="none")
    doc = json.loads(path.read_text())
    assert doc["appearance"] == {
        "theme": "dark",
        "tint": False,
        "later": 1,
        "visualization": "none",
    }
    assert doc["computer"] == {"id": "b2c4", "name": "Studio-PC"}
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert settings.load(str(path), HOME).appearance.visualization == "none"
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps({"format": 2}))
    assert not settings.set_appearance(str(newer), HOME, "PC", visualization="none")


@pytest.mark.parametrize("radial", [*settings.RADIALS, "cymatic"])
def test_each_radial_analyzer_is_kept_valid_under_the_schema_with_format_1(tmp_path, radial):
    # added to format 1's values (A2.10): an older MusiKata reads one as a value it can't use and
    # takes Waveform, as it does any other, and keeps the file's other fields
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"theme": "dark"}}))
    assert settings.set_appearance(str(path), HOME, "Other", visualization=radial)
    doc = json.loads(path.read_text())
    assert doc["format"] == 1 and doc["appearance"]["visualization"] == radial
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert settings.load(str(path), HOME).appearance.visualization == radial
    assert (
        radial in settings.VISUALIZATIONS[:-1] and settings.VISUALIZATIONS[-1] == settings.CLEARED
    )


@pytest.mark.parametrize(
    "appearance, want, problem",
    [
        ({}, "medium", ""),
        ({"cymatic_sand": " Fine"}, "fine", ""),
        ({"cymatic_sand": "coarse"}, "coarse", ""),
        (
            {"cymatic_sand": "sandy"},
            "medium",
            "appearance.cymatic_sand isn't fine or medium or coarse",
        ),
        ({"cymatic_sand": 3}, "medium", "appearance.cymatic_sand isn't"),
    ],
)
def test_cymatics_sand_is_read_from_appearance_medium_by_default(appearance, want, problem):
    got = parse({"format": 1, "appearance": appearance})
    assert got.appearance.cymatic_sand == want
    assert (problem in got.problems[0]) if problem else got.problems == ()
    assert settings.shared_values(got)["appearance"]["cymatic_sand"] == want


def test_cymatics_sand_set_is_kept_valid_under_the_schema_with_format_1(tmp_path):
    # a field added within format 1 (A2.10): an older MusiKata doesn't read it, and keeps it
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"theme": "dark", "later": 1}}))
    assert settings.set_appearance(str(path), HOME, "Other", cymatic_sand="coarse")
    doc = json.loads(path.read_text())
    assert doc["format"] == 1
    assert doc["appearance"] == {"theme": "dark", "later": 1, "cymatic_sand": "coarse"}
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert settings.load(str(path), HOME).appearance.cymatic_sand == "coarse"
    assert settings.CYMATIC_SANDS == ("fine", "medium", "coarse")


@pytest.mark.parametrize(
    "appearance, cycle, seconds, problem",
    [
        ({}, False, 15, ""),
        ({"cymatic_cycle": True, "cymatic_cycle_seconds": 60}, True, 60, ""),
        ({"cymatic_cycle_seconds": "30"}, False, 30, ""),  # as a person may write it
        ({"cymatic_cycle_seconds": 10.0}, False, 10, ""),
        ({"cymatic_cycle": "yes"}, False, 15, "appearance.cymatic_cycle isn't true or false"),
        (
            {"cymatic_cycle_seconds": 20},
            False,
            15,
            "appearance.cymatic_cycle_seconds isn't 10, 15, 30 or 60 seconds: 20; 15",
        ),
        ({"cymatic_cycle_seconds": True}, False, 15, "appearance.cymatic_cycle_seconds isn't"),
        ({"cymatic_cycle_seconds": "15 s"}, False, 15, "appearance.cymatic_cycle_seconds isn't"),
        ({"cymatic_cycle_seconds": None}, False, 15, "appearance.cymatic_cycle_seconds isn't"),
    ],
)
def test_cymatics_cycle_is_read_from_appearance_off_and_15_seconds_by_default(
    appearance, cycle, seconds, problem
):
    got = parse({"format": 1, "appearance": appearance})
    assert (got.appearance.cymatic_cycle, got.appearance.cymatic_cycle_seconds) == (cycle, seconds)
    assert type(got.appearance.cymatic_cycle_seconds) is int
    assert (problem in got.problems[0]) if problem else got.problems == ()
    values = settings.shared_values(got)["appearance"]
    assert (values["cymatic_cycle"], values["cymatic_cycle_seconds"]) == (cycle, seconds)


def test_cymatics_cycle_set_is_kept_valid_under_the_schema_with_format_1(tmp_path):
    # fields added within format 1 (A2.10): an older MusiKata doesn't read them, and keeps them
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"theme": "dark", "later": 1}}))
    assert settings.set_appearance(str(path), HOME, "Other", cymatic_cycle=True)
    assert settings.set_appearance(str(path), HOME, "Other", cymatic_cycle_seconds=30)
    doc = json.loads(path.read_text())
    assert doc["format"] == 1
    assert doc["appearance"] == {
        "theme": "dark", "later": 1, "cymatic_cycle": True, "cymatic_cycle_seconds": 30,
    }  # fmt: skip
    with open(SCHEMA, encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.validate(doc, schema)
    doc["appearance"]["cymatic_cycle_seconds"] = 20
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, schema)
    got = settings.load(str(path), HOME).appearance
    assert (got.cymatic_cycle, got.cymatic_cycle_seconds) == (True, 30)
    assert settings.CYMATIC_CYCLES == (10, 15, 30, 60)


def test_the_analyzers_bands_and_seconds_are_read_from_appearance_96_and_3_by_default():
    got = parse({"format": 1, "appearance": {"analyzer_bands": 128, "analyzer_seconds": 6}})
    assert got.appearance == settings.Appearance("waveform", 128, 6.0) and got.problems == ()
    assert parse({"format": 1}).appearance == settings.Appearance("waveform", 96, 3.0)


@pytest.mark.parametrize(
    "appearance, bands, seconds, problem",
    [
        ({"analyzer_bands": "48", "analyzer_seconds": " 1.5 "}, 48, 1.5, ""),
        ({"analyzer_bands": 96.0, "analyzer_seconds": 4}, 96, 4.0, ""),  # a hand edit
        ({"analyzer_bands": 64}, 96, 3.0, "analyzer_bands isn't 48, 96 or 128"),
        ({"analyzer_bands": True}, 96, 3.0, "analyzer_bands isn't 48, 96 or 128"),
        ({"analyzer_bands": None}, 96, 3.0, "analyzer_bands isn't 48, 96 or 128"),
        ({"analyzer_bands": "many"}, 96, 3.0, "analyzer_bands isn't 48, 96 or 128"),
        ({"analyzer_seconds": 0}, 96, 3.0, "analyzer_seconds isn't 1 to 12 seconds"),
        ({"analyzer_seconds": 60}, 96, 3.0, "analyzer_seconds isn't 1 to 12 seconds"),
        ({"analyzer_seconds": float("nan")}, 96, 3.0, "analyzer_seconds isn't 1 to 12 seconds"),
        ({"analyzer_seconds": "3 s"}, 96, 3.0, "analyzer_seconds isn't 1 to 12 seconds"),
        ({"analyzer_seconds": False}, 96, 3.0, "analyzer_seconds isn't 1 to 12 seconds"),
    ],
)
def test_the_analyzers_bands_and_seconds_broken_out_of_range_or_as_text(
    appearance, bands, seconds, problem
):
    got = parse({"format": 1, "appearance": appearance})
    assert (got.appearance.analyzer_bands, got.appearance.analyzer_seconds) == (bands, seconds)
    assert (problem in got.problems[0]) if problem else got.problems == ()


def test_the_analyzers_bands_and_seconds_set_keep_the_file_valid_under_its_schema(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"visualization": "analyzer"}}))
    assert settings.set_appearance(str(path), HOME, "PC", analyzer_bands=128)
    assert settings.set_appearance(str(path), HOME, "PC", analyzer_seconds=1.5)
    doc = json.loads(path.read_text())
    assert doc["appearance"] == {
        "visualization": "analyzer", "analyzer_bands": 128, "analyzer_seconds": 1.5
    }  # fmt: skip
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert settings.load(str(path), HOME).appearance == settings.Appearance("analyzer", 128, 1.5)


def test_this_computers_id_is_the_files_else_made_once_and_kept(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "library": {"root": "/m"}, "later": 1}))
    made = settings.computer_id(str(path), HOME, "Studio-PC")
    assert made and settings.computer_id(str(path), HOME, "Other") == made
    doc = json.loads(path.read_text())
    assert doc["computer"] == {"id": made, "name": "Studio-PC"} and doc["later"] == 1
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps({"format": 2}))
    assert settings.computer_id(str(newer), HOME, "PC") is None
    assert json.loads(newer.read_text()) == {"format": 2}


# ---------- the root's own settings.json: what writing tags needs (R13.3, R4.7.1, R4.7.2) ---

ROOT_EXAMPLE = {
    "format": 1,
    "tags": {"id3_version": "2.3", "write_ratings": True, "rating_scale": "windows-media",
             "history": True, "history_days": 90, "articles": ["The", "A", "An"],
             "keep_modified_times": True},
    "skip": ["_Incoming/Unsorted"],
}  # fmt: skip


def test_the_roots_own_settings_give_the_id3_version_and_whether_times_are_kept(tmp_path):
    """A2.10's example, held to its schema, read; and a root without the file, or the file
    without the group, writes ID3v2.4 and updates modification times (R4.7.1, R4.7.2)."""
    schema = SCHEMA.replace("shared-settings", "root-settings")
    with open(schema, encoding="utf-8") as f:
        jsonschema.validate(ROOT_EXAMPLE, json.load(f))
    root = tmp_path / "Music"
    assert settings.root_tags(str(root)) == settings.RootTags("2.4", False)
    (root / ".musikata").mkdir(parents=True)
    with open(settings.root_path(str(root)), "w", encoding="utf-8") as f:
        json.dump(ROOT_EXAMPLE, f)
    assert settings.root_tags(str(root)) == settings.RootTags("2.3", True)
    assert settings.parse_root_tags('{"format": 1}') == settings.RootTags()
    assert settings.parse_root_tags('{"format": 3, "tags": {"id3_version": "2.3"}}') == (
        settings.RootTags("2.3")
    )  # a newer format: read for what it can


@pytest.mark.parametrize(
    "tags, want, problem",
    [
        ({"id3_version": 2.3}, ("2.3", False), None),  # a number, as a person writes it
        ({"id3_version": "v2.3"}, ("2.3", False), None),
        ({"id3_version": "ID3v2.4 "}, ("2.4", False), None),
        ({"id3_version": "2.2"}, ("2.4", False), "isn't 2.3 or 2.4"),
        ({"id3_version": True}, ("2.4", False), "isn't 2.3 or 2.4"),
        ({"id3_version": None}, ("2.4", False), "isn't 2.3 or 2.4"),
        ({"keep_modified_times": "yes"}, ("2.4", False), "isn't true or false"),
        ("2.3", ("2.4", False), "tags isn't a group"),
    ],
)
def test_the_roots_tags_values_broken_or_in_another_form(tags, want, problem):
    found = settings.parse_root_tags(json.dumps({"format": 1, "tags": tags}))
    assert (found.id3_version, found.keep_modified_times) == want
    assert [p for p in found.problems if problem in p] if problem else not found.problems


def test_the_roots_own_settings_give_the_change_historys_switch_and_days():
    """R4.9, R13.3: Keep a history of tag changes (on), and for how many days (90)."""
    found = settings.parse_root_tags(json.dumps(ROOT_EXAMPLE))
    assert (found.history, found.history_days) == (True, 90)
    off = settings.parse_root_tags('{"format": 1, "tags": {"history": false, "history_days": 7}}')
    assert (off.history, off.history_days, off.problems) == (False, 7, ())
    assert (settings.RootTags().history, settings.RootTags().history_days) == (True, 90)


@pytest.mark.parametrize(
    "tags, want, problem",
    [
        ({"history_days": "30"}, (True, 30), None),  # as text, as a person writes it
        ({"history_days": 30.0}, (True, 30), None),
        ({"history_days": " 30 "}, (True, 30), None),
        ({"history_days": 0}, (True, 90), "isn't a number of days"),
        ({"history_days": -5}, (True, 90), "isn't a number of days"),
        ({"history_days": 2.5}, (True, 90), "isn't a number of days"),
        ({"history_days": True}, (True, 90), "isn't a number of days"),
        ({"history_days": None}, (True, 90), "isn't a number of days"),
        ({"history_days": "a month"}, (True, 90), "isn't a number of days"),
        ({"history_days": float("nan")}, (True, 90), "isn't a number of days"),
        ({"history": "off"}, (True, 90), "tags.history isn't true or false"),
        ({"history": 0}, (True, 90), "tags.history isn't true or false"),
        ({"history": None}, (True, 90), "tags.history isn't true or false"),
    ],
)
def test_the_change_historys_settings_broken_or_in_another_form(tags, want, problem):
    """R13.9: a broken value is reported in the log and its default used."""
    found = settings.parse_root_tags(json.dumps({"format": 1, "tags": tags}))
    assert (found.history, found.history_days) == want
    assert [p for p in found.problems if problem in p] if problem else not found.problems


def test_the_roots_own_settings_give_where_ratings_are_kept_and_their_scale():
    """R10.3, R10.4.1, R13.3: Write ratings into the files (on), and the rating scale in files
    (Windows Media, else MusiKata's own), as A2.10 names them."""
    found = settings.parse_root_tags(json.dumps(ROOT_EXAMPLE))
    assert (found.write_ratings, found.rating_scale) == (True, "windows-media")
    beside = settings.parse_root_tags(
        '{"format": 1, "tags": {"write_ratings": false, "rating_scale": "musikata"}}'
    )
    assert (beside.write_ratings, beside.rating_scale, beside.problems) == (False, "musikata", ())
    assert (settings.RootTags().write_ratings, settings.RootTags().rating_scale) == (
        True, "windows-media",
    )  # fmt: skip


@pytest.mark.parametrize(
    "tags, want, problem",
    [
        ({"rating_scale": "Windows Media"}, (True, "windows-media"), None),  # as a person writes it
        ({"rating_scale": "windows_media"}, (True, "windows-media"), None),
        ({"rating_scale": " MusiKata "}, (True, "musikata"), None),
        ({"rating_scale": "itunes"}, (True, "windows-media"), "isn't windows-media or musikata"),
        ({"rating_scale": 5}, (True, "windows-media"), "isn't windows-media or musikata"),
        ({"rating_scale": None}, (True, "windows-media"), "isn't windows-media or musikata"),
        ({"write_ratings": "no"}, (True, "windows-media"), "write_ratings isn't true or false"),
        ({"write_ratings": 0}, (True, "windows-media"), "write_ratings isn't true or false"),
        ({"write_ratings": None}, (True, "windows-media"), "write_ratings isn't true or false"),
    ],
)
def test_the_ratings_settings_broken_or_in_another_form(tags, want, problem):
    """R13.9: a broken value is reported in the log and its default used."""
    found = settings.parse_root_tags(json.dumps({"format": 1, "tags": tags}))
    assert (found.write_ratings, found.rating_scale) == want
    assert [p for p in found.problems if problem in p] if problem else not found.problems


@pytest.mark.parametrize("text", ["", '{"format": 1, "tags": {', "[1, 2]", '﻿{"tags": 5}'])
def test_a_roots_file_empty_cut_short_or_not_an_object_writes_with_the_defaults(text):
    found = settings.parse_root_tags(text)
    assert (found.id3_version, found.keep_modified_times) == ("2.4", False) and found.problems


def test_a_roots_file_that_cant_be_read_or_with_problems_is_logged(tmp_path, caplog):
    folder = tmp_path / ".musikata"
    folder.mkdir()
    (folder / "settings.json").write_text('{"tags": {"id3_version": "3"}}', encoding="utf-8")
    assert settings.root_tags(str(tmp_path)).id3_version == "2.4"
    assert "isn't 2.3 or 2.4" in caplog.text
    (folder / "settings.json").unlink()
    (folder / "settings.json").mkdir()  # a folder where the file should be: it can't be read
    found = settings.root_tags(str(tmp_path))
    assert (found.id3_version, found.keep_modified_times) == ("2.4", False) and found.problems
    assert "writing tags takes the defaults" in caplog.text


def test_the_roots_own_settings_give_the_genre_list_and_the_genres_said_to_be_the_same():
    """R9.5, R9.6, R13.3: the Genre list (None until set: the built-in one) and the groups of
    genres the user has said are the same, as A2.10 names them."""
    assert (settings.RootTags().genres, settings.RootTags().same_genres) == (None, ())
    found = settings.parse_root_tags(json.dumps({"format": 1, "tags": {
        "genres": ["Jazz", " Soul ", "", "Jazz"],
        "same_genres": [["Electronic", "Electronica"], [" Synthwave", "Retrowave", ""]],
    }}))  # fmt: skip
    assert found.genres == ("Jazz", "Soul") and found.problems == ()
    assert found.same_genres == (("Electronic", "Electronica"), ("Synthwave", "Retrowave"))
    assert settings.parse_root_tags('{"format": 1, "tags": {"genres": []}}').genres == ()


@pytest.mark.parametrize(
    "tags, problem",
    [
        ({"genres": "Jazz"}, "tags.genres isn't a list of genres"),
        ({"genres": ["Jazz", 5]}, "tags.genres isn't a list of genres"),
        ({"same_genres": {"Electronic": "Electronica"}}, "isn't a list of groups"),
        ({"same_genres": [["Electronic"]]}, "a group that isn't two genres or more"),
        ({"same_genres": [["Electronic", " "]]}, "a group that isn't two genres or more"),
        ({"same_genres": ["Electronic", "Electronica"]}, "a group that isn't two genres or more"),
        ({"same_genres": [["Electronic", None]]}, "a group that isn't two genres or more"),
    ],
)
def test_the_genre_settings_broken_or_in_another_form(tags, problem):
    """R13.9: a broken value is reported and its default used; a broken group alone is left out."""
    found = settings.parse_root_tags(json.dumps({"format": 1, "tags": tags}))
    assert found.genres is None and found.same_genres == ()
    assert [p for p in found.problems if problem in p]
    kept = settings.parse_root_tags(json.dumps({"format": 1, "tags": {
        "same_genres": [["Electronic"], ["Hip-Hop", "Rap"]]}}))  # fmt: skip
    assert kept.same_genres == (("Hip-Hop", "Rap"),) and len(kept.problems) == 1


def test_the_roots_own_settings_give_the_users_path_patterns_tried_before_the_presets():
    """R3.3, R13.4: the `patterns` group's `user`, as A2.10 names it, each once, in order."""
    assert settings.RootTags().patterns == ()
    found = settings.parse_root_tags(json.dumps({"format": 1, "patterns": {
        "user": ["{artist}/{album}/{track} - {title}", " {artist} - {title} ",
                 "{artist}/{album}/{track} - {title}", "{not a token}"],
        "organize": "{albumartist}/{album}/{track} - {title}",
    }}))  # fmt: skip
    assert found.patterns == ("{artist}/{album}/{track} - {title}", "{artist} - {title}",
                              "{not a token}")  # fmt: skip
    assert found.problems == ()


@pytest.mark.parametrize(
    "group, problem",
    [
        ("{artist} - {title}", "patterns isn't a group"),
        ({"user": "{artist} - {title}"}, "patterns.user isn't a list of patterns"),
        ({"user": ["{title}", 5, None, "  "]}, "patterns.user holds what isn't a pattern"),
    ],
)
def test_the_users_patterns_broken_or_in_another_form(group, problem):
    found = settings.parse_root_tags(json.dumps({"format": 1, "patterns": group}))
    assert [p for p in found.problems if problem in p]
    assert found.patterns in ((), ("{title}",))


@pytest.mark.parametrize(
    ("group", "layout", "problem"),
    [
        ({}, None, ""),
        ({"organize": " {artist}/{album}/{track:02} {title} "},
         "{artist}/{album}/{track:02} {title}", ""),
        ({"organize": ""}, None, "patterns.organize isn't a layout"),
        ({"organize": 5}, None, "patterns.organize isn't a layout"),
        ("x", None, "patterns isn't a group"),
    ],
)  # fmt: skip
def test_the_roots_own_settings_give_organize_files_layout(group, layout, problem):
    """R12.1, A2.10: the `patterns` group's `organize`, Organize files' layout (R13 edits it);
    the default when it has none or it isn't text."""
    found = settings.parse_root_tags(json.dumps({"format": 1, "patterns": group}))
    assert found.layout == layout
    assert any(problem in p for p in found.problems) if problem else not found.problems


# ---------- the Lyrics switch (R17.3), and where saved lyrics go (R13.11) ----------


@pytest.mark.parametrize(
    "appearance, on, problem",
    [
        ({"lyrics": True}, True, ""),
        ({}, False, ""),
        ({"lyrics": "true"}, False, "appearance.lyrics isn't true or false"),
        ({"lyrics": 1}, False, "appearance.lyrics isn't true or false"),
        ({"lyrics": None}, False, "appearance.lyrics isn't true or false"),
    ],
)
def test_the_lyrics_switch_is_read_from_appearance_off_by_default(appearance, on, problem):
    got = parse({"format": 1, "appearance": appearance})
    assert got.appearance.lyrics is on
    assert (problem in got.problems[0]) if problem else got.problems == ()


def test_the_lyrics_switch_set_keeps_the_file_valid_under_its_schema(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"visualization": "none", "x": 1}}))
    assert settings.set_appearance(str(path), HOME, "PC", lyrics=True)
    doc = json.loads(path.read_text())
    assert doc["appearance"] == {"visualization": "none", "x": 1, "lyrics": True}
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    assert settings.load(str(path), HOME).appearance.lyrics is True


@pytest.mark.parametrize(
    "text, save, problem",
    [
        ('{"format": 1, "lyrics": {"save": "tags"}}', "tags", ""),
        ('﻿{"lyrics": {"save": " Both "}}', "both", ""),
        ('{"format": 1}', "lrc", ""),
        ('{"lyrics": {}}', "lrc", ""),
        ('{"lyrics": {"save": "id3"}}', "lrc", "lyrics.save isn't lrc, tags or both"),
        ('{"lyrics": {"save": null}}', "lrc", "lyrics.save isn't lrc, tags or both"),
        ('{"lyrics": "tags"}', "lrc", "lyrics isn't a group"),
        ("[]", "lrc", "it isn't a JSON object"),
        ('{"lyrics": {"save": "t', "lrc", "it isn't JSON"),
    ],
)
def test_where_saved_lyrics_go_is_the_roots_lyrics_save_lrc_by_default(text, save, problem):
    """R13.11, A2.10: the root's `lyrics.save`, in any case and with spaces around it."""
    got, problems = settings.parse_root_lyrics(text)
    assert got == save
    assert (problem in problems[0]) if problem else problems == ()


def test_the_roots_lyrics_setting_is_read_from_its_settings_json(tmp_path, caplog):
    root = tmp_path / "Music"
    assert settings.root_lyrics(str(root)) == "lrc"  # no file
    (root / ".musikata").mkdir(parents=True)
    path = root / ".musikata" / "settings.json"
    path.write_text('{"format": 1, "lyrics": {"save": "both"}}')
    assert settings.root_lyrics(str(root)) == "both"
    path.write_text('{"format": 1, "lyrics": {"save": 3}}')
    assert settings.root_lyrics(str(root)) == "lrc" and "lyrics.save" in caplog.text
    path.unlink()
    path.mkdir()  # can't be read
    assert settings.root_lyrics(str(root)) == "lrc"


# ---------- the mini player (R15.2, R15.3) and the window's modes (R15.1) ----------


def test_an_older_versions_minimize_for_the_mini_player_isnt_read_and_stays_in_the_file(tmp_path):
    """R13.8's Minimize MusiKata when the mini player opens went with the second window (#143):
    an older version's file still loads, the field neither read nor reported, and kept when the
    file is written, for the older version that reads it (A2.10)."""
    for value in (False, "false", None):
        got = parse({"format": 1, "appearance": {"minimize_for_mini": value, "tint": False}})
        assert got.problems == () and not got.appearance.tint
        assert not hasattr(got.appearance, "minimize_for_mini")
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"minimize_for_mini": False}}))
    assert settings.set_appearance(str(path), HOME, "PC", lyrics=True)
    doc = json.loads(path.read_text())
    assert doc["appearance"] == {"minimize_for_mini": False, "lyrics": True}
    validate(doc, SCHEMA)


def test_the_window_opens_full_size_until_it_closes_as_the_mini_player():
    assert parse({"format": 1}).window == settings.Window("full", None, False)
    got = parse({"format": 1, "window": {"mode": " Mini ", "x": -8, "y": "40", "w": 1100.0,
                                         "h": 700, "maximized": True, "later": 1}})  # fmt: skip
    assert got.window == settings.Window("mini", (-8, 40, 1100, 700), True)
    assert got.problems == ()
    on_top = parse({"format": 1, "window": {"stay_on_top": True}})
    assert on_top.window == settings.Window(stay_on_top=True) and on_top.problems == ()


def test_each_mode_has_its_own_stay_on_top_and_an_older_files_one_is_the_mini_players():
    """R15.2: on in the mini player and off at full size until switched. An older MusiKata kept
    one Stay on top for both modes, in mini_player: it is the mini player's, full size's off."""
    got = parse({"format": 1})
    assert got.mini_player.stay_on_top and not got.window.stay_on_top
    for value in (False, True):
        older = parse({"format": 1, "mini_player": {"layout": "card", "stay_on_top": value},
                       "window": {"mode": "full", "maximized": False}})  # fmt: skip
        assert older.mini_player.stay_on_top is value and not older.window.stay_on_top
        assert older.problems == ()


def test_all_spaces_is_each_modes_own_and_an_older_mini_player_on_top_takes_it_on():
    """R15.2, #146: the pin's All spaces, on for a new mini player and off at full size. An older
    MusiKata had none: its mini player that was on top is on all spaces too, one that wasn't stays
    off, and full size's is off."""
    got = parse({"format": 1})
    assert got.mini_player.all_spaces and not got.window.all_spaces
    for value in (False, True):
        older = parse({"format": 1, "mini_player": {"layout": "card", "stay_on_top": value},
                       "window": {"mode": "full", "stay_on_top": True}})  # fmt: skip
        assert older.mini_player.all_spaces is value and not older.window.all_spaces
        assert older.problems == ()
    kept = parse({"format": 1, "mini_player": {"stay_on_top": True, "all_spaces": False},
                  "window": {"all_spaces": True}})  # fmt: skip
    assert not kept.mini_player.all_spaces and kept.mini_player.stay_on_top
    assert kept.window == settings.Window(all_spaces=True) and kept.problems == ()


@pytest.mark.parametrize(
    "group, all_spaces, problem",
    [
        ({"all_spaces": "yes"}, True, "mini_player.all_spaces isn't true or false: 'yes'; on"),
        ({"all_spaces": 1}, True, "mini_player.all_spaces isn't true or false"),
        ({"all_spaces": None, "stay_on_top": False}, False,
         "mini_player.all_spaces isn't true or false: None; off"),
        # its Stay on top broken too: both on, as a new one starts
        ({"all_spaces": "no", "stay_on_top": "no"}, True, "mini_player.all_spaces"),
    ],
)  # fmt: skip
def test_the_mini_players_all_spaces_broken_is_as_its_stay_on_top(group, all_spaces, problem):
    got = parse({"format": 1, "mini_player": group})
    assert got.mini_player.all_spaces is all_spaces
    assert any(problem in p for p in got.problems)


@pytest.mark.parametrize(
    "group, window, problem",
    [
        ({"mode": "tiny"}, settings.Window(), "window.mode isn't full or mini"),
        ({"mode": None}, settings.Window(), "window.mode isn't full or mini"),
        ({"mode": "mini", "maximized": "yes"}, settings.Window("mini"),
         "window.maximized isn't true or false"),
        ({"stay_on_top": "yes"}, settings.Window(), "window.stay_on_top isn't true or false"),
        ({"stay_on_top": 1}, settings.Window(), "window.stay_on_top isn't true or false"),
        ({"mode": "mini", "stay_on_top": None}, settings.Window("mini"),
         "window.stay_on_top isn't true or false"),
        ({"all_spaces": "yes"}, settings.Window(),
         "window.all_spaces isn't true or false: 'yes'; off"),
        ({"all_spaces": 0, "stay_on_top": True}, settings.Window(stay_on_top=True),
         "window.all_spaces isn't true or false"),
        ({"x": 10, "y": 10}, settings.Window(), "window isn't a place and size"),
        ({"x": 10, "y": 10, "w": 0, "h": 700}, settings.Window(), "window isn't a place and size"),
        ({"x": 10, "y": 10, "w": "wide", "h": 700}, settings.Window(),
         "window isn't a place and size"),
        ({"x": 1.5, "y": 10, "w": 900, "h": 700}, settings.Window(),
         "window isn't a place and size"),
        ([], settings.Window(), "window isn't a group"),
    ],
)  # fmt: skip
def test_the_window_broken_in_another_case_type_or_shape(group, window, problem):
    got = parse({"format": 1, "window": group})
    assert got.window == window
    assert problem in got.problems[0]


def test_the_window_set_keeps_its_other_fields_and_the_file_valid_under_its_schema(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "window": {"later": 1}}))
    assert settings.set_window(str(path), HOME, "PC", mode="mini", x=30, y=20, w=1100, h=700,
                               maximized=False)  # fmt: skip
    assert settings.set_window(str(path), HOME, "PC", maximized=True)
    assert settings.set_window(str(path), HOME, "PC", stay_on_top=True)
    assert settings.set_window(str(path), HOME, "PC", all_spaces=True)
    doc = json.loads(path.read_text())
    assert doc["window"] == {"later": 1, "mode": "mini", "x": 30, "y": 20, "w": 1100, "h": 700,
                             "maximized": True, "stay_on_top": True,
                             "all_spaces": True}  # fmt: skip
    validate(doc, SCHEMA)
    assert settings.load(str(path), HOME).window == settings.Window(
        "mini", (30, 20, 1100, 700), True, True, True
    )
    assert settings.load(str(path), HOME).mini_player.stay_on_top  # the mini player's, its own
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps({"format": 2}))
    assert not settings.set_window(str(newer), HOME, "PC", mode="full")


def test_the_mini_player_is_read_from_its_group_card_and_on_top_by_default():
    got = parse({
        "format": 1,
        "mini_player": {"layout": "remote", "stay_on_top": False, "later": 1,
                        "places": {"remote": {"x": 1650, "y": 980, "w": 246, "h": 76},
                                   "card": {"x": -40, "y": 80, "w": 300, "h": 582}}},
    })  # fmt: skip
    assert got.problems == ()
    assert got.mini_player == settings.MiniPlayer(
        "remote", False, {"remote": (1650, 980, 246, 76), "card": (-40, 80, 300, 582)}, False
    )
    assert parse({"format": 1}).mini_player == settings.MiniPlayer("card", True, {}, True)


@pytest.mark.parametrize(
    "group, layout, on_top, places, problem",
    [
        ({"layout": " Disc "}, "disc", True, {}, ""),  # as a person writes it
        ({"layout": "Radial_Wave"}, "radial_wave", True, {}, ""),  # #170's
        ({"layout": "radial"}, "card", True, {}, "isn't one of analyzer, card, cover, details"),
        ({"layout": "mini"}, "card", True, {}, "mini_player.layout isn't one of"),
        ({"layout": 3}, "card", True, {}, "mini_player.layout isn't one of"),
        ({"layout": None}, "card", True, {}, "mini_player.layout isn't one of"),
        ({"stay_on_top": "yes"}, "card", True, {}, "mini_player.stay_on_top isn't true or false"),
        ({"stay_on_top": 0}, "card", True, {}, "mini_player.stay_on_top isn't true or false"),
        ([], "card", True, {}, "mini_player isn't a group"),
        ({"places": []}, "card", True, {}, "mini_player.places isn't a group"),
        # a hand edit's numbers as text and whole fractions, a layout's name in another case
        (
            {"places": {"Cover": {"x": "10", "y": 20.0, "w": " 300 ", "h": 300}}},
            "card",
            True,
            {"cover": (10, 20, 300, 300)},
            "",
        ),
        # a newer MusiKata's layout: left in the file, not read
        ({"places": {"wall": {"x": 1, "y": 1, "w": 1, "h": 1}, "7": {}}}, "card", True, {}, ""),
        (
            {"places": {"card": {"x": 1, "y": 1, "w": 300}}},
            "card",
            True,
            {},
            "mini_player.places.card isn't a place and size",
        ),
        (
            {"places": {"card": {"x": 1, "y": 1, "w": 0, "h": 5}}},
            "card",
            True,
            {},
            "mini_player.places.card isn't a place and size",
        ),
        (
            {"places": {"card": {"x": 1.5, "y": 1, "w": 300, "h": 5}}},
            "card",
            True,
            {},
            "mini_player.places.card isn't a place and size",
        ),
        (
            {"places": {"card": {"x": True, "y": 1, "w": 300, "h": 5}}},
            "card",
            True,
            {},
            "mini_player.places.card isn't a place and size",
        ),
        (
            {"places": {"card": {"x": float("nan"), "y": 1, "w": 300, "h": 5}}},
            "card",
            True,
            {},
            "mini_player.places.card isn't a place and size",
        ),
        (
            {"places": {"card": "1600,80"}},
            "card",
            True,
            {},
            "mini_player.places.card isn't a place and size",
        ),
    ],
)
def test_the_mini_player_broken_in_another_case_type_or_shape(
    group, layout, on_top, places, problem
):
    got = parse({"format": 1, "mini_player": group})
    assert got.mini_player == settings.MiniPlayer(layout, on_top, places)
    assert (problem in got.problems[0]) if problem else got.problems == ()


def test_the_mini_player_set_keeps_its_other_places_and_the_file_valid_under_its_schema(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "format": 1,
        "mini_player": {"layout": "card", "later": 1,
                        "places": {"card": {"x": 1600, "y": 80, "w": 300, "h": 582},
                                   "wall": {"x": 0, "y": 0, "w": 9, "h": 9}}},
    }))  # fmt: skip
    assert settings.set_mini_player(str(path), HOME, "PC", layout="remote")
    assert settings.set_mini_player(str(path), HOME, "PC", stay_on_top=False)
    assert settings.set_mini_player(str(path), HOME, "PC", all_spaces=True)
    assert settings.set_mini_player(
        str(path), HOME, "PC", places={"remote": {"x": 1650, "y": 980, "w": 246, "h": 76}}
    )
    doc = json.loads(path.read_text())
    assert doc["mini_player"] == {
        "layout": "remote", "later": 1, "stay_on_top": False, "all_spaces": True,
        "places": {"card": {"x": 1600, "y": 80, "w": 300, "h": 582},
                   "wall": {"x": 0, "y": 0, "w": 9, "h": 9},
                   "remote": {"x": 1650, "y": 980, "w": 246, "h": 76}},
    }  # fmt: skip
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    kept = settings.load(str(path), HOME).mini_player
    assert kept.layout == "remote" and not kept.stay_on_top and kept.places["card"][0] == 1600
    assert kept.all_spaces  # kept as set, not as its Stay on top
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps({"format": 1, "mini_player": {"places": "none"}}))
    assert settings.set_mini_player(str(broken), HOME, "PC", places={"card": {"x": 1}})
    assert json.loads(broken.read_text())["mini_player"]["places"] == {"card": {"x": 1}}
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps({"format": 2}))
    assert not settings.set_mini_player(str(newer), HOME, "PC", layout="disc")


@pytest.mark.parametrize("name", settings.MINI_LAYOUTS[5:10])
def test_each_radial_layout_is_kept_valid_under_the_schema_with_format_1(tmp_path, name):
    # added to format 1's values (A2.10, #170, #172): an older MusiKata reads one as a value it
    # can't use and takes Card, and leaves its place in the file unread, as a newer layout's; the
    # file's other fields and the seven older layouts' places are kept
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "format": 1, "appearance": {"theme": "dark"},
        "mini_player": {"layout": "strip",
                        "places": {"strip": {"x": 9, "y": 8, "w": 576, "h": 76}}},
    }))  # fmt: skip
    place = {"x": 40, "y": 50, "w": 264, "h": 320}
    assert settings.set_mini_player(str(path), HOME, "PC", layout=name, places={name: place})
    doc = json.loads(path.read_text())
    assert doc["format"] == 1 and doc["appearance"] == {"theme": "dark"}
    assert doc["mini_player"]["layout"] == name
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    kept = settings.load(str(path), HOME).mini_player
    assert kept.layout == name and kept.places["strip"] == (9, 8, 576, 76)
    assert kept.places[name] == (40, 50, 264, 320) and name.startswith("radial_")
    assert list(settings.MINI_LAYOUTS) == sorted(settings.MINI_LAYOUTS)  # R15.3's order


# ---------- the equalizer (R19.5) ----------

EQUALIZER = {  # A2.10's example
    "on": True, "preset": "Car", "by_genre": True,
    "presets": [
        {"name": "Car", "kind": "graphic", "preamp": -2.0,
         "gains": [4.0, 3.5, 1.5, 0.0, -1.0, 0.0, 1.0, 2.0, 2.5, 2.0]},
        {"name": "Late night", "kind": "parametric", "preamp": -3.0,
         "bands": [{"type": "low-shelf", "freq": 100, "gain": 3.0, "q": 0.7},
                   {"type": "high-cut", "freq": 12000, "q": 0.7}]},
    ],
    "genres": {"Classical": "Classical", "Jazz": "Jazz", "Electronic": "Late night"},
}  # fmt: skip


def test_the_equalizer_is_read_from_its_group_as_a2_10s_example_has_it():
    from musikata_core.audio.eq import Band
    from musikata_core.audio.presets import Preset

    got = parse({"format": 1, "equalizer": EQUALIZER})
    assert got.problems == ()
    assert got.equalizer == settings.Equalizer(
        True, "Car", True,
        (Preset("Car", "graphic", -2.0, gains=(4.0, 3.5, 1.5, 0.0, -1.0, 0.0, 1.0, 2.0, 2.5, 2.0)),
         Preset("Late night", "parametric", -3.0,
                (Band("low-shelf", 100, 3.0, 0.7), Band("high-cut", 12000, 0.0, 0.7)))),
        {"Classical": "Classical", "Jazz": "Jazz", "Electronic": "Late night"},
    )  # fmt: skip


def test_the_equalizer_is_off_at_flat_by_default_with_the_built_in_genres_matched():
    got = parse({"format": 1}).equalizer
    assert got == settings.Equalizer()
    assert (got.on, got.preset, got.by_genre, got.presets) == (False, "Flat", False, ())
    assert got.genres["Classical"] == "Classical" and got.genres["Rock"] == "Rock"


def _eq_with(**changed):
    return {**EQUALIZER, **changed}


@pytest.mark.parametrize(
    "group, check, problem",
    [
        ([], lambda e: e == settings.Equalizer(), "equalizer isn't a group"),
        (_eq_with(on="yes"), lambda e: e.on is False, "equalizer.on isn't true or false"),
        (_eq_with(by_genre=1), lambda e: e.by_genre is False, "equalizer.by_genre isn't true"),
        (_eq_with(preset=" car "), lambda e: e.preset == "Car", ""),  # as a person writes it
        (_eq_with(preset="rock"), lambda e: e.preset == "Rock", ""),
        (_eq_with(preset="Gone"), lambda e: e.preset == "Flat", "equalizer.preset isn't a preset"),
        (_eq_with(preset=3), lambda e: e.preset == "Flat", "equalizer.preset isn't a preset"),
        (_eq_with(presets={}), lambda e: e.presets == () and e.preset == "Flat",
         "equalizer.presets isn't a list"),
        (_eq_with(presets=["Car"]), lambda e: e.presets == (), "isn't a preset: 'Car'"),
        (_eq_with(presets=[{"kind": "graphic"}]), lambda e: e.presets == (), ".name isn't a name"),
        (_eq_with(preset="A", genres={},
                  presets=[{"name": "A", "kind": "Graphic", "gains": [0] * 10}]),
         lambda e: e.presets[0].kind == "graphic" and e.presets[0].preamp == 0, ""),
        (_eq_with(presets=[{"name": "A", "kind": "shelf", "bands": []}]), lambda e: e.presets == (),
         ".kind isn't parametric or graphic"),
        (_eq_with(presets=[{"name": "A", "kind": "graphic", "preamp": "-3 dB",
                            "gains": ["1", 2, "3,5", 0, 0, 0, 0, 0, 0, 20]}]),
         lambda e: e.presets[0].gains[:3] == (1, 2, 3.5) and e.presets[0].gains[9] == 12
         and e.presets[0].preamp == -3, "gains[9] is out of -12 to 12"),
        (_eq_with(presets=[{"name": "A", "kind": "graphic", "gains": [0] * 9}]),
         lambda e: e.presets == (), ".gains isn't ten gains"),
        (_eq_with(presets=[{"name": "A", "kind": "graphic", "gains": [0] * 9 + [True]}]),
         lambda e: e.presets == (), "gains[9] isn't a number"),
        (_eq_with(presets=[{"name": "A", "kind": "parametric", "bands": []}]),
         lambda e: e.presets == (), ".bands holds no band"),
        (_eq_with(presets=[{"name": "A", "kind": "parametric", "bands": "LS 100"}]),
         lambda e: e.presets == (), ".bands isn't a list of bands"),
        (_eq_with(presets=[{"name": "A", "kind": "parametric",
                            "bands": [{"type": "Low Shelf", "freq": "100", "gain": 3, "q": 0.7},
                                      {"type": "notch", "freq": 100, "q": 1}, 5]}]),
         lambda e: e.presets[0].bands[0].type == "low-shelf" and len(e.presets[0].bands) == 1,
         ".type isn't one of"),
        (_eq_with(presets=[{"name": "A", "kind": "parametric",
                            "bands": [{"type": "bell", "freq": 5, "gain": -30, "q": 0}]}]),
         lambda e: (e.presets[0].bands[0].freq, e.presets[0].bands[0].gain,
                    e.presets[0].bands[0].q) == (20, -12, 0.1), ".freq is out of 20 to 20000"),
        (_eq_with(presets=[{"name": "A", "kind": "parametric",
                            "bands": [{"type": "bell", "freq": None, "gain": 1, "q": 1}]}]),
         lambda e: e.presets == (), ".freq isn't a number"),
        (_eq_with(presets=[{"name": "A", "kind": "parametric",
                            "bands": [{"type": "bell", "freq": 100 * i, "q": 1}
                                      for i in range(1, 13)]}]),
         lambda e: len(e.presets[0].bands) == 10, "more than 10 bands: the first 10 kept"),
        (_eq_with(presets=[{"name": "A", "kind": "graphic", "gains": [0] * 10,
                            "from_bands": "x"}]),
         lambda e: e.presets[0].from_bands is None, ".from_bands isn't a list of bands"),
        (_eq_with(presets=[EQUALIZER["presets"][0], EQUALIZER["presets"][0]]),
         lambda e: len(e.presets) == 1, "is named as one before it"),
        (_eq_with(presets=[{**EQUALIZER["presets"][0], "name": "rock"}]),
         lambda e: e.presets == (), "is named as one before it"),  # a built-in's name
        (_eq_with(genres=[]), lambda e: e.genres["Rock"] == "Rock",
         "equalizer.genres isn't a group of genres"),
        (_eq_with(genres={}), lambda e: e.genres == {}, ""),  # every genre taken off the table
        (_eq_with(genres={"Ambient": "Gone", "Rock": 3, " Pop ": "pop"}),
         lambda e: e.genres == {"Pop": "Pop"}, "equalizer.genres.Ambient isn't a preset"),
    ],
)  # fmt: skip
def test_the_equalizer_broken_in_another_case_type_or_shape(group, check, problem):
    got = parse({"format": 1, "equalizer": group})
    assert check(got.equalizer), got.equalizer
    assert (problem in " ".join(got.problems)) if problem else got.problems == ()


def test_the_equalizer_set_keeps_the_rest_of_the_file_and_what_it_doesnt_know(tmp_path):
    from musikata_core.audio import presets

    path = tmp_path / "settings.json"
    old = {
        **EQUALIZER,
        "later": 1,
        "presets": [{**EQUALIZER["presets"][0], "colour": "red"}, EQUALIZER["presets"][1]],
    }
    path.write_text(json.dumps({"format": 1, "equalizer": old, "appearance": {"lyrics": True}}))
    assert settings.set_equalizer(str(path), HOME, "PC", on=False)
    assert settings.set_equalizer(str(path), HOME, "PC", preset="Late night", by_genre=False)
    kept = settings.load(str(path), HOME).equalizer
    rock, _ = presets.to_graphic(presets.find("Rock", ()), "Rock (graphic)")
    assert settings.set_equalizer(str(path), HOME, "PC", presets=[*kept.presets, rock])
    doc = json.loads(path.read_text())
    assert doc["appearance"] == {"lyrics": True} and doc["equalizer"]["later"] == 1
    assert doc["equalizer"]["presets"][0]["colour"] == "red"  # a preset's unknown field kept
    with open(SCHEMA, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))
    again = settings.load(str(path), HOME).equalizer
    assert (again.on, again.preset, again.by_genre) == (False, "Late night", False)
    assert again.presets == (*kept.presets, rock) and again.genres == kept.genres
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps({"format": 2}))
    assert not settings.set_equalizer(str(newer), HOME, "PC", on=True)


# ---------- Settings (R13): the rest of both files, rewriting, a new root's copy ----------

ROOT_SCHEMA = SCHEMA.replace("shared-settings", "root-settings")
SHARED_EXAMPLE = {  # A2.10's, the parts Settings shows
    "format": 1,
    "library": {"root": "/home/ana/Music", "watch": True},
    "playback": {"device": None, "replaygain": "album", "replaygain_default": -6.0, "resume": True,
                 "shuffle": False, "repeat": "off"},
    "appearance": {"theme": "system", "visualization": "waveform", "lyrics": False,
                   "analyzer_bands": 96, "analyzer_seconds": 3, "tint": True,
                   "text_size": 100, "reduce_motion": "system"},
    "online": {"allowed": False, "services": {"musicbrainz": True, "coverartarchive": True,
               "lrclib": True}, "save_mbids": True, "check_updates": False,
               "updates_checked": "2026-11-23T08:15:00Z"},
}  # fmt: skip
ROOT_A2_10 = {  # A2.10's root settings.json
    "format": 1,
    "tags": {"id3_version": "2.4", "write_ratings": True, "rating_scale": "windows-media",
             "history": True, "history_days": 90, "articles": ["The", "A", "An"],
             "same_genres": [["Electronic", "Electronica"]], "keep_modified_times": False},
    "patterns": {"user": ["{albumartist}/{album}/{track} - {title}"],
                 "organize": "{albumartist}/{year} - {album}/{disc-}{track:02} - {title}"},
    "album_art": {"file_name": "cover.jpg", "embed_max": 1200, "jpeg_quality": 90,
                  "attention_min": 500},
    "playlists": {"folder": "Playlists", "relative": True, "encoding": "m3u8"},
    "lyrics": {"save": "lrc"},
    "skip": ["_Incoming/Unsorted"],
}  # fmt: skip


def validate(doc, schema):
    with open(schema, encoding="utf-8") as f:
        jsonschema.validate(doc, json.load(f))


def test_a2_10s_shared_example_gives_resume_theme_tint_text_size_motion_and_online():
    got = parse(SHARED_EXAMPLE)
    assert got.problems == () and got.playback.resume
    a = got.appearance
    assert (a.theme, a.tint, a.text_size, a.reduce_motion) == ("system", True, 100, "system")
    # A2.10's are the defaults, AcoustID's on too, but when GitHub last answered (R1.9)
    assert got.online == settings.Online(updates_checked="2026-11-23T08:15:00Z")
    assert got.online.services == dict.fromkeys(settings.SERVICES, True)
    off = parse({"format": 1, "playback": {"resume": False}, "appearance": {
        "theme": " Light ", "tint": False, "text_size": "125", "reduce_motion": "ON"},
        "online": {"allowed": True, "services": {"LRCLIB": False, "newservice": False},
                   "save_mbids": False, "check_updates": True}})  # fmt: skip
    assert off.problems == () and not off.playback.resume
    a = off.appearance
    assert (a.theme, a.tint, a.text_size, a.reduce_motion) == ("light", False, 125, "on")
    assert off.online.allowed and off.online.check_updates and not off.online.save_mbids
    assert off.online.services["lrclib"] is False and "newservice" not in off.online.services


@pytest.mark.parametrize(
    "doc, problem",
    [
        ({"playback": {"resume": "yes"}}, "playback.resume isn't true or false"),
        ({"appearance": {"theme": "dusk"}}, "appearance.theme isn't system or dark or light"),
        ({"appearance": {"theme": None}}, "appearance.theme isn't"),
        ({"appearance": {"palette": "dusk"}}, "appearance.palette isn't ember or neon or ocean"),
        ({"appearance": {"palette": None}}, "appearance.palette isn't"),
        ({"appearance": {"palette_rotate": "weekly"}}, "appearance.palette_rotate isn't never or"),
        ({"appearance": {"palette_next": 1}}, "appearance.palette_next isn't random or cycle"),
        ({"appearance": {"palette_since": "noon"}}, "appearance.palette_since isn't a time"),
        ({"appearance": {"palette_since": "2026-12-19T18:10:00"}}, "appearance.palette_since isn"),
        ({"appearance": {"tint": 1}}, "appearance.tint isn't true or false"),
        ({"appearance": {"text_size": 70}}, "appearance.text_size isn't 80 to 200 per cent"),
        ({"appearance": {"text_size": 210}}, "appearance.text_size isn't 80 to 200 per cent"),
        ({"appearance": {"text_size": 112.5}}, "appearance.text_size isn't 80 to 200"),
        ({"appearance": {"text_size": True}}, "appearance.text_size isn't 80 to 200"),
        ({"appearance": {"reduce_motion": "sometimes"}}, "appearance.reduce_motion isn't"),
        ({"appearance": {"smooth_scrolling": "off"}}, "appearance.smooth_scrolling isn't true or"),
        ({"appearance": {"smooth_scrolling": 0}}, "appearance.smooth_scrolling isn't true or"),
        ({"appearance": {"smooth_scrolling": None}}, "appearance.smooth_scrolling isn't true or"),
        ({"appearance": {"open_on_double_click": "yes"}}, "appearance.open_on_double_click isn't"),
        ({"appearance": {"open_on_double_click": 1}}, "appearance.open_on_double_click isn't"),
        ({"online": []}, "online isn't a group"),
        ({"online": {"services": ["musicbrainz"]}}, "online.services isn't a group"),
        ({"online": {"services": {"lrclib": "off"}}}, "online.services.lrclib isn't true or"),
        ({"online": {"allowed": "true"}}, "online.allowed isn't true or false"),
        ({"online": {"updates_checked": "2026-11-23T08:15:00"}}, "online.updates_checked isn't a"),
        ({"online": {"updates_checked": "last week"}}, "online.updates_checked isn't a time"),
        ({"online": {"updates_checked": 1795600000}}, "online.updates_checked isn't a time"),
        ({"online": {"updates_checked": False}}, "online.updates_checked isn't a time"),
    ],
)
def test_the_new_shared_values_broken_take_their_defaults(doc, problem):
    got = parse({"format": 1, **doc})
    assert any(problem in p for p in got.problems), got.problems
    assert got.playback.resume and got.online == settings.Online()
    a = got.appearance
    assert (a.theme, a.tint, a.text_size, a.reduce_motion) == ("system", True, 100, "system")
    assert a.smooth_scrolling and a.open_on_double_click and a.palette == "ember"
    assert (a.palette_rotate, a.palette_next, a.palette_since) == ("never", "random", None)


def test_the_palette_is_ember_unless_the_shared_file_names_another_and_is_kept_valid(tmp_path):
    """R6.2.3, A2.10: a field added within format 1; a file without it, an older MusiKata's, is
    Ember's, and one a newer MusiKata wrote with a palette this one doesn't know is too."""
    assert parse({"format": 1, "appearance": {"theme": "dark"}}).appearance.palette == "ember"
    got = parse({"format": 1, "appearance": {"palette": " Neon "}})  # as a person may write it
    assert got.appearance.palette == "neon" and got.problems == ()
    assert settings.shared_values(got)["appearance"]["palette"] == "neon"
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"theme": "dark", "later": 1}}))
    for name in settings.PALETTES:
        assert settings.set_appearance(str(path), HOME, "Other", palette=name)
        doc = json.loads(path.read_text())
        validate(doc, SCHEMA)
        assert doc["format"] == 1
        assert doc["appearance"] == {"theme": "dark", "later": 1, "palette": name}
        assert settings.load(str(path), HOME).appearance.palette == name
    doc["appearance"]["palette"] = "dusk"
    with pytest.raises(jsonschema.ValidationError):
        validate(doc, SCHEMA)


def test_rotate_palettes_fields_are_read_in_any_case_and_kept_valid(tmp_path):
    """R6.2.4, A2.10: three fields added within format 1, beside the palette it started from."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "appearance": {"palette_rotate": " Hourly "}}))
    assert settings.load(str(path), HOME).appearance.palette_rotate == "hourly"
    when = "2026-12-19T18:10:00Z"
    for rotate in settings.PALETTE_ROTATES:
        for following in settings.PALETTE_NEXTS:
            own = {"palette": "iris", "palette_rotate": rotate, "palette_next": following,
                   "palette_since": when}  # fmt: skip
            assert settings.set_appearance(str(path), HOME, "Other", **own)
            doc = json.loads(path.read_text())
            validate(doc, SCHEMA)
            assert doc["format"] == 1 and doc["appearance"] == own
            got = settings.load(str(path), HOME)
            assert got.problems == ()
            shown = settings.shared_values(got)["appearance"]
            assert {k: shown[k] for k in own} == own


def test_smooth_scrolling_is_on_unless_the_shared_file_says_off_and_is_kept_when_changed(tmp_path):
    """R6.13: Smooth scrolling, a shared setting (this computer's, as Appearance's are), on by
    default and in a file without it (an older version's); off as kept, read and written back."""
    assert settings.Appearance().smooth_scrolling
    assert parse(SHARED_EXAMPLE).appearance.smooth_scrolling  # A2.10's has none: on
    off = parse({"format": 1, "appearance": {"smooth_scrolling": False}})
    assert off.problems == () and not off.appearance.smooth_scrolling
    assert settings.shared_values(off)["appearance"]["smooth_scrolling"] is False
    path = str(tmp_path / "settings.json")
    assert settings.set_shared(path, str(tmp_path), "pc", "appearance", smooth_scrolling=False)
    kept = settings.load(path, str(tmp_path))
    assert not kept.appearance.smooth_scrolling and kept.problems == ()
    with open(path, encoding="utf-8") as f:
        validate(json.load(f), SCHEMA)


def test_open_on_double_click_is_on_unless_the_shared_file_says_off_and_is_kept_when_changed(
    tmp_path,
):
    """R6.12.2: Open on double-click, a shared setting, on by default and in a file without it
    (an older version's); off as kept, read and written back."""
    assert settings.Appearance().open_on_double_click
    assert parse(SHARED_EXAMPLE).appearance.open_on_double_click  # A2.10's has none: on
    off = parse({"format": 1, "appearance": {"open_on_double_click": False}})
    assert off.problems == () and not off.appearance.open_on_double_click
    assert settings.shared_values(off)["appearance"]["open_on_double_click"] is False
    path = str(tmp_path / "settings.json")
    assert settings.set_shared(path, str(tmp_path), "pc", "appearance", open_on_double_click=False)
    kept = settings.load(path, str(tmp_path))
    assert not kept.appearance.open_on_double_click and kept.problems == ()
    with open(path, encoding="utf-8") as f:
        validate(json.load(f), SCHEMA)


@pytest.mark.parametrize(
    ("kept", "read"),
    [
        (80, 80), (90, 90), (100, 100), (110, 110), (125, 125), (150, 150), (175, 175), (200, 200),
        (120, 125), (130, 125), (140, 150),  # an older MusiKata's 10 % steps: the nearest
        (115, 110), (105, 100), (160, 150), (190, 200), ("130", 125), (137.0, 125),
    ],
)  # fmt: skip
def test_a_text_size_between_steps_is_read_as_the_nearest(kept, read):
    """R13.8, R18.3: 80, 90, 100, 110, 125, 150, 175 and 200 are its steps; an older MusiKata's
    90 to 150 in 10 % steps still loads, each at the step nearest it (of two as near, the
    smaller), and so does a hand edit; nothing is said of it."""
    got = parse({"format": 1, "appearance": {"text_size": kept}})
    assert got.appearance.text_size == read and not got.problems
    assert settings.nearest_text_step(read) == read


def test_a_shared_change_keeps_the_rest_and_writes_defaults_for_what_couldnt_be_used(tmp_path):
    """R13.9: the dialog shows the default, and a file rewritten writes it."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "format": 1, "computer": {"id": "b2c4", "name": "Studio-PC"}, "mine": {"x": 1},
        "library": {"root": "/home/ana/Music", "watch": "sometimes"},
        "appearance": {"theme": "dusk", "analyzer_seconds": 3, "visualization": "Analyzer"},
        "playback": {"device": "", "replaygain_default": "-8 dB"},
        "online": {"services": {"lrclib": "off", "newservice": True}},
    }))  # fmt: skip
    assert settings.set_shared(str(path), HOME, "Studio-PC", "online", allowed=True)
    doc = json.loads(path.read_text())
    validate(doc, SCHEMA)
    assert doc["mine"] == {"x": 1} and doc["computer"] == {"id": "b2c4", "name": "Studio-PC"}
    assert doc["library"] == {"root": "/home/ana/Music", "watch": True}
    assert doc["appearance"] == {"theme": "system", "analyzer_seconds": 3,
                                 "visualization": "analyzer"}  # 3 left as written  # fmt: skip
    assert doc["playback"] == {"replaygain_default": -8.0}  # the broken device taken out
    assert doc["online"] == {"allowed": True, "services": {"lrclib": True, "newservice": True}}
    assert settings.load(str(path), HOME).problems == ()


def test_when_github_last_answered_is_kept_utc_and_read_in_any_zone(tmp_path):
    """R1.9, A2.10: `online.updates_checked`, a time with its zone (UTC, as A2.10 writes times),
    read in another zone, with fractions of a second, or `null` (never); written as the check
    gives it, beside the rest of the group; a broken one written out when the file is."""
    read = parse({"format": 1, "online": {"updates_checked": "2026-11-23T02:15:00.5-06:00"}})
    assert read.problems == () and read.online.updates_checked == "2026-11-23T08:15:00Z"
    assert parse({"format": 1, "online": {"updates_checked": None}}).online.updates_checked is None
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"format": 1, "online": {"allowed": True, "check_updates": True,
                                                        "updates_checked": "soon"}}))  # fmt: skip
    assert settings.set_shared(str(path), HOME, "PC", "online", save_mbids=False)
    assert "updates_checked" not in json.loads(path.read_text())["online"]  # the broken one out
    when = settings.time_text(datetime(2026, 11, 29, 4, 42, 7, 300000, tzinfo=UTC))
    assert settings.set_shared(str(path), HOME, "PC", "online", updates_checked=when)
    doc = json.loads(path.read_text())
    validate(doc, SCHEMA)
    assert doc["online"] == {"allowed": True, "check_updates": True, "save_mbids": False,
                             "updates_checked": "2026-11-29T04:42:07Z"}  # fmt: skip
    assert settings.load(str(path), HOME).online.updates_checked == "2026-11-29T04:42:07Z"
    assert settings.time_of(" 2026-11-29T04:42:07Z ") == "2026-11-29T04:42:07Z"


def test_a_shared_change_is_never_written_into_a_newer_or_unreadable_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"format": 2, "online": {"allowed": false}}')
    assert not settings.set_shared(str(path), HOME, "Studio-PC", "online", allowed=True)
    path.write_text('{"format": 1, "online"')
    assert not settings.set_shared(str(path), HOME, "Studio-PC", "online", allowed=True)
    assert path.read_text() == '{"format": 1, "online"'


def test_a2_10s_root_example_reads_whole_as_written():
    got = settings.parse_root(json.dumps(ROOT_A2_10))
    assert got.problems == () and not got.newer
    assert got.tags.articles == ("The", "A", "An") and got.skip == ("_Incoming/Unsorted",)
    assert got.art == settings.RootArt() and got.playlists == settings.RootPlaylists()
    assert got.lyrics == "lrc" and got.tags.patterns == ("{albumartist}/{album}/{track} - {title}",)
    assert settings.root_values(got)["album_art"] == ROOT_A2_10["album_art"]
    none = settings.parse_root("{}")
    assert (none.tags, none.art, none.playlists, none.skip) == (
        settings.RootTags(),
        settings.RootArt(),
        settings.RootPlaylists(),
        (),
    )


@pytest.mark.parametrize(
    "doc, check, problem",
    [
        (
            {
                "album_art": {
                    "file_name": "Folder.JPG",
                    "embed_max": "800",
                    "jpeg_quality": 75.0,
                    "attention_min": 300,
                }
            },
            lambda r: r.art == settings.RootArt("Folder.JPG", 800, 75, 300),
            "",
        ),
        (
            {"album_art": {"file_name": "covers/cover.jpg"}},
            lambda r: r.art.file_name == "cover.jpg",
            "album_art.file_name isn't a cover's file name",
        ),
        (
            {"album_art": {"file_name": "cover.png"}},
            lambda r: r.art.file_name == "cover.jpg",
            "album_art.file_name",
        ),
        (
            {"album_art": {"file_name": ".cover.jpg"}},
            lambda r: r.art.file_name == "cover.jpg",
            "album_art.file_name",
        ),
        (
            {"album_art": {"embed_max": 0}},
            lambda r: r.art.embed_max == 1200,
            "album_art.embed_max isn't 1 to 10000",
        ),
        (
            {"album_art": {"jpeg_quality": 101}},
            lambda r: r.art.jpeg_quality == 90,
            "album_art.jpeg_quality isn't 1 to 100",
        ),
        (
            {"album_art": {"attention_min": "big"}},
            lambda r: r.art.attention_min == 500,
            "album_art.attention_min",
        ),
        ({"album_art": "big"}, lambda r: r.art == settings.RootArt(), "album_art isn't a group"),
        (
            {"playlists": {"relative": False, "encoding": " M3U "}},
            lambda r: (r.playlists.relative, r.playlists.encoding) == (False, "m3u"),
            "",
        ),
        (
            {"playlists": {"relative": "no"}},
            lambda r: r.playlists.relative,
            "playlists.relative isn't true or false",
        ),
        (
            {"playlists": {"encoding": "utf-16"}},
            lambda r: r.playlists.encoding == "m3u8",
            "playlists.encoding isn't m3u8 or m3u",
        ),
        (
            {"skip": ["a\\b/", "/abs", "../out", "a/b", 3, "C:\\x"]},
            lambda r: r.skip == ("a/b",),
            "skip holds what isn't a folder under the root",
        ),
        ({"skip": "_Incoming"}, lambda r: r.skip == (), "skip isn't a list of folders"),
        (
            {"tags": {"articles": ["Die", " Le ", "", "Die"]}},
            lambda r: r.tags.articles == ("Die", "Le"),
            "",
        ),
        ({"tags": {"articles": []}}, lambda r: r.tags.articles == (), ""),
        (
            {"tags": {"articles": "The"}},
            lambda r: r.tags.articles == ("The", "A", "An"),
            "tags.articles isn't a list of words",
        ),
        (
            {"format": 2, "lyrics": {"save": "both"}},
            lambda r: r.newer and r.lyrics == "both",
            "from a newer MusiKata",
        ),
    ],
)
def test_the_roots_other_values_broken_or_in_another_form(doc, check, problem):
    got = settings.parse_root(json.dumps({"format": 1, **doc}))
    assert check(got), got
    assert any(problem in p for p in got.problems) if problem else got.problems == ()


def test_a_roots_file_not_json_or_not_an_object_reads_as_the_defaults():
    for text in ("", '{"format": 1, "tags"', "[1]"):
        got = settings.parse_root(text)
        assert got.problems and got.art == settings.RootArt() and got.data == {}


def test_a_root_change_keeps_the_rest_and_writes_defaults_for_what_couldnt_be_used(tmp_path):
    """R13.9, A2.10: fields it doesn't know stay; values it couldn't use are written as their
    defaults; a field set to None goes (its default)."""
    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    path = root / ".musikata" / "settings.json"
    path.write_text(json.dumps({
        "format": 1, "mine": [1],
        "tags": {"id3_version": 2.3, "history_days": "x", "genres": "Rock", "theirs": True},
        "album_art": {"jpeg_quality": "75"}, "skip": ["ok", 3],
        "patterns": {"organize": "  "},
    }))  # fmt: skip
    found = settings.set_root(str(root), "tags", keep_modified_times=True)
    doc = json.loads(path.read_text())
    validate(doc, ROOT_SCHEMA)
    assert doc["mine"] == [1] and doc["skip"] == ["ok"] and doc["patterns"] == {}
    assert doc["tags"] == {"id3_version": "2.3", "history_days": 90, "theirs": True,
                           "keep_modified_times": True}  # fmt: skip
    assert doc["album_art"] == {"jpeg_quality": 75}
    assert found is not None and found.tags.keep_modified_times and found.problems == ()
    found = settings.set_root(str(root), "", skip=("ok", "_Incoming"))
    assert found is not None and found.skip == ("ok", "_Incoming")
    found = settings.set_root(str(root), "tags", genres=None, articles=())
    doc = json.loads(path.read_text())
    assert "genres" not in doc["tags"] and doc["tags"]["articles"] == []
    validate(doc, ROOT_SCHEMA)


def test_a_root_change_with_no_file_makes_one_valid_under_its_schema(tmp_path):
    root = tmp_path / "Music"
    root.mkdir()
    found = settings.set_root(str(root), "patterns", user=("{artist}/{title}",))
    doc = json.loads((root / ".musikata" / "settings.json").read_text())
    assert doc == {"format": 1, "patterns": {"user": ["{artist}/{title}"]}}
    validate(doc, ROOT_SCHEMA)
    assert found is not None and found.tags.patterns == ("{artist}/{title}",)


def test_a_root_change_is_never_written_over_a_newer_or_unreadable_file(tmp_path, caplog):
    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    path = root / ".musikata" / "settings.json"
    path.write_text('{"format": 2}')
    assert settings.set_root(str(root), "lyrics", save="tags") is None
    assert "newer MusiKata" in caplog.text and path.read_text() == '{"format": 2}'
    path.write_text('{"format": 1, "lyr')
    assert settings.set_root(str(root), "lyrics", save="tags") is None
    assert path.read_text() == '{"format": 1, "lyr' and "left as it is" in caplog.text
    path.unlink()
    path.mkdir()  # can't be read
    assert settings.set_root(str(root), "lyrics", save="tags") is None


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0,
                    reason="permissions: POSIX, not as root")  # fmt: skip
def test_a_root_change_into_a_musikata_that_cant_be_written_says_so(tmp_path, caplog):
    root = tmp_path / "Music"
    (root / ".musikata").mkdir(parents=True)
    os.chmod(root / ".musikata", 0o500)
    try:
        assert settings.set_root(str(root), "lyrics", save="tags") is None
        assert "couldn't write" in caplog.text
    finally:
        os.chmod(root / ".musikata", 0o700)


# ---------- R13.9.1: a new root starts with the configured root's settings ----------


def _root_with(tmp_path, name, doc=None):
    root = tmp_path / name
    root.mkdir()
    if doc is not None:
        (root / ".musikata").mkdir()
        (root / ".musikata" / "settings.json").write_text(
            doc if isinstance(doc, str) else json.dumps(doc)
        )
    return str(root)


def test_a_new_root_starts_with_a_copy_of_the_configured_roots_own_settings(tmp_path, caplog):
    """R13.9.1: a second root (a USB drive) is tagged and named the way the first one is."""
    caplog.set_level(logging.INFO)
    first = _root_with(tmp_path, "Music", {**ROOT_A2_10, "tags": {"id3_version": "2.3"}})
    usb = _root_with(tmp_path, "usb")
    text, source = settings.first_settings(usb, first)
    assert source == "copied" and settings.parse_root(text).tags.id3_version == "2.3"
    copied = os.path.join(usb, ".musikata", "settings.json")
    with open(copied, encoding="utf-8") as f:
        assert json.load(f) == {**ROOT_A2_10, "tags": {"id3_version": "2.3"}}
    assert "copied for a new root" in caplog.text
    text, source = settings.first_settings(usb, first)  # its own from now on
    assert source == "own" and settings.parse_root(text).tags.id3_version == "2.3"


def test_a_new_root_with_no_configured_root_or_none_to_copy_starts_with_the_defaults(tmp_path):
    usb = _root_with(tmp_path, "usb")
    assert settings.first_settings(usb, None) == (None, "defaults")
    bare = _root_with(tmp_path, "Music")  # the configured root has no settings of its own
    assert settings.first_settings(usb, bare) == (None, "defaults")
    broken = _root_with(tmp_path, "Broken", '{"format": 1, "ta')
    assert settings.first_settings(usb, broken) == (None, "defaults")
    newer = _root_with(tmp_path, "Newer", '{"format": 2}')
    assert settings.first_settings(usb, newer) == (None, "defaults")
    assert settings.first_settings(usb, usb) == (None, "defaults")  # the configured root itself
    assert not os.path.exists(os.path.join(usb, ".musikata"))


def test_a_root_with_its_own_settings_keeps_them(tmp_path):
    first = _root_with(tmp_path, "Music", {"format": 1, "lyrics": {"save": "tags"}})
    usb = _root_with(tmp_path, "usb", {"format": 1, "lyrics": {"save": "both"}})
    text, source = settings.first_settings(usb, first)
    assert source == "own" and settings.parse_root(text).lyrics == "both"


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0,
                    reason="permissions: POSIX, not as root")  # fmt: skip
def test_a_new_root_that_cant_be_written_uses_the_copy_without_writing_it(tmp_path):
    """R13.9.1, R1.5.2: the copy is written into its .musikata when that can be written."""
    first = _root_with(tmp_path, "Music", {"format": 1, "lyrics": {"save": "tags"}})
    usb = _root_with(tmp_path, "usb")
    os.chmod(usb, 0o500)
    try:
        text, source = settings.first_settings(usb, first)
        assert source == "copied" and settings.parse_root(text).lyrics == "tags"
        assert not os.path.exists(os.path.join(usb, ".musikata"))
    finally:
        os.chmod(usb, 0o700)


def test_what_cant_be_the_cover_files_name_or_a_skipped_folder():
    assert settings.cover_name_problem("cover.jpg") == ""
    assert settings.cover_name_problem(" Folder.JPEG ") == ""
    assert "file name" in settings.cover_name_problem(" ")
    assert "no folder" in settings.cover_name_problem("art\\cover.jpg")
    assert ".jpg" in settings.cover_name_problem("cover.webp")
    assert settings.skip_folder(" _Incoming\\Unsorted/ ") == "_Incoming/Unsorted"
    assert settings.skip_folder("a/./b") is None and settings.skip_folder("") is None


@pytest.mark.parametrize(
    "group, problem",
    [
        ([], "sync isn't a group"),
        ("on", "sync isn't a group"),
        ({"keep_running": "yes"}, "sync.keep_running isn't true or false"),
        ({"keep_running": 1}, "sync.keep_running isn't true or false"),
        ({"start_at_login": None}, "sync.start_at_login isn't true or false"),
        ({"start_at_login": "true"}, "sync.start_at_login isn't true or false"),
    ],
)
def test_sync_broken_in_another_type_takes_its_defaults_off(group, problem):
    """R20.8, R13.9: Keep running when no window is open and Start at login, off by default; a
    value that can't be used is named and read as off."""
    got = parse({"format": 1, "sync": group})
    assert any(problem in p for p in got.problems), got.problems
    assert got.sync == settings.Sync(keep_running=False, start_at_login=False)


@pytest.mark.parametrize(
    "group, problem, want",
    [
        ({"on": "yes"}, "sync.on isn't true or false", settings.Sync()),
        ({"port": 0}, "sync.port isn't a port", settings.Sync()),
        ({"port": 65536}, "sync.port isn't a port", settings.Sync()),
        ({"port": "22719"}, "sync.port isn't a port", settings.Sync()),
        ({"port": True}, "sync.port isn't a port", settings.Sync()),
        ({"never_reached": 0}, "sync.never_reached isn't true or false", settings.Sync()),
        ({"addresses": "10.0.0.5:22718"}, "sync.addresses isn't a list", settings.Sync()),
        ({"addresses": {"host": "a", "port": 1}}, "sync.addresses isn't a list", settings.Sync()),
        ({"addresses": ["10.0.0.5", {"host": "b", "port": 2}]}, "holds what isn't a host and port",
         settings.Sync(addresses=(("b", 2),))),
        ({"addresses": [{"host": " ", "port": 2}]}, "holds what isn't", settings.Sync()),
        ({"addresses": [{"host": "a"}]}, "holds what isn't", settings.Sync()),
        ({"addresses": [{"host": "a", "port": "1"}]}, "holds what isn't", settings.Sync()),
        ({"addresses": [{"host": "a", "port": False}]}, "holds what isn't", settings.Sync()),
        ({"addresses": [{"host": 5, "port": 1}]}, "holds what isn't", settings.Sync()),
        ({"paused": "yes"}, "sync.paused isn't true or false", settings.Sync()),
        ({"paused": None}, "sync.paused isn't true or false", settings.Sync()),
        ({"limit": 0}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": -5}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": "fast"}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": "5 MB/s"}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": True}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": "NaN"}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": 1e9}, "sync.limit isn't Off or a number", settings.Sync()),
        ({"limit": [5]}, "sync.limit isn't Off or a number", settings.Sync()),
    ],
)  # fmt: skip
def test_the_sync_pages_fields_broken_are_named_and_take_their_defaults(group, problem, want):
    """R13.9, R20.6: sync on or off, the port, the addresses added and "never reached", each in
    the shapes a hand edit leaves; what can't be used named and its default taken, an address
    that can be kept beside one that can't."""
    got = parse({"format": 1, "sync": group})
    assert any(problem in p for p in got.problems), got.problems
    assert got.sync == want


def test_the_sync_pages_fields_round_trip_with_what_the_group_doesnt_know(tmp_path):
    """R13.9, R13.12, A2.10: the Sync page's fields kept in the shared settings' `sync` group are
    read back as written, beside the switches of R20.8 and what this version doesn't know; an
    address added twice is kept once, its host as typed less the spaces round it; the file
    stays valid by its schema."""
    path = str(tmp_path / "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "sync": {"speed": 5, "keep_running": True}}, f)
    added = [{"host": "10.0.0.5", "port": 22718}, {"host": "[fd12::5]", "port": 22719}]
    assert settings.set_shared(path, str(tmp_path), "pc", "sync", on=True, port=22720,
                               addresses=added, never_reached=False)  # fmt: skip
    kept = settings.load(path, str(tmp_path))
    assert kept.problems == ()
    assert kept.sync == settings.Sync(
        True, False, True, 22720, (("10.0.0.5", 22718), ("[fd12::5]", 22719)), False
    )
    assert kept.data["sync"]["speed"] == 5
    assert settings.shared_values(kept)["sync"]["addresses"] == added
    with open(path, encoding="utf-8") as f:
        validate(json.load(f), SCHEMA)
    twice = parse(
        {
            "format": 1,
            "sync": {"addresses": [{"host": " pc.lan ", "port": 1}, {"host": "pc.lan", "port": 1}]},
        }
    )
    assert twice.problems == () and twice.sync.addresses == (("pc.lan", 1),)


@pytest.mark.parametrize(
    "group, want",
    [
        ({}, (False, None)),  # an older file's: running, Off
        ({"limit": None}, (False, None)),
        ({"limit": 5}, (False, 5.0)),
        ({"limit": 2.5, "paused": True}, (True, 2.5)),
        ({"limit": " 3 "}, (False, 3.0)),  # a number written as text
        ({"limit": 100000}, (False, 100000.0)),
    ],
)
def test_pause_and_the_speed_limit_are_read_in_each_shape_they_come_in(group, want):
    """R20.19, R13.9: Pause sync off and the speed limit Off in a file without them; a limit a
    number of MB/s above 0, or one written as text."""
    got = parse({"format": 1, "sync": group})
    assert got.problems == ()
    assert (got.sync.paused, got.sync.limit) == want


def test_pause_and_the_speed_limit_are_kept_and_read_back_valid_by_the_schema(tmp_path):
    """R20.19 ("a pause lasts across restarts"), A2.10: Pause sync and the speed limit are kept
    in the `sync` group, read back as written, Off as null, the file valid by its schema."""
    path = str(tmp_path / "settings.json")
    assert settings.set_shared(path, str(tmp_path), "pc", "sync", paused=True, limit=2.5)
    kept = settings.load(path, str(tmp_path))
    assert kept.problems == () and (kept.sync.paused, kept.sync.limit) == (True, 2.5)
    with open(path, encoding="utf-8") as f:
        validate(json.load(f), SCHEMA)
    assert settings.set_shared(path, str(tmp_path), "pc", "sync", paused=False, limit=None)
    kept = settings.load(path, str(tmp_path))
    assert (kept.sync.paused, kept.sync.limit) == (False, None)
    assert settings.shared_values(kept)["sync"]["limit"] is None
    with open(path, encoding="utf-8") as f:
        validate(json.load(f), SCHEMA)


def test_this_computers_display_name_is_kept_beside_its_id(tmp_path):
    """R20.6, A2.8: the Sync page's Name is the shared settings' `computer.name`, its id kept, or
    made when there is none."""
    path = str(tmp_path / "settings.json")
    assert settings.set_computer_name(path, str(tmp_path), "Studio-PC")
    made = settings.load(path, str(tmp_path))
    assert made.computer_name == "Studio-PC" and made.computer_id
    assert settings.set_computer_name(path, str(tmp_path), "Laptop")
    again = settings.load(path, str(tmp_path))
    assert again.computer_name == "Laptop" and again.computer_id == made.computer_id
    os.chmod(tmp_path, 0o500)
    try:
        assert not settings.set_computer_name(path, str(tmp_path), "Desk")
    finally:
        os.chmod(tmp_path, 0o700)


def test_the_sync_port_is_the_engines(tmp_path):
    from musikata_core.sync import peers

    assert settings.SYNC_PORT == peers.PORT == settings.Sync().port


def test_the_two_switches_of_r20_8_are_off_until_kept_then_read_and_written_back(tmp_path):
    """R13.2, R13.9, R20.8: both switches are the shared settings' `sync` group, off in a file
    without it (an older version's), and kept beside what the group holds that this version
    doesn't know (A2.10)."""
    assert parse(SHARED_EXAMPLE).sync == settings.Sync()
    assert settings.shared_values(settings.Shared())["sync"] == {
        "keep_running": False, "start_at_login": False, "on": False, "port": 22718,
        "addresses": [], "never_reached": True, "paused": False, "limit": None}  # fmt: skip
    on = parse({"format": 1, "sync": {"keep_running": True, "start_at_login": True, "speed": 1}})
    assert on.problems == () and on.sync == settings.Sync(True, True)
    path = str(tmp_path / "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "sync": {"speed": 5}}, f)
    assert settings.set_shared(path, str(tmp_path), "pc", "sync", keep_running=True)
    assert settings.set_shared(path, str(tmp_path), "pc", "sync", start_at_login=True)
    kept = settings.load(path, str(tmp_path))
    assert kept.problems == () and kept.sync == settings.Sync(True, True)
    assert kept.data["sync"] == {"speed": 5, "keep_running": True, "start_at_login": True}
    with open(path, encoding="utf-8") as f:
        validate(json.load(f), SCHEMA)
