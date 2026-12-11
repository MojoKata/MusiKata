"""Cymatic's arithmetic (src/musikata_core/analysis/cymatic.py; R11.6 to R11.6.4, R15.3, A5.8): the
pitch classes and the figure they pick, held a quarter of a second and kept through what has no
clear pitch, or the figures taking turns with Cycle pattern checked (R11.6.5); the plate's modes and
their fields, rimless or in a disc; where the plate is drawn and how many grains it holds; the sand
gathering on the still lines, looser when loud, kicked on a beat, sliding from one figure to the
next at any frame rate; the triangles and pixels of a frame, coloured round the centre; and what a
frame costs.

Why: what R11.6 promises the user sees is this arithmetic. A figure that flickers with every note
or changes on a drum, sand that jumps, looks different at 30 frames a second, or never settles,
grains coloured with a seam, or a frame that takes most of 16 ms would each show something that
isn't the music's (A5.2)."""

import math
import time

import numpy as np
import pytest

from musikata_core import settings
from musikata_core.analysis import cymatic, spectrum

STOPS = [(0x22, 0xD3, 0xEE), (0xA7, 0x8B, 0xFA), (0xF4, 0x72, 0xB6)]
RATE = 48_000
A4 = 440.0


def note(semitones_from_a, seconds=0.1, amplitude=0.5, channels=2):
    """A sine `semitones_from_a` from A 440, stereo."""
    hz = A4 * 2 ** (semitones_from_a / 12)
    t = np.arange(int(seconds * RATE)) / RATE
    wave = (amplitude * np.sin(2 * np.pi * hz * t)).astype(np.float32)
    return np.stack([wave] * channels, axis=1) if channels > 1 else wave


def noise(seconds=0.1, amplitude=0.3, seed=1):
    return (
        np.random.default_rng(seed).standard_normal((int(seconds * RATE), 2)) * amplitude
    ).astype(np.float32)


def small_plate(figure=0, rim=False, size=(320, 200), seed=3):
    plate = cymatic.Plate(rim=rim, seed=seed)
    if rim:
        plate.set_place(cymatic.disc_place(*size))
    else:
        plate.set_place(cymatic.place(size[0], size[1], size[0], size[1]))
    plate.hold(figure)
    return plate


def on_lines(plate):
    """The mean motion under the grains: 0 when every grain is on a still line."""
    return float(np.mean(plate.field().at(plate.sand.points)[0]))


# ---------- the pitch classes and the figure (R11.6.1) ----------


def test_each_bin_is_the_pitch_class_its_frequency_is_nearest():
    classes = cymatic.bin_classes(RATE)
    assert len(classes) == spectrum.SIZE // 2 + 1
    hz = RATE / spectrum.SIZE
    assert classes[round(A4 / hz)] == 9  # A
    assert classes[round(261.63 / hz)] == 0  # middle C
    assert classes[0] == -1 and classes[round(20 / hz)] == -1  # below PITCH_LOW
    assert classes[round(8000 / hz)] == -1  # above PITCH_HIGH
    assert set(classes[classes >= 0].tolist()) == set(range(12))


def test_a_sine_leads_with_its_own_pitch_class_in_any_octave():
    for semitones, expected in ((0, 9), (3, 0), (-9, 0), (-21, 0), (5, 2), (14, 11), (-12, 9)):
        energies = cymatic.chroma(note(semitones), RATE)
        assert cymatic.leading(energies) == expected, semitones
    mono = cymatic.chroma(note(7, channels=1), RATE)  # one channel: E
    assert cymatic.leading(mono) == 4


def test_silence_noise_and_nothing_heard_lead_with_no_pitch():
    assert cymatic.leading(cymatic.chroma(np.zeros((4096, 2), np.float32), RATE)) is None
    assert cymatic.leading(cymatic.chroma(None, RATE)) is None
    assert cymatic.leading(cymatic.chroma(note(0), 0)) is None
    for seed in range(5):
        assert cymatic.leading(cymatic.chroma(noise(seed=seed), RATE)) is None
    short = cymatic.chroma(note(0, seconds=0.02), RATE)  # fewer than 4,096: silence before
    assert cymatic.leading(short) == 9


def test_a_tone_buried_in_noise_still_leads_when_it_is_clearly_stronger():
    mixed = note(0, amplitude=0.5) + noise(amplitude=0.01)
    assert cymatic.leading(cymatic.chroma(mixed, RATE)) == 9


def test_a_new_class_changes_the_figure_only_after_leading_a_quarter_second():
    leader = cymatic.Leader()
    assert leader.figure == 0
    for _ in range(14):  # 14 frames at 60 a second: under a quarter
        assert leader.feed(9, 1 / 60) == 0
    assert leader.feed(9, 1 / 60) == 9  # the fifteenth: a quarter of a second
    slow = cymatic.Leader()
    for _ in range(7):
        assert slow.feed(4, 1 / 30) == 0
    assert slow.feed(4, 1 / 30) == 4  # the same time at 30 frames a second


def test_a_break_starts_the_count_again_and_no_pitch_holds_the_figure():
    leader = cymatic.Leader(2)
    for _ in range(10):
        leader.feed(7, 1 / 60)
    leader.feed(None, 1 / 60)  # a drum hit: nothing leads, the count starts again
    for _ in range(10):
        assert leader.feed(7, 1 / 60) == 2
    leader.feed(5, 1 / 60)  # another class: its own count
    for _ in range(14):
        assert leader.feed(7, 1 / 60) == 2
    assert leader.feed(7, 1 / 60) == 7
    for _ in range(100):  # silence for a while: the last figure holds
        assert leader.feed(None, 1 / 60) == 7
    assert leader.feed(7, 1 / 60) == 7  # its own class leading changes nothing
    assert leader.feed(3, -1.0) == 7  # a frame of no time counts none


# ---------- Cycle pattern (R11.6.5) ----------


def test_the_cycle_goes_from_c_up_to_b_and_back_down_each_held_its_interval():
    cycle = cymatic.Cycle(0, 15.0)
    seen = [cycle.figure]
    for _ in range(2 * cymatic.ROUND):
        for _ in range(15 * 60):  # 15 seconds at 60 frames a second
            cycle.feed(1 / 60)
        seen.append(cycle.figure)
    there = list(range(12))
    back = list(range(10, 0, -1))
    assert seen == there + back + there + back + [0]
    assert cymatic.ROUND == 22 == len(there + back)


def test_the_cycle_changes_one_interval_after_it_starts_up_from_its_figure_down_from_b():
    for interval in (10.0, 15.0, 30.0, 60.0):
        cycle = cymatic.Cycle(4, interval)
        assert cycle.feed(interval - 0.01) == 4  # not yet
        assert cycle.feed(0.01) == 5  # one interval on: the next one up
        assert cycle.feed(interval - 0.01) == 5
    top = cymatic.Cycle(11, 10.0)
    assert top.feed(10.0) == 10 and top.feed(10.0) == 9  # from B: down
    assert cymatic.Cycle(23).figure == 11 and cymatic.Cycle().interval == cymatic.CYCLE == 15.0
    assert cymatic.Cycle(0, 0.0).interval == cymatic.CYCLE  # no interval: the default


def test_the_cycle_counts_only_the_time_it_is_fed_whatever_the_frame_rate():
    at_30, at_60 = cymatic.Cycle(2, 10.0), cymatic.Cycle(2, 10.0)
    for _ in range(299):
        at_30.feed(1 / 30)
    for _ in range(599):
        at_60.feed(1 / 60)
    assert at_30.figure == at_60.figure == 2  # a frame short of 10 seconds
    assert at_30.feed(1 / 30) == at_60.feed(1 / 60) == 3
    at_30.feed(-5.0)  # a clock gone back: no time
    at_30.feed(0.0)
    assert at_30.feed(9.9) == 3
    long = cymatic.Cycle(0, 10.0)
    assert long.feed(10.0 * (cymatic.ROUND * 1000 + 3)) == 3  # many rounds in one: no wait


@pytest.mark.slow  # about 0.1 s: three figures' fields made
def test_checked_the_plate_cycles_from_the_figure_on_screen_and_unchecked_follows_the_music():
    plate = small_plate(7, size=(120, 80))
    s = spectrum.Spectrum(96, RATE)
    tone = note(0)  # A leads: the music would pick 9
    plate.set_cycle(True, 0.5)  # half a second, so the test is quick
    assert plate.cycle is not None and plate.figure == 7
    for _ in range(29):
        plate.advance(s.frame(tone, 1 / 60), tone, RATE, 1 / 60)
    assert plate.figure == 7  # the cycle's, not the music's
    plate.advance(s.frame(tone, 1 / 60), tone, RATE, 1 / 60)
    assert plate.figure == 8 and plate.kick >= cymatic.CHANGE_KICK * 0.9  # the next one up
    assert plate.loud > 0.5  # the sand follows the loudness all the same (R11.6.2)
    plate.set_cycle(True, 30.0)  # the interval changed: the count carries on, each turn longer
    assert plate.cycle.interval == 30.0 and plate.figure == 8
    plate.set_cycle(True, 0.0)  # no interval: the default
    assert plate.cycle.interval == cymatic.CYCLE
    plate.set_cycle(False)
    assert plate.cycle is None and plate.figure == 8  # handed back from the figure on screen
    for _ in range(14):
        plate.advance(s.frame(tone, 1 / 60), tone, RATE, 1 / 60)
    assert plate.figure == 8
    plate.advance(s.frame(tone, 1 / 60), tone, RATE, 1 / 60)
    assert plate.figure == 9  # the music picks it again
    plate.set_cycle(False)  # unchecked again: nothing
    assert plate.figure == 9 and plate.cycle is None


def test_cycling_the_tours_still_moment_starts_the_cycle_at_its_figure():
    plate = small_plate(2, size=(120, 80))
    plate.set_cycle(True, 1.0)
    plate.advance(np.zeros(96, np.float32), None, RATE, 0.9)
    plate.hold(5)
    assert plate.figure == 5 and plate.cycle.interval == 1.0
    plate.advance(np.zeros(96, np.float32), None, RATE, 0.9)
    assert plate.figure == 5  # its count started again
    plate.advance(np.zeros(96, np.float32), None, RATE, 0.1)
    assert plate.figure == 6


# ---------- the plate's modes and fields ----------


def test_bessels_functions_and_their_zeros_are_the_known_ones():
    assert cymatic.bessel(0, 0.0) == pytest.approx(1.0)
    assert cymatic.bessel(1, 0.0) == pytest.approx(0.0, abs=1e-9)
    assert cymatic.bessel(1, 1.0) == pytest.approx(0.44005, abs=1e-4)
    known = {(0, 1): 2.40483, (0, 2): 5.52008, (1, 1): 3.83171, (2, 1): 5.13562, (9, 1): 13.35430}
    for (n, m), zero in known.items():
        assert cymatic.bessel_zero(n, m) == pytest.approx(zero, abs=1e-4)


def test_there_are_twelve_figures_each_its_own():
    assert len(cymatic.FIGURES) == len(cymatic.NOTES) == 12
    assert len(set(cymatic.FIGURES)) == 12
    assert cymatic.NOTES[0] == "C" and cymatic.NOTES[9] == "A"
    fields = [cymatic.disc_field(f, 61).amplitude for f in range(12)]
    for i in range(12):
        for j in range(i):
            assert not np.allclose(fields[i], fields[j], atol=0.05)


def test_a_disc_has_its_largest_motion_one_inside_its_rim_and_still_lines():
    field = cymatic.disc_field(9)
    assert field.shape == (cymatic.DISC_GRID, cymatic.DISC_GRID)
    assert (field.half_x, field.half_y) == (1.0, 1.0)
    g = np.linspace(-1, 1, cymatic.DISC_GRID)
    inside = np.hypot(*np.meshgrid(g, g)) <= 1.0
    assert field.amplitude[inside].max() == pytest.approx(1.0)
    assert field.amplitude[inside].min() < 0.01  # still lines


def test_the_rimless_figure_carries_its_rings_out_evened_up():
    field = cymatic.open_field(7, 2.25, 1.5)  # G: three rings about the middle
    rows, cols = field.shape
    assert (rows, cols) == (301, 451) and field.amplitude.max() == pytest.approx(1.0)
    xs, ys = np.meshgrid(np.linspace(-2.25, 2.25, cols), np.linspace(-1.5, 1.5, rows))
    r = np.hypot(xs, ys)
    inner = field.amplitude[(r > 0.2) & (r < 1.0)].max()
    outer = field.amplitude[(r > 1.6) & (r < 2.2)].max()
    assert outer > 0.6 * inner  # the outer rings as strong as the inner, or nearly
    assert field.amplitude[(r > 1.6) & (r < 2.2)].min() < 0.02  # and with still lines out there


def test_a_point_reads_the_grid_cell_it_is_in_and_off_the_grid_its_edge():
    field = cymatic.open_field(0, 1.0, 0.5, step=0.25)
    assert field.shape == (5, 9)
    points = np.array([[-1.0, -0.5], [0.0, 0.0], [1.0, 0.5], [0.13, 0.0], [9.0, -9.0]], np.float32)
    cells = field.cells(points)
    assert cells.tolist() == [0, 2 * 9 + 4, 4 * 9 + 8, 2 * 9 + 5, 8]
    assert field.at(points).shape == (3, 5)


def test_the_fields_are_kept_for_a_size_and_made_anew_for_another():
    fields = cymatic.Fields()
    first = fields.of(3, (2.1, 1.3))
    assert fields.of(3, (2.2, 1.4)) is first  # the same box, rounded up
    assert (first.half_x, first.half_y) == (2.25, 1.5)
    for figure in (4, 5, 6):
        fields.of(figure, (2.1, 1.3))
    assert fields.of(3, (2.1, 1.3)) is not first  # only the last few are kept
    assert fields.of(3, (3.0, 1.3)).half_x == 3.0  # another size
    tiny = fields.of(3, (0.0, 0.0))  # an item not yet sized: a field a step across all the same
    assert (tiny.half_x, tiny.half_y) == (0.25, 0.25)
    disc = fields.of(3, None)
    assert disc.half_x == 1.0 and fields.of(3, None) is disc


# ---------- where it is drawn and how many grains (R11.6, R11.6.3, R15.3) ----------


def test_the_figure_is_three_eighths_of_the_windows_shorter_side_in_the_views_middle():
    where = cymatic.place(1280, 712, 1280, 800)
    assert where.unit == 300.0  # R11.6's example
    assert (where.cx, where.cy) == (640.0, 356.0)
    assert where.box == pytest.approx((1280 / 2 / 300, 800 / 2 / 300))
    rested = cymatic.place(1280, 800, 1280, 800)  # the bar slid away: the same sand, its middle
    assert rested.unit == where.unit and rested.box == where.box and rested.cy == 400.0
    assert cymatic.place(800, 1200, 800, 1280).unit == 300.0
    assert cymatic.place(0, 0, 0, 0).unit == 1.0


def test_the_grains_follow_the_windows_area_at_the_sands_density_and_are_capped():
    assert cymatic.grain_count(1280, 800) == int(0.053 * 1280 * 800)  # about 54,000
    assert 47_000 < 0.053 * 1280 * 712 < 49_000  # about 48,000 of them in the view
    fine, medium, coarse = (cymatic.grain_count(1280, 800, s) for s in cymatic.SANDS)
    assert fine > medium > coarse
    assert cymatic.GRAIN["fine"] < cymatic.GRAIN["medium"] < cymatic.GRAIN["coarse"]
    assert cymatic.grain_count(1280, 800, "lumpy") == medium
    assert cymatic.SANDS == settings.CYMATIC_SANDS  # the setting's (R11.6.3, A2.10)
    assert cymatic.grain_count(3840, 2160) == cymatic.MOST
    assert cymatic.grain_count(-10, 800) == 0
    assert cymatic.place(1280, 712, 1280, 800, "coarse").grain == cymatic.GRAIN["coarse"]


def test_the_mini_players_plate_is_a_disc_filling_its_square_with_2000_grains():
    where = cymatic.disc_place(96, 96)
    assert (where.cx, where.cy, where.unit, where.box) == (48.0, 48.0, 48.0, None)
    assert where.count == 2000 and where.grain == cymatic.DISC_GRAIN


# ---------- the sand (R11.6.2) ----------


def test_the_sand_hops_harder_the_louder_kicked_harder_and_tighter_on_the_disc():
    assert cymatic.shaking(0.0, 0.0, False) == cymatic.QUIET_HOP
    assert cymatic.shaking(1.0, 0.0, False) == cymatic.LOUD_HOP
    assert cymatic.shaking(0.5, 0.0, False) < cymatic.shaking(0.5, 1.0, False)
    assert cymatic.shaking(0.5, 0.0, True) == pytest.approx(0.75 * cymatic.shaking(0.5, 0.0, False))
    assert cymatic.shaking(7.0, 0.0, False) == cymatic.LOUD_HOP


def test_scattered_sand_gathers_on_the_still_lines():
    plate = cymatic.Plate(seed=5)
    plate.set_place(cymatic.place(320, 200, 320, 200))
    sand = plate.sand
    sand.points = sand.anywhere(len(sand))
    scattered = on_lines(plate)
    for _ in range(120):  # two seconds at 60 frames a second
        sand.step(plate.field(), 1 / 60, cymatic.shaking(0.5, 0.0, False))
    assert on_lines(plate) < 0.5 * scattered


def test_the_sand_settles_alike_at_30_and_60_frames_a_second():
    results = []
    for fps in (60, 30):
        plate = cymatic.Plate(seed=5)
        plate.set_place(cymatic.place(320, 200, 320, 200))
        plate.sand.points = plate.sand.anywhere(len(plate.sand))
        for _ in range(2 * fps):
            plate.sand.step(plate.field(), 1 / fps, cymatic.shaking(0.5, 0.0, False))
        results.append(on_lines(plate))
    assert results[1] == pytest.approx(results[0], rel=0.15)


def test_loud_music_leaves_the_sand_looser_than_quiet():
    looseness = []
    for loud in (0.1, 1.0):
        plate = small_plate(9, seed=4)
        for _ in range(90):
            plate.sand.step(plate.field(), 1 / 60, cymatic.shaking(loud, 0.0, False))
        looseness.append(on_lines(plate))
    assert looseness[1] > 1.3 * looseness[0]


def test_even_settled_some_grains_stay_loose():
    plate = small_plate(9)
    assert 0.1 < float(np.mean(plate.sand.hops == cymatic.LOOSE_HOP)) < 0.2
    amplitude = plate.field().at(plate.sand.points)[0]
    assert float(np.mean(amplitude > 0.3)) > 0.01  # strays well off the lines


def test_a_new_figure_moves_no_grain_further_than_the_shaking_does_and_it_slides_there():
    plate = small_plate(0)
    s = spectrum.Spectrum(96, RATE)

    def moves(tone, frames):
        largest = 0.0
        for _ in range(frames):
            was = plate.sand.points.copy()
            plate.advance(s.frame(tone, 1 / 60), tone, RATE, 1 / 60)
            moved = np.hypot(*(plate.sand.points - was).T)
            largest = max(largest, float(np.percentile(moved, 99)))
        return largest

    steady = moves(note(-9), 30)  # C, the figure's own class: it stays
    assert plate.figure == 0
    settled = on_lines(plate)
    changing = moves(note(-4), 60)  # F leads: after a quarter second the figure is F's
    assert plate.figure == 5
    assert changing < 2 * steady  # no jump: the sand moves as the shaking moves it, no more
    moves(note(-4), 60)
    assert on_lines(plate) < 2 * settled  # and a second on, it lies on F's lines


def test_a_bass_onset_kicks_the_sand_for_a_moment():
    plate = small_plate(0)
    quiet = np.zeros(96, np.float32)
    for _ in range(60):
        plate.advance(quiet, None, RATE, 1 / 60)
    assert plate.kick == pytest.approx(0.0, abs=1e-6)
    beat = np.zeros(96, np.float32)
    beat[:20] = 0.8
    plate.advance(beat, None, RATE, 1 / 60)
    assert plate.kick == 1.0
    for _ in range(9):  # 0.15 s
        plate.advance(quiet, None, RATE, 1 / 60)
    assert plate.kick == pytest.approx(1 / 3, rel=0.01)


def test_a_figure_change_shakes_the_sand_a_little_and_the_loudness_is_followed():
    plate = small_plate(0)
    s = spectrum.Spectrum(96, RATE)
    tone = note(0)
    for _ in range(15):
        plate.advance(s.frame(tone, 1 / 60), tone, RATE, 1 / 60)
    assert plate.figure == 9 and plate.kick >= cymatic.CHANGE_KICK * 0.9
    assert plate.loud > 0.5
    plate.advance(np.zeros(96, np.float32), None, RATE, 0.0)  # no time: nothing moves on
    assert plate.figure == 9


def test_the_sand_grows_near_the_lines_shrinks_and_stays_on_the_plate():
    plate = small_plate(9)
    sand, field = plate.sand, plate.field()
    count = len(sand)
    sand.resize(count + 2000, sand.box, field)
    assert len(sand) == len(sand.kinds) == len(sand.hops) == count + 2000
    assert float(np.mean(field.at(sand.points[count:])[0])) < 0.2  # placed near the lines
    assert sand.kinds.tolist()[:6] == [0, 1, 2, 0, 1, 2]
    sand.resize(100, (0.5, 0.5), field)
    assert len(sand) == 100 and np.all(np.abs(sand.points) <= 0.5)
    sand.points[0] = (0.7, -0.6)  # over the edge: mirrored back in
    sand.resize(100, (0.5, 0.5), field)
    assert sand.points[0].tolist() == pytest.approx([0.3, -0.4])


def test_the_disc_keeps_its_sand_inside_its_rim():
    plate = small_plate(3, rim=True, size=(96, 96))
    assert len(plate.sand) == 2000
    for _ in range(30):
        plate.sand.step(plate.field(), 1 / 60, cymatic.shaking(1.0, 1.0, True))
    assert (
        np.hypot(plate.sand.points[:, 0], plate.sand.points[:, 1]).max() <= cymatic.DISC_EDGE + 1e-5
    )


def test_no_time_or_no_grains_moves_nothing():
    plate = small_plate(0)
    was = plate.sand.points.copy()
    plate.sand.step(plate.field(), 0.0, 0.01)
    assert np.array_equal(plate.sand.points, was)
    empty = cymatic.Plate()
    empty.advance(np.zeros(96, np.float32), None, RATE, 1 / 60)  # no place yet: no sand
    assert len(empty.sand) == 0


def test_the_tours_still_moment_is_the_figure_settled():
    plate = small_plate(7)
    assert plate.figure == 7 and plate.loud == 0.7 and plate.kick == 0.0
    assert on_lines(plate) < 0.2


def test_the_tours_moment_of_music_heard_is_the_figure_shaken_looser():
    """N20, the root README's picture: as at a loud moment just after a beat (HEARD), the sand
    still on the figure's lines but shaken off them more than a paused plate's."""
    settled = small_plate(9)
    heard = cymatic.Plate(seed=3)
    heard.set_place(cymatic.place(320, 200, 320, 200))
    heard.hold(9, *cymatic.HEARD)
    assert heard.figure == 9 and (heard.loud, heard.kick) == cymatic.HEARD
    assert on_lines(settled) < on_lines(heard) < 0.3


# ---------- a frame ----------


def test_a_grains_colour_runs_from_the_top_to_the_foot_alike_on_both_sides():
    points = np.array([[0, -1], [1, 0], [-1, 0], [0, 1], [0.7, 0.7], [-0.7, 0.7]], np.float32)
    kinds = np.full(6, 1, np.intp)  # the brightest kind
    rgba = cymatic.rgba_of(cymatic.grain_colours(points, kinds, STOPS))
    alpha = cymatic.GRAINS[1][1]
    assert rgba[0].tolist() == [round(c * alpha) for c in STOPS[0]] + [round(alpha * 255)]
    assert rgba[1].tolist() == rgba[2].tolist()  # mirrored left and right
    assert rgba[4].tolist() == rgba[5].tolist()
    assert abs(int(rgba[3][0]) - round(STOPS[2][0] * alpha)) <= 3  # the foot: the end's
    assert rgba[1][2] > rgba[0][2] - 60  # the sides: the middle's violet
    dim = cymatic.rgba_of(cymatic.grain_colours(points[:1], np.zeros(1, np.intp), STOPS))
    assert dim[0][3] == round(cymatic.GRAINS[0][1] * 255)  # each kind its brightness
    assert cymatic.grain_colours(
        np.zeros((0, 2), np.float32), np.zeros(0, np.intp), STOPS
    ).shape == (0,)


def test_each_grain_is_a_square_of_its_kinds_size_at_its_place_on_the_plate():
    where = cymatic.Place(100.0, 50.0, 20.0, (2.0, 2.0), 3, 2.0)
    points = np.array([[0, 0], [1, 0], [0, -1]], np.float32)
    kinds = np.array([0, 1, 2], np.intp)
    out = cymatic.grain_vertices(points, kinds, where, STOPS)
    assert out.dtype == cymatic.VERTEX and len(out) == 18
    for i, (cx, cy) in enumerate(((100, 50), (120, 50), (100, 30))):
        square = out[6 * i : 6 * i + 6]
        side = 2.0 * cymatic.GRAINS[i][0]
        assert square["x"].min() == pytest.approx(cx - side / 2)
        assert square["x"].max() == pytest.approx(cx + side / 2)
        assert square["y"].min() == pytest.approx(cy - side / 2)
        assert square["y"].max() == pytest.approx(cy + side / 2)
        assert len({tuple(c) for c in square["rgba"].tolist()}) == 1  # one colour a grain
    assert len(cymatic.grain_vertices(np.zeros((0, 2), np.float32), kinds[:0], where, STOPS)) == 0


def test_a_frame_is_the_plates_glow_then_every_grain_premultiplied():
    plate = small_plate(0)
    out = cymatic.vertices(plate, 200.0, STOPS)
    glow = 3 * cymatic.STEPS_ROUND
    assert len(out) == glow + 6 * len(plate.sand)
    centre = out[0]
    assert (centre["x"], centre["y"]) == (160.0, 100.0)
    assert centre["rgba"][3] == round(cymatic.GLOW * 255)
    assert centre["rgba"][0] <= centre["rgba"][3]  # premultiplied
    assert out[1]["rgba"].tolist() == [0, 0, 0, 0]  # faded to nothing at its edge
    assert len(cymatic.vertices(cymatic.Plate(), 200.0, STOPS)) == 0  # no place: nothing


def test_the_disc_has_its_faint_disc_and_thin_rim_behind_its_sand():
    plate = small_plate(3, rim=True, size=(96, 96))
    xy, rgba = cymatic.backdrop(plate.place, 96.0, STOPS)
    fan, band, rim = (cymatic.STEPS_ROUND * n for n in (3, 6, 6))
    assert len(xy) == fan + band + rim
    assert rgba[0][3] == round(0.10 * 255) and rgba[fan - 1][3] == round(0.05 * 255)
    rim_rgba = rgba[fan + band :]
    assert rim_rgba[:, :3].tolist() == [[255, 255, 255]] * rim
    assert set(rim_rgba[:, 3].tolist()) == {round(cymatic.RIM_ALPHA * 255)}
    distance = np.hypot(xy[fan + band :, 0] - 48, xy[fan + band :, 1] - 48)
    assert distance.min() == pytest.approx(47.5, abs=0.01) and distance.max() == pytest.approx(
        48.5, abs=0.01
    )


def test_splatted_for_the_software_renderer_each_grain_sets_its_pixels():
    plate = cymatic.Plate()
    plate.place = cymatic.Place(5.0, 5.0, 4.0, (2.0, 2.0), 2, 1.0)
    plate.sand.points = np.array([[0, -1], [0, 1]], np.float32)
    plate.sand.kinds = np.array([1, 1], np.intp)
    image = cymatic.splat(plate, (10, 10), 1.0, STOPS)
    assert image.shape == (10, 10, 4)
    lit = np.argwhere(image[..., 3] > 0).tolist()
    assert lit == [[1, 5], [9, 5]]  # one pixel each, at (5, 1) and (5, 9)
    expected = cymatic.rgba_of(cymatic.grain_colours(plate.sand.points, plate.sand.kinds, STOPS))
    assert image[1, 5].tolist() == expected[0].tolist()
    double = cymatic.splat(plate, (10, 10), 2.0, STOPS)  # the display's pixels twice as many
    assert double.shape == (20, 20, 4) and int((double[..., 3] > 0).sum()) == 8
    plate.sand.points = np.array([[9, 9]], np.float32)  # off the image: nothing
    plate.sand.kinds = np.array([0], np.intp)
    assert not cymatic.splat(plate, (10, 10), 1.0, STOPS).any()
    assert not cymatic.splat(cymatic.Plate(), (4, 4), 1.0, STOPS).any()


@pytest.mark.speed
@pytest.mark.slow
def test_a_frame_takes_under_half_of_16_ms_and_at_most_grains_under_a_whole_one():
    """The arithmetic of a frame, measured: the spectrum of 4,096 stereo samples, the figure, the
    loudness, the sand shaken and made triangles. The best of three runs of 20 frames: about
    3 ms at 48,000 grains (Medium in 1280 × 800's view), which must stay under half a frame at 60
    a second, and about 6.5 ms at MOST, the most a full-screen window gets (A5.8), under a whole
    one."""
    s = spectrum.Spectrum(96, RATE)
    block = noise(seconds=4096 / RATE, amplitude=0.2)

    def frames(count, n=20):
        plate = cymatic.Plate()
        plate.set_place(cymatic.Place(640, 356, 300, (640 / 300, 400 / 300), count, 1.5))
        # the process's CPU time, every thread's: the arithmetic's cost, which a machine busy
        # with other tests doesn't stretch as it does the wall clock's
        start = time.process_time()
        for _ in range(n):
            levels = s.frame(block, 1 / 60)
            plate.advance(levels, block, RATE, 1 / 60)
            cymatic.vertices(plate, 712.0, STOPS)
        return (time.process_time() - start) / n

    for count, most in ((48_000, 8e-3), (cymatic.MOST, 16e-3)):
        best = min(frames(count) for _ in range(3))
        assert math.isfinite(best) and best < most, f"{count} grains: {best * 1e3:.2f} ms a frame"
