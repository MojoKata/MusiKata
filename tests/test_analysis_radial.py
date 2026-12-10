"""The radial analyzers' geometry and motion (src/musikata_core/analysis/radial.py; R11.5 to
R11.5.2, A5.7): the ring's size from the window and the rays' reach from the view, each band a ray
low to high clockwise from the top, the smooth curve through their tips coloured from ray to ray,
the glows, the loudness and its smoothing, each kind's ring (breath, wave, scope, ripple), the
bass onsets that start radial ripple's rings, the triangles of a frame, and what a frame costs.

Why: what R11.5 promises the user sees is this arithmetic; a ray out of its place, a curve that
misses the tips, a ring that jitters with every sample or ripples that fire on music with no beat
would each show something that isn't the music's, and a frame that takes most of 16 ms leaves
nothing for the rest of the app (A5.2)."""

import math
import time

import numpy as np
import pytest

from musikata_core.analysis import radial, spectrum

STOPS = [(0x22, 0xD3, 0xEE), (0xA7, 0x8B, 0xFA), (0xF4, 0x72, 0xB6)]
LAY = radial.place(1280.0, 712.0, 160.0)


def flat(count, level):
    return np.full(count, level, np.float32)


def sine(seconds=0.1, hz=440.0, amplitude=1.0, rate=48_000, channels=2):
    t = np.arange(int(seconds * rate)) / rate
    wave = (amplitude * np.sin(2 * np.pi * hz * t)).astype(np.float32)
    return np.stack([wave] * channels, axis=1) if channels > 1 else wave


# ---------- where it is drawn (R11.5.1) ----------


def test_the_ring_is_a_fifth_of_the_windows_shorter_side_across():
    assert radial.ring_across(1280, 800) == 160  # R11.5.1's example
    assert radial.ring_across(800, 1280) == 160 and radial.ring_across(1920, 1080) == 216
    assert radial.ring_across(-5, 10) == 0


def test_the_ring_is_centred_and_a_full_bands_ray_ends_near_the_views_edge():
    lay = radial.place(1280.0, 712.0, 160.0)
    assert (lay.cx, lay.cy, lay.radius, lay.k) == (640.0, 356.0, 80.0, 1.0)
    assert lay.start == 80.0 + radial.GAP  # just beyond the ring
    margin = max(radial.EDGE_LEAST, radial.EDGE_SHARE * 712)
    assert lay.start + lay.stub + lay.reach == pytest.approx(356.0 - margin)
    edged = radial.place(264.0, 264.0, 100.0, edge=4.0)  # the mini player's, its own edge
    assert edged.start + edged.stub + edged.reach == pytest.approx(132.0 - 4.0)
    assert edged.k == pytest.approx(50 / radial.DESIGN)


def test_the_view_growing_keeps_the_ring_and_moves_its_centre_and_reach():
    # the bar sliding away at rest (R11.4.2): the view grows down, the ring keeps its size
    shown, rested = radial.place(1280.0, 712.0, 160.0), radial.place(1280.0, 800.0, 160.0)
    assert rested.radius == shown.radius and rested.cy - shown.cy == 44.0
    assert rested.reach > shown.reach
    tiny = radial.place(100.0, 100.0, 160.0)  # no room: no reach, never less
    assert tiny.reach == 0.0
    assert radial.place(10, 10, 8000).k == radial.SCALE_MOST
    assert radial.place(10, 10, 2).k == radial.SCALE_LEAST


# ---------- the rays and the curve (R11.5) ----------


def test_each_band_is_a_ray_from_beyond_the_ring_low_to_high_clockwise_from_the_top():
    levels = np.array([1.0, 0.5, 0.0, 2.0], np.float32)  # over full: clipped
    lines = radial.rays(levels, LAY)
    assert lines.shape == (4, 4)
    x0, y0, x1, y1 = lines[0]
    assert x0 == pytest.approx(LAY.cx) and y0 == pytest.approx(LAY.cy - LAY.start)  # the top
    assert y1 == pytest.approx(LAY.cy - LAY.start - LAY.stub - LAY.reach)  # a full band's
    assert lines[1][2] > LAY.cx and lines[1][3] == pytest.approx(LAY.cy)  # then right: clockwise
    assert lines[2][3] == pytest.approx(LAY.cy + LAY.start + LAY.stub)  # silent: its stub
    assert lines[3][0] < LAY.cx and np.hypot(lines[3][2] - LAY.cx, lines[3][3] - LAY.cy) == (
        pytest.approx(LAY.start + LAY.stub + LAY.reach)
    )
    assert radial.rays(np.zeros(0, np.float32), LAY).shape == (0, 4)
    assert radial.band_places(4).tolist() == pytest.approx([0, 1 / 3, 2 / 3, 1])
    assert radial.band_places(1).tolist() == [0.0]


def test_rays_are_their_width_or_thinner_where_they_crowd():
    assert radial.ray_width(96, LAY) == pytest.approx(radial.RAY_WIDTH)
    small = radial.place(264, 264, 60)
    assert radial.ray_width(500, small) < radial.RAY_WIDTH * small.k
    assert radial.ray_width(0, LAY) == 0.0


def test_the_curve_runs_through_every_tip_each_stretch_from_one_rays_colour_to_the_next():
    levels = np.array([0.9, 0.2, 0.6, 0.1, 0.8, 0.4], np.float32)
    points, places = radial.curve(levels, LAY)
    sub = radial.per_stretch(6)
    assert len(points) == 6 * sub == len(places)
    tips = radial.rays(levels, LAY)[:, 2:4]
    assert np.allclose(points[::sub], tips, atol=1e-3)  # through each tip
    assert places[::sub].tolist() == pytest.approx(radial.band_places(6).tolist())
    assert places[1] == pytest.approx(0.2 / sub)  # from the first ray's colour to the second's
    assert places[-1] == pytest.approx(1 / sub)  # the last: from the highest back to the lowest
    distance = np.hypot(points[:, 0] - LAY.cx, points[:, 1] - LAY.cy)
    assert distance.min() >= LAY.start - 1e-3  # never inside the rays' starts


def test_the_curve_is_smooth_a_circle_for_even_levels_and_never_folds_back():
    points, _ = radial.curve(flat(48, 0.5), LAY)
    distance = np.hypot(points[:, 0] - LAY.cx, points[:, 1] - LAY.cy)
    assert np.allclose(distance, LAY.start + LAY.stub + 0.5 * LAY.reach, atol=1e-3)
    jagged = np.tile(np.array([0.0, 1.0], np.float32), 24)
    points, _ = radial.curve(jagged, LAY)
    a = np.unwrap(np.arctan2(points[:, 1] - LAY.cy, points[:, 0] - LAY.cx))
    assert np.all(np.diff(a) > 0)  # round clockwise, point after point
    assert radial.curve(np.zeros(0, np.float32), LAY)[0].shape == (0, 2)
    assert radial.per_stretch(96) == 4 and radial.per_stretch(1000) == 2


def test_a_rings_colours_run_from_the_top_to_the_foot_alike_on_both_sides():
    places = radial.round_places(8)
    assert places.tolist() == pytest.approx([0, 0.25, 0.5, 0.75, 1, 0.75, 0.5, 0.25])
    ring = radial.circle(LAY, 50.0, 4)
    assert ring[0].tolist() == pytest.approx([LAY.cx, LAY.cy - 50])
    assert ring[1].tolist() == pytest.approx([LAY.cx + 50, LAY.cy])


# ---------- the loudness ----------


def test_the_loudness_is_the_rms_in_db_its_range_mapped_to_0_to_1():
    full = radial.loudness(sine())  # a full-scale sine: -3 dB
    want = 1 + 20 * math.log10(math.sqrt(0.5)) / radial.LOUD_RANGE_DB
    assert full == pytest.approx(want, abs=1e-3)
    quieter = radial.loudness(sine(amplitude=0.1))  # 20 dB down
    assert full - quieter == pytest.approx(20 / radial.LOUD_RANGE_DB, abs=1e-3)
    assert radial.loudness(sine(amplitude=1e-4)) == 0.0  # under the range
    assert radial.loudness(sine(channels=1)) == pytest.approx(full)
    assert radial.loudness(None) == 0.0 and radial.loudness(np.zeros((0, 2), np.float32)) == 0.0
    assert radial.loudness(np.full((100, 2), 4.0, np.float32)) == 1.0  # past full scale: full
    long = np.concatenate([sine(1.0, amplitude=0.0), sine(0.1)])
    assert radial.loudness(long) == pytest.approx(full)  # the newest samples only


def test_the_loudness_drawn_rises_fast_and_falls_slowly():
    f = radial.Follower()
    f.follow(1.0, radial.ATTACK / 2)
    assert f.value == pytest.approx(0.5)  # half of the way in half the attack
    f.follow(1.0, radial.ATTACK)
    assert f.value == 1.0
    f.follow(0.0, 0.25)
    assert f.value == pytest.approx(1 - radial.FALL * 0.25)  # falls at its rate
    f.follow(0.9, 1 / 60)  # louder than it has fallen to: up again, a third of the way a frame
    assert f.value == pytest.approx(0.8 + 0.1 / (60 * radial.ATTACK))
    f.follow(0.0, 10.0)
    assert f.value == 0.0  # never below what is found
    at_once = radial.Follower(attack=0.0)
    assert at_once.follow(0.7, 0.0) == 0.7
    assert at_once.follow(0.2, -1.0) == 0.7  # a frame of no time changes nothing


# ---------- radial ripple's onsets (R11.5.2) ----------


def test_the_low_bands_level_is_the_mean_of_the_bands_under_150_hz():
    levels = np.zeros(96, np.float32)
    under = math.ceil(
        96 * math.log(radial.BASS_HZ / spectrum.LOW) / math.log(spectrum.HIGH / spectrum.LOW)
    )
    levels[:under] = 0.8
    assert radial.bass(levels) == pytest.approx(0.8)
    assert radial.bass(np.array([0.3], np.float32)) == pytest.approx(0.3)
    assert radial.bass(np.zeros(0, np.float32)) == 0.0


def kicks(every, seconds=4.0, fps=60, high=0.85, low=0.6, decay=1.5):
    """Frames of the low bands' level with a kick every `every` seconds, falling at the bands'
    rate between (A5.2): (time, level) each frame."""
    out, level = [], low
    for n in range(int(seconds * fps)):
        t = n / fps
        level = high if t % every < 1 / fps else max(low, level - decay / fps)
        out.append((t, level))
    return out


def started(frames):
    onsets = radial.Onsets()
    return [t for t, level in frames if onsets.feed(level, t)]


def test_a_ring_starts_when_the_low_bands_rise_well_above_their_last_seconds_average():
    times = started(kicks(0.5))
    assert len(times) >= 7  # every kick, after the first second has an average
    gaps = np.diff(times)
    assert np.allclose(gaps, 0.5, atol=0.02)


def test_at_most_one_ring_starts_every_quarter_second():
    times = started(kicks(0.1, high=0.95, low=0.3, decay=6.0))
    assert len(times) > 4 and np.diff(times).min() >= radial.LEAST - 1e-9


def test_music_with_no_clear_beat_starts_few_rings_or_none():
    noise = np.random.default_rng(3)
    steady = [(n / 60, 0.7 + 0.02 * noise.standard_normal()) for n in range(600)]
    assert started(steady) == []
    swell = [(n / 60, 0.3 + 0.5 * n / 600) for n in range(600)]  # a slow swell, no beat
    assert started(swell) == []
    quiet = [(t, level / 10) for t, level in kicks(0.5)]  # under the floor
    assert started(quiet) == []


# ---------- each kind's ring (R11.5.2) ----------


def radius_of(stroke):
    return np.hypot(stroke.points[:, 0] - LAY.cx, stroke.points[:, 1] - LAY.cy)


def test_breath_is_one_circle_sized_by_the_loudness_with_two_fading_echoes_behind():
    m = radial.Motion("breath")
    quiet = m.strokes(LAY)[-1]
    assert radius_of(quiet) == pytest.approx(LAY.radius * radial.BREATH_QUIET)
    for _ in range(12):  # a loud tenth of a second
        m.advance(flat(96, 0.5), sine(0.05), 48_000, 1 / 60)
    strokes = m.strokes(LAY)
    assert len(strokes) == 3
    now = strokes[-1]
    assert now.alpha == 1.0 and now.width == radial.RING_WIDTH
    assert radius_of(now).mean() == pytest.approx(
        LAY.radius * (radial.BREATH_QUIET + radial.BREATH_SPAN * m.loud)
    )
    for _ in range(12):  # silence: it shrinks, its echoes the sizes just before
        m.advance(flat(96, 0.5), None, 48_000, 1 / 60)
    older, old, now = m.strokes(LAY)
    assert radius_of(now).mean() < radius_of(old).mean() <= radius_of(older).mean()
    assert [older.alpha, old.alpha] == [radial.ECHO_ALPHAS[1], radial.ECHO_ALPHAS[0]]
    assert older.width == old.width == radial.ECHO_WIDTH
    assert m.echo(100.0) == m.echo(10.0)  # further back than is kept: the oldest kept


def test_wave_ripples_evenly_taller_when_louder_over_a_fainter_wave_both_turning():
    m = radial.Motion("wave")
    under, over = m.strokes(LAY)
    assert under.alpha == radial.UNDER_ALPHA and over.alpha == 1.0
    quiet = np.ptp(radius_of(over))
    peaks = np.sum(np.diff(np.sign(np.diff(radius_of(over)))) < 0)
    assert peaks in (radial.WAVE[0] - 1, radial.WAVE[0])  # its ripples, evenly round
    for _ in range(12):
        m.advance(flat(96, 0.5), sine(0.05), 48_000, 1 / 60)
    loud = m.strokes(LAY)[1]
    assert np.ptp(radius_of(loud)) > 3 * quiet  # taller the louder
    before = radius_of(loud)
    m.advance(flat(96, 0.5), sine(0.05), 48_000, 1.0)  # a second on: turned
    assert not np.allclose(radius_of(m.strokes(LAY)[1]), before)


def test_scope_is_the_last_hundredths_of_a_second_wrapped_round_and_mirrored():
    m = radial.Motion("scope")
    flat_ring = radius_of(m.strokes(LAY)[0])  # nothing heard: a plain ring
    assert np.allclose(flat_ring, LAY.radius * radial.SCOPE_RADIUS)
    block = sine(0.2, hz=200.0, amplitude=0.4)
    block[-1000:] = 0.0  # the newest few: silence
    m.advance(flat(96, 0.5), block, 48_000, 1 / 60)
    wave = radial.scope_wave(block, 48_000)
    assert len(wave) == radial.SCOPE_POINTS
    assert np.abs(wave[-100:]).max() == 0.0 and np.abs(wave[:50]).max() > 0.3  # its last 0.04 s
    r = radius_of(m.strokes(LAY)[0])
    count = len(r)
    assert np.allclose(r[1:], r[1:][::-1], atol=1e-3)  # mirrored left to right
    assert r[0] == pytest.approx(LAY.radius * radial.SCOPE_RADIUS)  # pinched at the top
    assert r[count // 2] == pytest.approx(LAY.radius * radial.SCOPE_RADIUS)  # and the foot
    assert np.ptp(r) > 5
    assert radial.scope_wave(None, 48_000).size == 0 and radial.scope_wave(block, 0).size == 0


def test_ripple_rings_start_on_a_beat_grow_out_to_the_rays_fade_and_go():
    m = radial.Motion("ripple")
    assert m.strokes(LAY) == []  # no beat: no ring, only the middle's glow
    levels = flat(96, 0.4)
    for _ in range(60):
        m.advance(levels, None, 48_000, 1 / 60)
    assert m.ripples == []
    levels[:10] = 0.9  # a kick
    m.advance(levels, None, 48_000, 1 / 60)
    assert len(m.ripples) == 1
    born = m.strokes(LAY)[0]
    assert radius_of(born).mean() < LAY.radius * 0.2 and born.alpha > 0.85
    levels[:10] = 0.4
    for _ in range(30):  # half a second on
        m.advance(levels, None, 48_000, 1 / 60)
    half = m.strokes(LAY)[0]
    assert LAY.radius * 0.5 < radius_of(half).mean() < LAY.start
    assert half.alpha == pytest.approx(radial.RIPPLE_ALPHA * 0.5, abs=0.03)
    for _ in range(31):
        m.advance(levels, None, 48_000, 1 / 60)
    assert m.ripples == [] and m.strokes(LAY) == []  # gone after a second


def test_the_tours_still_moment_is_the_sketchs():
    for kind in radial.KINDS:
        m = radial.Motion(kind)
        m.hold()
        assert m.loud == pytest.approx(0.85) and m.strokes(LAY)
    m = radial.Motion("ripple")
    m.hold()
    assert len(m.strokes(LAY)) == 3
    assert radial.Motion("nothing").kind == "breath"


# ---------- a frame ----------


def test_a_frame_is_the_glows_the_rays_at_75_the_curve_full_bright_then_the_ring():
    m = radial.Motion("breath")
    m.hold()
    levels = flat(96, 0.5)
    frame = radial.parts(levels, m, LAY)
    xy, rgba = radial.vertices(frame, STOPS)
    sub = radial.per_stretch(96)
    glow = (radial.STEPS // 2) * 9  # the middle's: a fan and a ring of STEPS // 2 steps each
    between = 96 * sub * 6
    rays = 96 * 6
    curve = 96 * sub * 6
    ring = 3 * radial.STEPS * 6
    assert len(xy) == len(rgba) == glow + between + rays + curve + ring
    assert len(xy) % 3 == 0
    at = glow + between
    assert set(rgba[at : at + rays, 3].tolist()) == {round(radial.RAY_ALPHA * 255)}
    assert rgba[at, :3].tolist() == list(STOPS[0])  # the lowest band: cyan
    assert rgba[at + rays - 1, :3].tolist() == list(STOPS[2])  # the highest: pink
    at += rays
    assert set(rgba[at : at + curve, 3].tolist()) == {255}
    glows = rgba[glow : glow + between, 3]
    assert set(glows.tolist()) == {round(radial.GLOW_IN * 255), round(radial.GLOW_OUT * 255)}
    centre = rgba[0]
    assert centre[3] == round(frame.middle * 255) and frame.middle > radial.MIDDLE_QUIET


def test_the_middle_glows_brighter_the_louder_the_music():
    quiet = radial.parts(flat(48, 0.2), radial.Motion(), LAY)
    assert quiet.middle == radial.MIDDLE_QUIET
    loud = radial.Motion()
    loud.follower.value = 1.0
    assert radial.parts(flat(48, 0.2), loud, LAY).middle == radial.MIDDLE_LOUD
    xy, rgba = radial.middle_glow(LAY, 0.5, STOPS)
    assert xy[0].tolist() == [LAY.cx, LAY.cy] and rgba[0, 3] == round(0.5 * 255)
    assert rgba[-2, 3] == 0  # its edge: nothing


def test_lines_and_rings_as_triangles():
    lines = np.array([[0, 0, 10, 0], [5, 5, 5, 5]], np.float32)  # the second of no length
    tri = radial.segments(lines, 2.0)
    assert tri.shape == (12, 2)
    assert tri[:6, 1].min() == -1.0 and tri[:6, 1].max() == 1.0
    assert np.all(tri[6:] == 5.0)  # six points on its start: nothing drawn
    assert radial.segments(np.zeros((0, 4), np.float32), 2.0).shape == (0, 2)
    square = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], np.float32)
    tri, corners = radial.ribbon(square, 2.0)
    assert tri.shape == (24, 2) and corners.tolist()[:6] == [0, 0, 1, 0, 1, 1]
    assert radial.ribbon(square[:1], 2.0)[0].shape == (0, 2)
    assert radial.ribbon(square, 0.0)[0].shape == (0, 2)
    same = np.zeros((3, 2), np.float32)  # all on one point: no direction, no fault
    assert np.isfinite(radial.ribbon(same, 1.0)[0]).all()
    between, colours = radial.between(LAY, square[:1], np.zeros(1, np.float32), STOPS)
    assert between.shape == (0, 2) and colours.shape == (0, 4)


def test_colours_run_along_the_stops_at_each_alpha():
    got = radial.colours(np.array([0.0, 0.5, 1.0, 2.0], np.float32), 0.5, STOPS)
    assert got[:, :3].tolist() == [list(STOPS[0]), list(STOPS[1]), list(STOPS[2]), list(STOPS[2])]
    assert set(got[:, 3].tolist()) == {128}
    one = radial.colours(np.array([0.3], np.float32), np.array([1.0], np.float32), [(1, 2, 3)])
    assert one.tolist() == [[1, 2, 3, 255]]
    assert radial.colours(np.array([0.3], np.float32), 1.0, [])[0].tolist() == [255] * 4
    assert radial.colours(np.zeros(0, np.float32), 1.0, STOPS).shape == (0, 4)


@pytest.mark.speed
def test_a_frame_of_128_bands_leaves_most_of_a_16_ms_frame():
    """The arithmetic of a frame at the most bands, measured: the spectrum of 4,096 stereo
    samples, the ring moved on, the frame laid out and made triangles. The best of three runs of
    20 frames of each kind; it takes about a millisecond, and must stay under 4 ms, a quarter of
    a frame at 60 a second."""
    rate = 48_000
    s = spectrum.Spectrum(128, rate)
    noise = np.random.default_rng(1)
    block = (noise.standard_normal((spectrum.SIZE, 2)) * 0.2).astype(np.float32)
    lay = radial.place(1920.0, 1000.0, 216.0)

    def frames(kind, n=20):
        m = radial.Motion(kind)
        # the process's CPU time, every thread's: the arithmetic's cost, which a machine busy
        # with other tests doesn't stretch as it does the wall clock's
        start = time.process_time()
        for _ in range(n):
            levels = s.frame(block, 1 / 60)
            m.advance(levels, block, rate, 1 / 60)
            radial.vertices(radial.parts(levels, m, lay), STOPS)
        return (time.process_time() - start) / n

    for kind in radial.KINDS:
        best = min(frames(kind) for _ in range(3))
        assert best < 4e-3, f"{kind}: {best * 1e3:.3f} ms a frame"


def test_the_plate_kind_draws_the_rays_with_no_ring_and_no_middle_glow():
    # Radial cymatic's rays (R15.3): the sand plate takes the ring's place and is its middle
    m = radial.Motion(radial.PLATE)
    m.hold()
    assert m.kind == "plate" and radial.PLATE not in radial.KINDS
    frame = radial.parts(flat(72, 0.5), m, radial.place(212.0, 212.0, 96.0))
    assert frame.strokes == [] and frame.middle == 0.0 and len(frame.rays) == 72
    xy, rgba = radial.vertices(frame, STOPS)
    glow = 3 * (radial.STEPS // 2) + 6 * (radial.STEPS // 2)  # the middle's: all of it clear
    assert not rgba[:glow, 3].any() and rgba[glow:, 3].any()
