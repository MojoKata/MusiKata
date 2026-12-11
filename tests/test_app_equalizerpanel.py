"""The Equalizer panel (src/musikata/equalizer.py, EqualizerPanel.qml; R19.2 to R19.4, R19.6,
R19.7, N05-equalizer, N06-equalizer-graphic): its words and numbers as plain functions; the panel
over a Player bridge whose engine is a stand-in (`FakeEngine`), each change told to the engine at
once and what is saved kept in the shared settings; and the panel in the window, opened from Now
Playing's Equalizer button and ⋮ › Equalizer…, its handles and sliders taking the mouse and the
keyboard.

Why: the panel is where the equalizer is heard changing. A handle that lands on the wrong
frequency, a preset saved over a built-in one, a "(changed)" that never goes, a kind changed
without asking, or an import that fails without a word each break R19 in front of the user, and a
control the keyboard can't reach breaks R18.2."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import numpy as np
import pytest
import tree
from fakes import FakeClock, FakeEngine, fill
from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtTest import QTest
from waits import WAIT

from musikata import app, bridges, equalizer, layout, tour
from musikata.equalizer import EqualizerPanel
from musikata_core import db, nowplaying, settings
from musikata_core.audio import eq, presets
from musikata_core.audio.eq import Band
from musikata_core.audio.presets import Imported, Pick, Preset

SONGS = [
    {"path": "a.flac", "title": "Signal Fires", "genres": ("Electronic",)},
    {"path": "b.flac", "title": "Moonpull", "genres": ("Synthwave", "Classical")},
    {"path": "c.flac", "title": "Neap Tide", "genres": ()},
]
AUTOEQ = """Preamp: -6.2 dB
Filter 1: ON LSC Fc 105 Hz Gain 5.5 dB Q 0.70
Filter 2: ON PK Fc 2560 Hz Gain -1.4 dB Q 2.53
Filter 3: ON NO Fc 3000 Hz
Filter 4: ON PK Fc 30000 Hz Gain 3 dB Q 1
"""

# ---------- numbers and their words ----------


def test_values_are_written_as_the_mockups_write_them():
    """N05's fields, N06's values."""
    assert [equalizer.signed(v) for v in (2.5, -5, 0, -0.04)] == ["+2.5", "−5.0", "+0.0", "+0.0"]
    assert equalizer.db_text(-5) == "−5.0 dB" and equalizer.db_text(2.5) == "+2.5 dB"
    freqs = [31.5, 250, 999.4, 999.6, 4000, 12_000, 20_000]
    assert [equalizer.freq_text(f) for f in freqs] == [
        "31.5 Hz", "250 Hz", "999 Hz", "1.00 kHz", "4.00 kHz", "12.0 kHz", "20.0 kHz"
    ]  # fmt: skip
    assert equalizer.q_text(1.2) == "1.20"


@pytest.mark.parametrize(
    ("text", "freq", "db", "q"),
    [
        ("4000", 4000, 4000, 4000),
        ("4k", 4000, None, None),
        ("4,5 kHz", 4500, None, None),
        ("250hz", 250, None, None),
        (" 4.00 KHZ ", 4000, None, None),
        ("−3", -3, -3, -3),
        ("+2.5 dB", None, 2.5, None),
        ("2,5", 2.5, 2.5, 2.5),
        (".7", 0.7, 0.7, 0.7),
        ("loud", None, None, None),
        ("", None, None, None),
        ("3 parsecs", None, None, None),
    ],
)
def test_a_value_typed_is_read_in_the_forms_people_type_it(text, freq, db, q):
    assert equalizer.parse_freq(text) == pytest.approx(freq) if freq is not None else (
        equalizer.parse_freq(text) is None)  # fmt: skip
    assert equalizer.parse_db(text) == pytest.approx(db) if db is not None else (
        equalizer.parse_db(text) is None)  # fmt: skip
    assert equalizer.parse_q(text) == pytest.approx(q) if q is not None else (
        equalizer.parse_q(text) is None)  # fmt: skip


def test_a_slider_places_a_frequency_or_a_q_by_its_logarithm_and_a_gain_evenly():
    """N05's sliders: 4 kHz is log(200) / log(1000) of the way from 20 Hz to 20 kHz."""
    assert equalizer.fraction(4000, eq.FREQS, True) == pytest.approx(np.log10(200) / 3)
    assert equalizer.fraction(1.0, eq.QS, True) == pytest.approx(0.5)
    assert (
        equalizer.fraction(-12, eq.GAINS, False) == 0
        and equalizer.fraction(0, eq.GAINS, False) == 0.5
    )
    assert equalizer.fraction(99, eq.GAINS, False) == 1  # held to the slider
    for limits, log in ((eq.FREQS, True), (eq.QS, True), (eq.GAINS, False)):
        for at in (0.0, 0.25, 0.8, 1.0):
            value = equalizer.from_fraction(at, limits, log)
            assert equalizer.fraction(value, limits, log) == pytest.approx(at)
    assert equalizer.from_fraction(1.4, eq.FREQS, True) == 20_000


def test_a_handle_sits_on_its_bands_own_curve_and_a_drag_sets_the_gain_that_puts_it_there():
    """N05: a bell's handle at its gain, a shelf's at half of it, a cut's at its Q's dB."""
    bell, shelf = Band("bell", 4000, 2.5, 1.2), Band("low-shelf", 80, 5.0, 0.7)
    cut = Band("low-cut", 100, 0.0, 1 / np.sqrt(2))
    assert equalizer.handle_db(bell) == pytest.approx(2.5, abs=1e-6)
    assert equalizer.handle_db(shelf) == pytest.approx(2.5, abs=1e-6)
    assert equalizer.handle_db(cut) == pytest.approx(-3.01, abs=0.01)
    assert equalizer.gain_for(bell, -4) == -4 and equalizer.gain_for(shelf, -4) == -8
    assert equalizer.gain_for(Band("high-shelf", 9000, 1), 9) == 12  # held to R19.1's range
    assert equalizer.gain_for(cut, 6) == 0.0  # a cut has no gain


def test_the_curves_are_the_presets_own_across_the_graph_and_across_the_sliders():
    bands = presets.find("Electronic", ()).bands
    curve = equalizer.parametric_curve(bands)
    freqs = equalizer.curve_freqs(20, 20_000)
    assert (
        len(curve) == equalizer.CURVE_POINTS
        and freqs[0] == 20
        and freqs[-1] == pytest.approx(20_000)
    )
    assert curve == pytest.approx(list(eq.curve_db(bands, freqs, presets.CURVE_RATE)))
    gains = [4.0, 3.5, 1.5, 0, -1, 0, 1, 2, 2.5, 2]
    across = equalizer.graphic_curve(gains)
    expected = eq.curve_db(presets.graphic_bands(gains), equalizer.curve_freqs(31, 16_000),
                           presets.CURVE_RATE)  # fmt: skip
    assert across == pytest.approx(list(expected))


def test_keys_move_a_band_and_the_wheel_its_q_each_held_to_r19_1s_ranges():
    band = Band("bell", 1000, 2.0, 1.0)
    assert equalizer.nudged(band, "right").freq == pytest.approx(1000 * 2 ** (1 / 12))
    assert equalizer.nudged(band, "left").freq == pytest.approx(1000 / 2 ** (1 / 12))
    assert equalizer.nudged(band, "up").gain == 2.5 and equalizer.nudged(band, "down").gain == 1.5
    assert equalizer.nudged(band, "pageUp").q == pytest.approx(2 ** (1 / 6))
    assert equalizer.nudged(band, "home").gain == 0 and equalizer.nudged(band, "tab") == band
    cut = Band("high-cut", 20_000, 0.0, 10)
    assert equalizer.nudged(cut, "up") == cut and equalizer.nudged(cut, "home") == cut
    assert equalizer.nudged(cut, "right").freq == 20_000 and equalizer.wheeled(cut, 3).q == 10
    assert equalizer.wheeled(band, -2).q == pytest.approx(2 ** (-1 / 3))
    assert equalizer.stepped(1000, "freq", 1) == pytest.approx(1000 * 2 ** (1 / 12))
    assert equalizer.stepped(1.0, "q", -1) == pytest.approx(2 ** (-1 / 6))
    assert equalizer.stepped(11.8, "gain", 1) == 12 and equalizer.stepped(-3, "preamp", -1) == -3.5


def test_a_band_added_from_the_keyboard_goes_in_the_middle_of_the_widest_gap():
    assert equalizer.free_place([]) == pytest.approx(np.sqrt(20 * 20_000))
    bands = [Band("bell", 100), Band("bell", 200), Band("bell", 20_000)]
    assert equalizer.free_place(bands) == pytest.approx(np.sqrt(200 * 20_000))


def test_the_pill_is_one_word_and_its_tooltip_r19_4s_words():
    assert equalizer.pill(Pick("Classical", "genre", "Classical")) == (
        "Genre", "Classical, chosen by genre")  # fmt: skip
    assert equalizer.pill(Pick("Car", "song")) == ("Song", "Car, for this song")
    assert equalizer.pill(Pick("Flat", "chosen")) == ("", "")


def test_choose_by_genres_row_says_which_preset_plays_and_why():
    """N05, N06."""
    why = equalizer.why_text
    genre = Pick("Electronic", "genre", "Electronic")
    assert (
        why(genre, "Signal Fires", True)
        == "Signal Fires is Electronic, so it plays with Electronic"
    )
    assert why(genre, "", True) == "Electronic songs play with Electronic"
    assert why(Pick("Car", "song"), "Signal Fires", True) == (
        "Car was chosen for this song; the next song takes its genre's preset")  # fmt: skip
    assert why(Pick("Pop", "chosen"), "Neap Tide", True) == (
        "Neap Tide has no genre with a preset, so it plays with Pop")  # fmt: skip
    assert why(Pick("Pop", "chosen"), "", True) == (
        "Each song plays with its genre's preset, else with Pop")  # fmt: skip
    assert why(Pick("Pop", "chosen"), "Neap Tide", False) == "Every song plays with Pop"


def test_the_line_under_the_preamp_says_how_far_the_level_is_held_down_and_only_then():
    """R19.1: "−2.7 dB more, to keep from clipping"."""
    assert equalizer.clipping_text(2.7) == "−2.7 dB more, to keep from clipping"
    assert equalizer.clipping_text(0.0) == "" and equalizer.clipping_text(0.04) == ""
    assert equalizer.close_text(1.46) == "Ten sliders come within 1.5 dB of this curve"
    assert equalizer.shown_name("Bass boost", True) == "Bass boost (changed)"
    assert equalizer.shown_name("Bass boost", False) == "Bass boost"


def test_a_built_in_presets_actions_duplicate_and_a_custom_ones_update_rename_and_delete():
    """R19.3, N05, N06."""
    labels = lambda *a: [x["label"] for x in equalizer.actions(*a)]  # noqa: E731
    assert labels(True, False) == ["Duplicate", "Import…", "Export…"]
    assert labels(True, True) == ["Save as new…", "Import…", "Export…"]
    assert labels(False, False) == labels(False, True) == ["Update", "Rename…", "Delete"]
    assert [x["label"] for x in equalizer.MENU_ACTIONS] == [
        "New preset", "Save as new…", "Import…", "Export…"
    ]  # fmt: skip


def test_genres_offered_are_the_librarys_then_the_lists_once_each_and_none_the_table_has():
    """R19.4, R9.6."""
    key = lambda g: g.casefold().replace("-", "")  # noqa: E731
    library, listed = ["Synthwave", "hip-hop", " ", "Jazz"], ["Hip-Hop", "Ambient", "jazz"]
    offered = equalizer.genre_choices(library, listed, {"JAZZ": "Jazz"}, key)
    assert offered == ["Ambient", "hip-hop", "Synthwave"]


def test_import_said_after_lists_each_line_skipped_and_brought_into_range():
    got = presets.read_apo(AUTOEQ, "HD 600")
    message, details = equalizer.imported_text("HD 600", "HD 600.txt", got)
    assert message == "HD 600 imported from HD 600.txt"
    assert details == ["Skipped: Filter 3: ON NO Fc 3000 Hz",
                       "Brought into range: Filter 4: ON PK Fc 30000 Hz Gain 3 dB Q 1"]  # fmt: skip


def test_a_file_chosen_to_import_is_read_or_says_why_not(tmp_path):
    """R19.7: testing.md's "Shapes" for `equalizer`: a file gone, a folder, one too large, one
    with no filter MusiKata reads, one in UTF-16."""
    good = tmp_path / "HD 600.txt"
    good.write_bytes(AUTOEQ.encode("utf-16"))
    got = equalizer.read_preset_file(str(good))
    assert isinstance(got, Imported) and got.preset.name == "HD 600" and len(got.preset.bands) == 3
    assert equalizer.read_preset_file(str(tmp_path / "gone.txt")) == "No such file or directory"
    assert equalizer.read_preset_file(str(tmp_path)) == "Is a directory"
    big = tmp_path / "big.txt"
    big.write_bytes(b"#" * (equalizer.MAX_FILE + 1))
    assert equalizer.read_preset_file(str(big)) == "it is too large to be a preset"
    none = tmp_path / "none.txt"
    none.write_text("Device: Speakers\n")
    assert equalizer.read_preset_file(str(none)) == (
        "it holds no peak, shelf, low-pass or high-pass filter")  # fmt: skip


def test_a_file_exported_is_equalizer_apos_text_or_says_why_not(tmp_path):
    path = tmp_path / "Rock.txt"
    assert equalizer.write_preset_file(str(path), "Preamp: 0 dB\n") == ""
    assert path.read_bytes() == b"Preamp: 0 dB\r\n"  # Windows' line ends, as Equalizer APO's
    assert equalizer.write_preset_file(str(tmp_path / "no" / "Rock.txt"), "x") == (
        "No such file or directory")  # fmt: skip


# ---------- the panel over the Player bridge ----------


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    fill(i, SONGS)
    yield i
    i.close()


class Kept:
    def __init__(self):
        self.calls, self.threads = [], []

    def __call__(self, **fields):
        self.calls.append(fields)
        self.threads.append(threading.current_thread().name)
        return True

    def last(self, name):
        """The value last kept for `name`; None before any is, so a `waitUntil` on it polls on
        (it retries an assertion, but any other exception, as StopIteration, ends the wait)."""
        return next((c[name] for c in reversed(self.calls) if name in c), None)


@pytest.fixture
def make(tmp_path, index, qapp):
    """Panels over players with a fake engine, each closed after the test: make(**equalizer)
    gives (panel, player, engine, kept), `kept` what the shared settings were told."""
    made = []

    def make_(**group):
        engine = FakeEngine()
        p = bridges.Player(
            str(tmp_path), engine, read=index.read, equalizer=settings.Equalizer(**group)
        )
        (tmp_path / "Music" / ".musikata").mkdir(parents=True, exist_ok=True)
        where = nowplaying.places(str(tmp_path / "Music"), str(tmp_path / "index"), "b2c4")
        kept = Kept()
        p.keep(nowplaying.Keeping(where, index.read, FakeClock(), set_equalizer=kept))
        panel = EqualizerPanel(p, index.read, ("Ambient", "Jazz"))
        made.append((panel, p))
        return panel, p, engine, kept

    yield make_
    for panel, p in made:
        panel.shut()
        p.close()


def ids(index):
    return [r[0] for r in index.read().execute("SELECT id FROM song ORDER BY path")]


def playing(p, engine, qtbot, index):
    p.play_songs(ids(index), "")
    qtbot.waitUntil(lambda: bool(engine.ticket and engine.follower[0]), timeout=WAIT)
    qtbot.waitUntil(lambda: len(engine.tones) >= 2, timeout=WAIT)


def heard(engine, qtbot, n):
    """The tone the engine was last told, once it was told `n` in all."""
    qtbot.waitUntil(lambda: len(engine.tones) >= n, timeout=WAIT)
    return engine.tones[n - 1][1]


def test_closed_it_shows_nothing_and_opened_the_preset_playing_its_pill_and_bands(
    make, index, qtbot
):
    """N05: Electronic, chosen by genre for Signal Fires, its five bands numbered."""
    panel, p, engine, _ = make(on=True, by_genre=True, preset="Pop")
    playing(p, engine, qtbot, index)
    assert panel.property("opened") is False and panel.property("handles") == []
    panel.toggle()
    assert panel.property("opened") and panel.property("name") == "Electronic"
    assert (panel.property("pill"), panel.property("pillTip")) == (
        "Genre", "Electronic, chosen by genre")  # fmt: skip
    assert panel.property("why") == "Signal Fires is Electronic, so it plays with Electronic"
    assert panel.property("kind") == "parametric" and panel.property("builtIn")
    assert [a["id"] for a in panel.property("actions")] == ["duplicate", "import", "export"]
    handles = panel.property("handles")
    assert [h["number"] for h in handles] == [1, 2, 3, 4, 5] and handles[0]["selected"]
    assert handles[3]["name"] == "Band 4: Bell, 4.00 kHz, +2.5 dB"
    assert handles[3]["level"] == pytest.approx(2.5 / 12, abs=1e-6)
    band = panel.property("band")
    assert band["number"] == 1 and band["type"] == "low-shelf" and band["freq"]["text"] == "80.0 Hz"
    assert [t["name"] for t in panel.property("types")] == [
        "Bell", "Low shelf", "High shelf", "Low cut", "High cut"]  # fmt: skip
    assert panel.property("preamp") == {"text": "−5.0 dB", "at": pytest.approx(7 / 24)}
    assert len(panel.property("curve")) == equalizer.CURVE_POINTS
    assert len(panel.property("own")) == equalizer.CURVE_POINTS  # the selected band's own
    names = [r["name"] for r in panel.property("presets")]
    assert names == list(presets.BUILT_IN_NAMES)
    assert [r["name"] for r in panel.property("presets") if r["checked"]] == ["Electronic"]
    panel.toggle()
    assert not panel.property("opened")


def test_a_handle_dragged_sets_its_frequency_and_gain_heard_at_once_and_shown_changed(
    make, index, qtbot
):
    """R19.2, R19.3: "Bass boost (changed)" until another preset is chosen."""
    panel, p, engine, kept = make(on=True, preset="Bass boost")
    playing(p, engine, qtbot, index)
    panel.open()
    panel.dragBand(0, equalizer.fraction(200, eq.FREQS, True), 0.5)  # a shelf: its gain twice
    tone = heard(engine, qtbot, 3)
    assert tone.bands == (Band("low-shelf", pytest.approx(200), 12.0, 0.7),)
    assert panel.property("name") == "Bass boost (changed)"
    assert [a["id"] for a in panel.property("actions")][0] == "saveAs"
    assert presets.find("Bass boost", ()).bands[0].freq == 100  # the built-in as it was
    panel.wheelBand(0, 2)  # the wheel: its Q
    assert heard(engine, qtbot, 5).bands[0].q == pytest.approx(0.7 * 2 ** (1 / 3))
    panel.resetGain(0)  # a double-click: 0 dB
    assert heard(engine, qtbot, 7).bands[0].gain == 0
    panel.dragBand(5, 0.5, 0.5)  # no such band: nothing
    panel.choose("Bass boost")  # chosen again: as saved
    assert panel.property("name") == "Bass boost" and heard(engine, qtbot, 9) == presets.tone(
        presets.find("Bass boost", ()))  # fmt: skip
    qtbot.waitUntil(lambda: kept.calls != [], timeout=WAIT)  # kept on a thread of its own
    assert kept.calls == [{"preset": "Bass boost"}]  # bands set are never kept unsaved


def test_a_double_click_adds_a_bell_in_its_place_and_delete_removes_one_never_the_last(
    make, index, qtbot
):
    panel, p, engine, _ = make(on=True, preset="Bass boost")
    panel.open()
    panel.addBand(equalizer.fraction(1000, eq.FREQS, True), 0.25)
    assert [b["number"] for b in panel.property("handles")] == [1, 2]
    added = p.equalizer.preset("Bass boost").bands[1]
    assert added == Band("bell", pytest.approx(1000), 3.0, 1.0) and panel.property("selected") == 1
    panel.addBand(0.0, 0)  # 20 Hz: before the shelf, so first
    assert p.equalizer.preset("Bass boost").bands[0].freq == 20 and panel.property("selected") == 0
    for _ in range(10):
        panel.addFreeBand()  # Insert, from the keyboard
    assert len(panel.property("handles")) == 10 and not panel.property("canAdd")
    panel.removeBand(9)
    assert len(panel.property("handles")) == 9 and panel.property("selected") == 8
    for _ in range(9):
        panel.nudge(0, "delete")
    assert len(panel.property("handles")) == 1 and not panel.property("canRemove")


def test_keys_on_a_handle_move_it_and_select_it_and_tab_reaches_each_band(make, qtbot):
    """R19.2, R18.2."""
    panel, p, _, _ = make(on=True, preset="Electronic")
    panel.open()
    panel.select(3)
    assert panel.property("band")["number"] == 4 and panel.property("handles")[3]["selected"]
    panel.nudge(3, "right")
    panel.nudge(3, "up")
    panel.nudge(3, "pageDown")
    band = p.equalizer.preset("Electronic").bands[3]
    assert band == Band(
        "bell", pytest.approx(4000 * 2 ** (1 / 12)), 3.0, pytest.approx(1.2 / 2 ** (1 / 6))
    )
    panel.nudge(3, "home")
    assert p.equalizer.preset("Electronic").bands[3].gain == 0
    panel.nudge(3, "insert")
    assert len(panel.property("handles")) == 6
    panel.nudge(9, "up")  # no such band
    panel.select(9)
    assert panel.property("selected") == panel.property("handles").index(
        next(h for h in panel.property("handles") if h["selected"]))  # fmt: skip


def test_fields_typed_and_sliders_set_the_selected_band_and_the_preamp(make, qtbot):
    """R19.2: each slider's value typed into; what isn't a number leaves it."""
    panel, p, _, _ = make(on=True, preset="Electronic")
    panel.open()
    panel.select(3)
    panel.setField("freq", "5k")
    panel.setField("gain", "−4")
    panel.setField("q", "40")  # past R19.1's range: brought in
    panel.setField("preamp", "-7,5 dB")
    preset = p.equalizer.preset("Electronic")
    assert preset.bands[3] == Band("bell", 5000, -4, 10) and preset.preamp == -7.5
    band = panel.property("band")
    assert (band["freq"]["text"], band["gain"]["text"], band["q"]["text"]) == (
        "5.00 kHz", "−4.0 dB", "10.00")  # fmt: skip
    panel.setField("freq", "loud")  # not a number: as it was
    panel.setField("nothing", "3")
    assert p.equalizer.preset("Electronic").bands[3].freq == 5000
    panel.setFraction("gain", 1.0)
    panel.setFraction("freq", 0.0)
    panel.setFraction("q", 0.5)
    panel.setFraction("preamp", 0.5)
    assert p.equalizer.preset("Electronic").bands[3] == Band("bell", 20, 12, pytest.approx(1.0))
    assert p.equalizer.preset("Electronic").preamp == 0
    panel.step("preamp", -1)
    panel.step("freq", 1)
    panel.step("gain", -1)
    panel.step("q", 1)
    panel.step("nothing", 1)
    preset = p.equalizer.preset("Electronic")
    assert preset.preamp == -0.5 and preset.bands[3].gain == 11.5
    assert preset.bands[3].freq == pytest.approx(20 * 2 ** (1 / 12))
    panel.setType("high-cut")
    assert p.equalizer.preset("Electronic").bands[3].type == "high-cut"
    assert (
        panel.property("band")["hasGain"] is False and panel.property("band")["gain"]["text"] == ""
    )
    panel.setField("gain", "3")  # a cut has no gain to set
    assert p.equalizer.preset("Electronic").bands[3].gain == 11.5
    panel.setType("nonsense")
    assert p.equalizer.preset("Electronic").bands[3].type == "high-cut"


def test_the_clipping_line_shows_how_far_the_level_is_held_down_and_only_then(make, qtbot):
    """R19.1: the panel says so under the preamp, from Player.headroom."""
    panel, p, _, _ = make(on=True, preset="Electronic")
    panel.open()
    assert panel.property("clipping") == ""
    panel.setField("preamp", "0")
    held = presets.headroom_of(replace(presets.find("Electronic", ()), preamp=0))
    assert held > 0 and p.property("headroom") == pytest.approx(held)
    assert panel.property("clipping") == equalizer.clipping_text(held)


def test_duplicate_and_save_as_new_make_a_custom_preset_kept_and_chosen(make, qtbot):
    """R19.3, R19.5: built-ins can't be changed; Duplicate copies one."""
    panel, p, _, kept = make(on=True, preset="Rock")
    panel.open()
    panel.act("duplicate")
    assert panel.property("name") == "Rock copy" and not panel.property("builtIn")
    assert [a["id"] for a in panel.property("actions")] == ["update", "rename", "delete"]
    qtbot.waitUntil(lambda: any("presets" in c for c in kept.calls), timeout=WAIT)
    assert [x.name for x in kept.last("presets")] == ["Rock copy"]
    qtbot.waitUntil(lambda: kept.last("preset") == "Rock copy", timeout=WAIT)
    panel.choose("Jazz")
    panel.dragBand(0, 0.3, 0.1)  # changed: Save as new… makes one from the bands as they are
    assert panel.property("name") == "Jazz (changed)"
    panel.act("saveAs")
    sheet = panel.property("sheet")
    assert (sheet["title"], sheet["name"], sheet["problem"]) == (
        "Save as new preset",
        "Jazz copy",
        "",
    )
    panel.setName("rock copy")
    assert panel.property("sheet")["problem"] == "There is a preset named rock copy already"
    panel.submitName()  # refused: still asking
    assert panel.property("sheet")["what"] == "saveAs"
    panel.setName("Pop")
    assert panel.property("sheet")["problem"] == "Pop is a built-in preset's name"
    panel.setName(" Late Jazz ")
    panel.submitName()
    assert panel.property("sheet") == {} and panel.property("name") == "Late Jazz"
    made = presets.find("Late Jazz", p.equalizer.custom)
    assert made.bands[0].gain != presets.find("Jazz", ()).bands[0].gain or (
        made.bands[0].freq != presets.find("Jazz", ()).bands[0].freq)  # fmt: skip
    assert presets.find("Jazz", ()).bands == presets.BUILT_IN[6].bands  # Jazz as it was
    panel.act("saveAs")
    panel.cancelName()
    assert panel.property("sheet") == {}


def test_new_preset_makes_a_custom_parametric_one_of_flats_bands_chosen_and_kept(make, qtbot):
    """R19.1, R19.3: New preset starts a parametric one from Flat's five bands, named "New
    preset" or the first free name after it, chosen and kept at once."""
    taken = Preset("new preset", "graphic", 0.0, gains=(3.0,) * 10)
    panel, p, engine, kept = make(on=True, preset="Rock", presets=(taken,))
    panel.open()
    panel.act("new")
    assert panel.property("name") == "New preset 2" and not panel.property("builtIn")
    assert panel.property("kind") == "parametric" and panel.property("sheet") == {}
    made = presets.find("New preset 2", p.equalizer.custom)
    assert made == presets.new_parametric("New preset 2")
    assert made.bands == presets.find("Flat", ()).bands and made.preamp == 0.0
    assert [a["id"] for a in panel.property("actions")] == ["update", "rename", "delete"]
    qtbot.waitUntil(lambda: kept.last("preset") == "New preset 2", timeout=WAIT)
    assert [x.name for x in kept.last("presets")] == ["new preset", "New preset 2"]
    panel.act("new")
    assert panel.property("name") == "New preset 3"
    assert [x.name for x in p.equalizer.custom] == ["new preset", "New preset 2", "New preset 3"]


def test_update_rename_and_delete_change_a_custom_preset_and_keep_it(make, qtbot):
    """R19.3: Update saves the bands into it; Rename… everywhere it is named; Delete after
    asking (R6.8)."""
    car = Preset("Car", "parametric", -2.0, (Band("bell", 100, 3.0, 1.0),))
    panel, p, _, kept = make(on=True, preset="Car", presets=(car,), genres={"Rock": "Car"})
    panel.open()
    panel.setField("gain", "5")
    assert panel.property("name") == "Car (changed)"
    panel.act("update")
    assert panel.property("name") == "Car" and p.equalizer.custom[0].bands[0].gain == 5
    qtbot.waitUntil(lambda: any("presets" in c for c in kept.calls), timeout=WAIT)
    assert kept.last("presets")[0].bands[0].gain == 5
    panel.act("rename")
    assert panel.property("sheet")["name"] == "Car" and panel.property("sheet")["label"] == "Rename"
    panel.setName("Van")
    panel.submitName()
    assert panel.property("name") == "Van" and p.equalizer.table == {"Rock": "Van"}
    qtbot.waitUntil(lambda: kept.calls[-1].get("genres") == {"Rock": "Van"}, timeout=WAIT)
    assert kept.calls[-1]["preset"] == "Van" and kept.calls[-1]["presets"][0].name == "Van"
    panel.act("delete")
    assert panel.property("question")["title"] == "Delete the preset Van?"
    panel.answer(False)
    assert panel.property("question") == {} and p.equalizer.custom
    panel.act("delete")
    panel.answer(True)
    assert p.equalizer.custom == () and panel.property("name") == "Flat"
    qtbot.waitUntil(lambda: kept.calls[-1].get("presets") == [], timeout=WAIT)
    assert kept.calls[-1]["genres"] == {} and kept.calls[-1]["preset"] == "Flat"
    assert all(t.startswith("now playing") for t in kept.threads)
    for action in ("rename", "delete", "update", "nonsense"):  # a built-in's: nothing
        panel.act(action)
    assert panel.property("sheet") == {} and panel.property("question") == {}
    panel.submitName()  # nothing asked: nothing
    panel.setName("x")
    assert panel.property("sheet") == {}


def test_parametric_to_graphic_asks_first_and_a_built_in_becomes_a_custom_copy(make, index, qtbot):
    """R19.6: the old curve and the new together, how close, to confirm or cancel."""
    panel, p, engine, kept = make(on=True, preset="Rock")
    playing(p, engine, qtbot, index)
    panel.open()
    panel.setKind("graphic")
    fitted, closest = presets.to_graphic(presets.find("Rock", ()))
    assert panel.property("converting") == equalizer.close_text(closest)
    assert panel.property("compare") == pytest.approx(
        equalizer.parametric_curve(presets.graphic_bands(fitted.gains)))  # fmt: skip
    assert panel.property("kind") == "parametric"  # nothing changed yet
    panel.confirmKind(False)
    assert panel.property("converting") == "" and panel.property("compare") == []
    panel.setKind("graphic")
    panel.confirmKind(True)
    assert panel.property("name") == "Rock (graphic)" and panel.property("kind") == "graphic"
    assert [s["label"] for s in panel.property("sliders")] == list(equalizer.GRAPHIC_LABELS)
    assert len(panel.property("curve")) == equalizer.CURVE_POINTS
    made = presets.find("Rock (graphic)", p.equalizer.custom)
    assert made.from_bands == presets.find("Rock", ()).bands
    qtbot.waitUntil(lambda: any("presets" in c for c in kept.calls), timeout=WAIT)
    # back to parametric before a slider changes: the bands exactly
    panel.setKind("parametric")
    assert p.equalizer.preset("Rock (graphic)").bands == presets.find("Rock", ()).bands
    assert panel.property("name") == "Rock (graphic) (changed)"
    panel.choose("Rock (graphic)")
    panel.setSlider(0, 1.0)  # a slider changed: back to parametric is ten bells
    assert p.equalizer.preset("Rock (graphic)").from_bands is None
    panel.setKind("parametric")
    bands = p.equalizer.preset("Rock (graphic)").bands
    assert len(bands) == 10 and bands[0] == Band("bell", 31.0, 12.0, presets.GRAPHIC_Q)
    panel.setKind("graphic")  # a custom one changes kind in place, still asked first
    panel.confirmKind(True)
    assert (
        panel.property("name") == "Rock (graphic) (changed)" and panel.property("kind") == "graphic"
    )
    panel.setKind("graphic")  # already: nothing asked
    panel.setKind("nonsense")
    assert panel.property("converting") == ""
    panel.confirmKind(True)  # nothing asked: nothing


def test_a_graphic_presets_sliders_and_preamp_take_drags_keys_double_clicks_and_typing(make):
    """R19.2, N06: the preamp and ten sliders with their values."""
    car = Preset("Car", "graphic", -2.0, gains=(4.0, 3.5, 1.5, 0.0, -1.0, 0.0, 1.0, 2.0, 2.5, 2.0))
    panel, p, _, _ = make(on=True, preset="Car", presets=(car,))
    panel.open()
    sliders = panel.property("sliders")
    assert [s["text"] for s in sliders][:5] == ["+4.0", "+3.5", "+1.5", "+0.0", "−1.0"]
    assert sliders[0]["name"] == "31 Hz: +4.0 dB" and sliders[4]["at"] == pytest.approx(11 / 24)
    assert panel.property("clipping") == "−2.7 dB more, to keep from clipping"
    assert panel.property("handles") == [] and panel.property("band") == {}
    panel.setSlider(1, 0.75)
    panel.stepSlider(2, 1)
    panel.resetSlider(0)  # a double-click: 0 dB
    panel.setSliderText(3, "−6")
    panel.setSliderText(4, "lots")  # not a number: as it was
    panel.stepSlider(10, 1)  # no such slider
    panel.step("preamp", 1)
    gains = p.equalizer.preset("Car").gains
    assert gains[:5] == (0.0, 6.0, 2.0, -6.0, -1.0) and p.equalizer.preset("Car").preamp == -1.5
    panel.setField("preamp", "3")
    assert p.equalizer.preset("Car").preamp == 3 and p.equalizer.preset("Car").gains == gains
    panel.setField("gain", "3")  # a graphic preset has no selected band
    panel.step("freq", 1)
    panel.dragBand(0, 0.5, 0.5)
    panel.addBand(0.5, 0.5)
    assert p.equalizer.preset("Car").kind == "graphic"


def test_choose_by_genre_and_its_table_change_what_plays_and_are_kept(make, index, qtbot):
    """R19.4, R19.5: a genre added from the library's genres and R9.6's list."""
    panel, p, engine, kept = make(on=True, preset="Pop")
    playing(p, engine, qtbot, index)
    panel.open()
    assert panel.property("why") == "Every song plays with Pop" and not panel.property("byGenre")
    panel.setByGenre(True)
    assert panel.property("name") == "Electronic" and panel.property("byGenre")
    panel.setByGenre(True)  # no change
    qtbot.waitUntil(lambda: kept.calls == [{"by_genre": True}], timeout=WAIT)
    panel.openGenres()
    assert panel.property("genresOpen")
    qtbot.waitUntil(lambda: "Synthwave" in panel.property("genreChoices"), timeout=WAIT)
    # the library's Synthwave, Electronic and Classical are in the table but Synthwave
    assert panel.property("genreChoices") == ["Ambient", "Synthwave"]
    assert [g["genre"] for g in panel.property("genres")] == [
        "Classical", "Electronic", "Jazz", "Pop", "Rock"]  # fmt: skip
    panel.addGenre("Synthwave")  # plays the preset chosen, until another is chosen for it
    assert {"genre": "Synthwave", "preset": "Pop"} in panel.property("genres")
    panel.setGenrePreset("Electronic", "Loudness")
    assert panel.property("name") == "Loudness"  # Signal Fires plays it at once
    loudness = presets.tone(presets.find("Loudness", ()))
    # the engine is told off the GUI thread: wait for the tone itself, not a count it already has
    qtbot.waitUntil(lambda: engine.tones[-1][1] == loudness, timeout=WAIT)
    panel.removeGenre("electronic")
    assert panel.property("name") == "Pop" and panel.property("pill") == ""
    panel.removeGenre("Nothing")
    panel.setGenrePreset("Jazz", "No such preset")
    # None until the first table is kept, which is still on its way off the GUI thread
    qtbot.waitUntil(
        lambda: "Electronic" not in (kept.last("genres") or {"Electronic": ""}), timeout=WAIT
    )
    assert kept.last("genres")["Synthwave"] == "Pop"
    panel.closeGenres()
    assert not panel.property("genresOpen")


def test_a_preset_chosen_for_this_song_says_so(make, index, qtbot):
    panel, p, engine, _ = make(on=True, preset="Pop", by_genre=True)
    playing(p, engine, qtbot, index)
    panel.open()
    panel.choose("Loudness")
    assert (panel.property("pill"), panel.property("pillTip")) == (
        "Song",
        "Loudness, for this song",
    )
    assert panel.property("why") == (
        "Loudness was chosen for this song; the next song takes its genre's preset")  # fmt: skip


def test_import_makes_a_custom_preset_named_after_the_file_and_lists_what_it_skipped(
    make, tmp_path, qtbot
):
    """R19.7: on the panel's thread; a file that can't be read is said so, never a crash."""
    panel, p, _, kept = make(on=True, preset="Flat")
    panel.open()
    good = tmp_path / "Rock.txt"
    good.write_text(AUTOEQ)
    panel.importFile(QUrl.fromLocalFile(str(good)))
    qtbot.waitUntil(lambda: panel.property("message") != "", timeout=WAIT)
    assert panel.property("message") == "Rock 2 imported from Rock.txt"  # Rock is built in
    assert panel.property("details") == [
        "Skipped: Filter 3: ON NO Fc 3000 Hz",
        "Brought into range: Filter 4: ON PK Fc 30000 Hz Gain 3 dB Q 1",
    ]
    assert panel.property("name") == "Rock 2" and panel.property("handles")[2]["number"] == 3
    qtbot.waitUntil(lambda: any("presets" in c for c in kept.calls), timeout=WAIT)
    panel.dismiss()
    assert panel.property("message") == "" and panel.property("details") == []
    panel.importFile(str(tmp_path / "gone.txt"))  # a plain path, as a dialog may give
    qtbot.waitUntil(lambda: panel.property("message") != "", timeout=WAIT)
    assert panel.property("message") == "Couldn't import gone.txt: No such file or directory"
    panel.importFile(QUrl("https://example.com/eq.txt"))  # not a file: nothing
    assert panel.property("name") == "Rock 2"


def test_export_writes_the_preset_as_it_plays_and_says_where_or_why_not(make, tmp_path, qtbot):
    """R19.7: a graphic preset as its ten bells; ".txt" added to a name without one."""
    car = Preset("Car", "graphic", -2.0, gains=(1.0,) * 10)
    panel, _, _, _ = make(on=True, preset="Car", presets=(car,))
    panel.open()
    assert panel.property("exportName") == "Car.txt"
    panel.exportFile(QUrl.fromLocalFile(str(tmp_path / "Car")))
    qtbot.waitUntil(lambda: panel.property("message") != "", timeout=WAIT)
    assert panel.property("message") == "Exported to Car.txt"
    written = (tmp_path / "Car.txt").read_text()
    assert written.count("Filter") == 10 and presets.read_apo(written, "Car").preset.bands == (
        presets.graphic_bands(car.gains))  # fmt: skip
    panel.dismiss()
    panel.exportFile(QUrl.fromLocalFile(str(tmp_path / "no" / "Car.txt")))
    qtbot.waitUntil(lambda: panel.property("message") != "", timeout=WAIT)
    assert panel.property("message") == "Couldn't export to Car.txt: No such file or directory"
    panel.exportFile(QUrl("https://example.com/eq.txt"))
    panel.shut()
    panel.importFile(QUrl.fromLocalFile(str(tmp_path / "Car.txt")))  # shut: nothing starts


def test_closing_it_lets_go_of_what_it_asked(make):
    panel, _, _, _ = make(on=True, preset="Rock")
    panel.open()
    panel.setKind("graphic")
    panel.act("saveAs")
    panel.openGenres()
    panel.close()
    panel.close()  # closed already: nothing
    panel.open()
    assert panel.property("converting") == "" and panel.property("sheet") == {}
    assert not panel.property("genresOpen")


def test_the_tours_steps_show_n05_and_n06_and_put_back_what_was_there(make, index, qtbot):
    """A1.6: nothing kept."""
    panel, p, engine, kept = make(preset="Pop")
    playing(p, engine, qtbot, index)
    before = p.equalizer
    panel.go({"equalizer": "parametric"})
    assert panel.property("opened") and panel.property("name") == "Electronic"
    assert panel.property("band")["number"] == 4 and panel.property("pill") == "Genre"
    panel.go({"equalizer": "graphic"})
    assert panel.property("name") == "Car" and panel.property("pill") == "Song"
    assert panel.property("clipping") == "−2.7 dB more, to keep from clipping"
    panel.go({})
    assert not panel.property("opened") and p.equalizer is before and not before.on
    panel.go({})
    assert kept.calls == []


# ---------- in the window ----------


@pytest.fixture
def shell(tmp_path, qapp):
    root = tmp_path / "Music"
    root.mkdir()
    env = {"MUSIKATA_DATA": str(tmp_path / "data"), "HOME": str(tmp_path)}
    s = app.load(str(root), env, FakeClock(), lambda: ThreadPoolExecutor(1), FakeEngine)
    fill(
        s.index,
        [
            {**song, "artist": "Lumen Drift", "album": "Glass Harbor", "length": 200.0}
            for song in SONGS
        ],
    )
    s.library.reload()
    s.window.show()
    yield s
    s.close()


def find(shell, name):
    return tree.one(shell.window.contentItem(), name)


def at(shell, item, x=None, y=None):
    return item.mapToScene(QPointF(item.width() / 2 if x is None else x,
                                   item.height() / 2 if y is None else y)).toPoint()  # fmt: skip


def settle(shell, qtbot):
    shell.window.grabWindow()
    qtbot.waitUntil(lambda: not tour.loading(shell.window.contentItem()), timeout=WAIT)
    return shell.window.grabWindow()


@pytest.mark.slow
@pytest.mark.parametrize("kind", ["parametric", "graphic"])
def test_the_panel_loads_with_no_warning_and_its_text_in_its_boxes(shell, qtbot, qtlog, kind):
    """N05, N06, at the mockups' size and the design point (R6.2.1)."""
    shell.player.go({"queue": "Glass Harbor"})
    shell.now.go({"nowPlaying": "waveform"})
    shell.equalizer.go({"equalizer": kind})
    for size in (tour.SHOT, tour.DESIGN):
        shell.window.resize(*size)
        qtbot.waitUntil(lambda s=size: (shell.window.width(), shell.window.height()) == s,
                        timeout=WAIT)  # fmt: skip
        settle(shell, qtbot)
        assert layout.faults(shell.window) == []
    assert find(shell, "parametricView").isVisible() == (kind == "parametric")
    assert find(shell, "graphicView").isVisible() == (kind == "graphic")
    shell.equalizer.openGenres()
    shell.equalizer.act("saveAs")
    settle(shell, qtbot)
    assert find(shell, "nameSheet").isVisible() and find(shell, "genreSheet").isVisible()
    assert layout.faults(shell.window) == []
    assert [r.message for r in qtlog.records if "qml" in r.message.lower()] == []
    shell.equalizer.go({})
    assert not find(shell, "equalizer").isVisible()


@pytest.mark.slow
def test_now_playings_button_and_the_more_menu_open_it_and_esc_and_x_alone_close_it(shell, qtbot):
    """R19.2, R6.6: ⋮'s Equalizer… after Mini player, as R6.6 orders it (its order in the QML
    file: a test never reaches a menu, testing.md). Only × and Esc close it (#161): not a click
    beside it, nor one on it, its preset picker included."""
    eqp = shell.equalizer
    shell.player.go({"queue": "Glass Harbor"})
    shell.now.open()
    settle(shell, qtbot)
    button = find(shell, "equalizerButton")
    assert button.property("later") == "" and button.property("opacity") == 1
    QTest.mouseClick(
        shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(shell, button)
    )
    qtbot.waitUntil(lambda: eqp.property("opened"), timeout=WAIT)
    assert button.property("open") is True
    qtbot.waitUntil(lambda: find(shell, "equalizerPanel").hasActiveFocus(), timeout=WAIT)
    switch = find(shell, "equalizerOn")
    switch.forceActiveFocus()
    QTest.keyClick(shell.window, Qt.Key.Key_Space)  # the switch's, not the window's play
    assert eqp.property("on") and not shell.player.property("playing")
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: not eqp.property("opened"), timeout=WAIT)
    assert shell.now.property("opened")  # Esc closed the panel, not Now Playing
    qtbot.waitUntil(lambda: find(shell, "nowPlaying").hasActiveFocus(), timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)  # Now Playing has the focus back
    qtbot.waitUntil(lambda: not shell.now.property("opened"), timeout=WAIT)
    shell.now.open()
    eqp.open()
    settle(shell, qtbot)
    close = find(shell, "closeEqualizer")
    QTest.mouseClick(
        shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(shell, close)
    )
    qtbot.waitUntil(lambda: not eqp.property("opened"), timeout=WAIT)
    eqp.open()
    settle(shell, qtbot)
    QTest.mouseClick(
        shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), QPoint(20, 300)
    )  # beside it
    QTest.mouseClick(
        shell.window,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier(0),
        at(shell, find(shell, "presetPicker")),
    )  # its preset picker: its menu opens
    qtbot.wait(100)
    assert eqp.property("opened")
    QTest.keyClick(shell.window, Qt.Key.Key_Escape)  # the menu closes
    qtbot.wait(50)
    assert eqp.property("opened")
    click_close = at(shell, find(shell, "closeEqualizer"))
    QTest.mouseClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), click_close)
    qtbot.waitUntil(lambda: not eqp.property("opened"), timeout=WAIT)
    with open(os.path.join(os.path.dirname(app.__file__), "qml", "ViewHeader.qml")) as f:
        qml = f.read()
    order = [qml.index(f'objectName: "{n}"') for n in ("rescan", "changeHistory", "miniPlayerItem",
                                                       "equalizerItem")]  # fmt: skip
    assert order == sorted(order)
    assert find(shell, "header").property("equalizer") is eqp


@pytest.mark.slow
def test_a_double_click_on_the_panel_or_beside_it_plays_nothing_in_the_view_behind(shell, qtbot):
    """#163, R6.12.2: over Songs, a double click on the preset picker, the on/off switch or the
    window dimmed beside the panel played the song row under it."""
    shell.library.go({"view": "songs"})
    shell.window.resize(1280, 800)
    settle(shell, qtbot)
    shell.equalizer.open()
    settle(shell, qtbot)
    for place in (at(shell, find(shell, "equalizerOn")), QPoint(260, 300),
                  at(shell, find(shell, "presetPicker"))):  # fmt: skip
        QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), place)
        qtbot.wait(100)  # nothing is to happen behind: a short wait, then a look
        assert not shell.player.property("playing")
    assert shell.equalizer.property("opened")


@pytest.mark.slow
def test_a_handle_takes_the_mouse_and_the_keyboard_and_tab_moves_between_bands(shell, qtbot):
    """R19.2, R18.2: dragged, wheeled, double-clicked; the arrows, Delete; Tab to the next."""
    eqp, choice = shell.equalizer, shell.player.equalizer
    choice.chosen = "Electronic"
    eqp.open()
    settle(shell, qtbot)
    handle = find(shell, "handle4")
    graph = find(shell, "graph")
    start = at(shell, handle)
    QTest.mousePress(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), start)
    half = graph.height() / 2
    target = graph.mapToScene(QPointF(10 + 0.5 * (graph.width() - 20), half - 0.5 * (half - 12)))
    target = target.toPoint()
    for step in range(1, 5):
        QTest.mouseMove(shell.window, start + (target - start) * step / 4)
    QTest.mouseRelease(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), target)
    band = choice.preset("Electronic").bands[3]
    assert band.freq == pytest.approx(632, rel=0.03) and band.gain == pytest.approx(6, abs=0.2)
    assert eqp.property("selected") == 3 and handle.hasActiveFocus()
    QTest.keyClick(shell.window, Qt.Key.Key_Up)  # not the window's seek: the handle's
    assert choice.preset("Electronic").bands[3].gain == pytest.approx(band.gain + 0.5)
    QTest.keyClick(shell.window, Qt.Key.Key_Right)
    assert choice.preset("Electronic").bands[3].freq == pytest.approx(band.freq * 2 ** (1 / 12))
    QTest.keyClick(shell.window, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: eqp.property("selected") == 4, timeout=WAIT)
    QTest.keyClick(shell.window, Qt.Key.Key_Delete)
    assert len(choice.preset("Electronic").bands) == 4
    settle(shell, qtbot)
    handle = find(shell, "handle1")
    QTest.mouseDClick(
        shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), at(shell, handle)
    )
    assert choice.preset("Electronic").bands[0].gain == 0
    count = len(choice.preset("Electronic").bands)
    empty = graph.mapToScene(QPointF(graph.width() * 0.6, graph.height() * 0.9)).toPoint()
    QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0), empty)
    assert len(choice.preset("Electronic").bands) == count + 1


@pytest.mark.slow
def test_a_graphic_slider_takes_the_mouse_and_the_keyboard(shell, qtbot):
    """N06: dragged, double-clicked back to 0 dB, the arrows."""
    eqp, choice = shell.equalizer, shell.player.equalizer
    choice.custom = (Preset("Car", "graphic", -2.0, gains=(4.0,) * 10),)
    choice.chosen = "Car"
    eqp.open()
    settle(shell, qtbot)
    slider = find(shell, "slider2")
    QTest.mouseDClick(shell.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier(0),
                      at(shell, slider, 30, 32 + 20))  # fmt: skip
    assert choice.preset("Car").gains[1] == 0
    QTest.keyClick(shell.window, Qt.Key.Key_Up)
    assert choice.preset("Car").gains[1] == 0.5
