"""The scan's progress in the root's card (src/musikata/scanprogress.py; R2.3): when the bar shows
and whether it still counts, the rate and time left estimated from the scan's reports and said in
the card's tooltip, and the pace that updates the card at most four times a second, by the test's
clock. In the Library: a first scan's card, and rescans that read nothing or a few files.

Why: the owner times a first scan on their own library by the card. A bar stuck at 0 while the walk
counts, an estimate that jumps about in its first seconds or freezes through a pause, or a card
redrawn for every batch of a fast disk would each mislead or cost more than it tells."""

import math

import pytest
from fakes import FakeClock, Paced, wav
from waits import WAIT

from musikata import bridges, scanprogress
from musikata.scanprogress import ScanProgress, estimate
from musikata_core import db, scanner

# ---------- the bar ----------


@pytest.mark.parametrize(
    ("on", "first", "of", "shown"),
    [
        (False, True, 0, ""),  # no scan
        (False, True, 500, ""),
        (True, True, 0, "counting"),  # a first scan's walk, still counting
        (True, True, 3, "reading"),  # a first scan of a few files
        (True, False, 0, ""),  # a rescan's walk: nothing to say yet
        (True, False, scanprogress.MANY, ""),  # a rescan reading one batch at the most
        (True, False, scanprogress.MANY + 1, "reading"),  # one reading many
    ],
)
def test_the_bar_shows_through_a_first_scan_and_a_rescan_that_reads_many(on, first, of, shown):
    assert scanprogress.bar(on, first, of) == shown


def test_the_bar_fills_done_of_of_and_stays_empty_for_none_to_read():
    assert scanprogress.fraction(4_800, 12_000) == pytest.approx(0.4)
    assert scanprogress.fraction(0, 0) == 0.0
    assert scanprogress.fraction(13, 12) == 1.0


def test_the_cards_line_says_the_files_read_of_those_to_read():
    assert scanprogress.scanning_text(0, 0) == "Scanning…"
    assert scanprogress.scanning_text(4_800, 12_000) == "Scanning… 4,800 of 12,000"


# ---------- the estimate ----------


def steady(rate, seconds, every=2.0, start=100.0, first=200):
    """Reports every `every` seconds at `rate` songs a second, the first at `start` with `first`
    read (a batch)."""
    n = int(seconds / every)
    return [(start + i * every, first + round(i * every * rate)) for i in range(n + 1)]


def test_a_steady_rate_gives_the_rate_and_the_time_left_at_it():
    reports = steady(100, 20)  # 200 at 100 s … 2,200 at 120 s
    found = estimate(reports, 12_200, 120.0)
    assert found.rate == pytest.approx(100)
    assert found.left == pytest.approx(100)  # 10,000 left at 100 a second


def test_no_estimate_until_settle_seconds_and_two_reports():
    assert estimate([(100.0, 200)], 12_000, 200.0) is None  # one report: no rate yet
    reports = steady(100, 4)  # 4 s of reading
    assert estimate(reports, 12_000, 104.0) is None
    assert estimate(reports, 12_000, 104.9) is None
    assert estimate(reports, 12_000, 105.0) is not None  # SETTLE: 5 s from the first report


def test_zero_of_zero_and_nothing_read_give_no_estimate():
    assert estimate([], 0, 100.0) is None
    assert estimate([(100.0, 0), (110.0, 0)], 0, 110.0) is None  # 0 of 0
    assert estimate([(100.0, 200), (110.0, 200)], 1_000, 110.0) is None  # nothing since


def test_a_change_of_pace_shows_within_the_window():
    """A folder of large files: 100 a second for a minute, then 20. The rate follows within
    WINDOW seconds, rather than averaging the whole scan."""
    fast = steady(100, 60)  # to 160 s, 6,200 read
    slow = [(160.0 + t, 6_200 + 20 * t) for t in range(2, 62, 2)]  # to 220 s
    reports = fast + slow
    assert estimate(fast, 50_000, 160.0).rate == pytest.approx(100)
    later = estimate(reports, 50_000, 220.0)
    assert later.rate == pytest.approx(20)
    assert later.left == pytest.approx((50_000 - 7_400) / 20)
    so_far = [r for r in reports if r[0] <= 175.0]
    halfway = estimate(so_far, 50_000, 175.0)  # the window holds some of each
    assert 20 < halfway.rate < 100


def test_a_pause_slows_the_rate_as_it_lasts_and_the_reports_after_it_bring_it_back():
    reports = steady(100, 30)  # 100 a second to 130 s
    before = estimate(reports, 20_000, 130.0)
    assert before.rate == pytest.approx(100)
    paused = estimate(reports, 20_000, 160.0)  # 30 s with no report: a drive spinning up
    assert paused.rate < before.rate / 1.5 and paused.left > before.left * 1.5
    after = reports + [(160.0 + t, 3_200 + 100 * t) for t in range(2, 62, 2)]
    assert estimate(after, 20_000, 220.0).rate == pytest.approx(100)


def test_the_last_few_files_leave_a_few_seconds_and_none_left_is_finishing():
    reports = steady(100, 20)
    few = estimate(reports, 2_203, 120.0)
    assert few.left == pytest.approx(0.03)
    assert scanprogress.detail(few) == "100 songs a second · a few seconds left"
    done = estimate(reports, 2_200, 120.0)
    assert done.left == 0
    assert scanprogress.detail(done) == "100 songs a second · finishing"
    assert scanprogress.detail(None) == ""


@pytest.mark.parametrize(
    ("rate", "said"),
    [
        (120.4, "120 songs a second"),
        (1_234.0, "1,234 songs a second"),
        (10.0, "10 songs a second"),
        (9.96, "10 songs a second"),
        (4.53, "4.5 songs a second"),
        (2.0, "2 songs a second"),
        (1.0, "1 song a second"),
        (0.4, "0.4 songs a second"),
    ],
)
def test_the_rate_is_said_whole_from_ten_and_to_a_tenth_under_it(rate, said):
    assert scanprogress.rate_text(rate) == said


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (0, "a few seconds left"),
        (9.9, "a few seconds left"),
        (10, "about 10 seconds left"),
        (42, "about 40 seconds left"),
        (43, "about 45 seconds left"),
        (57, "about 55 seconds left"),
        (58, "about 1 minute left"),
        (100, "about 2 minutes left"),
        (3_560, "about 59 minutes left"),
        (3_580, "about 1 hour left"),
        (4_000, "about 1 hour 10 minutes left"),
        (7_300, "about 2 hours left"),
        (12_000, "about 3 hours 20 minutes left"),
    ],
)
def test_the_time_left_is_rounded_so_it_doesnt_flicker(seconds, said):
    assert scanprogress.left_text(seconds) == said


# ---------- the tooltip ----------


def test_the_cards_tooltip_says_what_the_card_has_no_room_for():
    line, more = "Scanning… 4,800 of 12,000", "120 songs a second · about 1 minute left"
    both = line + "\n" + more
    assert scanprogress.card_tip("~/Music", line, "", False, False) == ""  # open: all shown
    assert scanprogress.card_tip("~/Music", line, more, False, False) == both
    assert scanprogress.card_tip("~/Music", line, "", False, True) == line  # one line
    assert scanprogress.card_tip("~/Music", line, more, False, True) == both
    assert scanprogress.card_tip("~/Music", line, "", True, True) == "~/Music\n" + line
    assert scanprogress.card_tip("~/Music", line, more, True, True) == "~/Music\n" + both


# ---------- the pace ----------


def test_the_card_may_update_once_every_quarter_second():
    assert scanprogress.due_in(None, 100.0) == 0.0
    assert scanprogress.due_in(100.0, 100.1) == pytest.approx(0.15)
    assert scanprogress.due_in(100.0, 100.25) == 0.0
    assert scanprogress.due_in(100.0, 101.0) == 0.0


def test_reports_faster_than_the_pace_show_the_first_at_once_and_the_newest_at_its_turn(qtbot):
    clock = FakeClock()
    card = ScanProgress(clock)
    updates = []
    card.shownChanged.connect(lambda: updates.append(card.shown))
    card.start(first=True)
    assert card.on and card.property("bar") == "counting" and card.shown == (0, 0)
    for done in range(200, 2_001, 200):  # ten reports in the same instant: a fast disk
        card.report(done, 10_000)
    assert card.shown == (200, 10_000)  # the first, at once
    assert card.timer.isActive() and card.timer.remainingTime() <= 250
    clock.advance(seconds=0.1)
    card.tick()  # the timer, early by the clock: nothing yet, and it waits the rest
    assert card.shown == (200, 10_000) and card.timer.isActive()
    clock.advance(seconds=0.2)
    card.tick()  # its turn: the newest held
    assert card.shown == (2_000, 10_000)
    assert card.property("bar") == "reading" and card.property("value") == pytest.approx(0.2)
    assert updates == [(0, 0), (200, 10_000), (2_000, 10_000)]  # never more than one a turn


def test_a_report_after_its_turn_shows_at_once(qtbot):
    clock = FakeClock()
    card = ScanProgress(clock)
    card.start(first=False)
    card.report(200, 1_000)
    clock.advance(seconds=2)
    card.report(400, 1_000)
    assert card.shown == (400, 1_000)


def test_the_estimate_shows_after_settling_and_moves_in_a_pause_with_no_report(qtbot):
    clock = FakeClock()
    card = ScanProgress(clock)
    card.start(first=True)
    for done in range(200, 801, 200):  # 100 a second, a batch every 2 s
        card.report(done, 12_200)
        if done < 800:
            clock.advance(seconds=2)
    assert card.property("detail") == "100 songs a second · about 2 minutes left"
    before = card.property("detail")
    assert card.timer.isActive() and card.timer.interval() == math.ceil(scanprogress.TICK * 1000)
    clock.advance(seconds=30)  # no report for 30 s
    card.tick()
    assert card.property("detail") != before
    assert card.property("detail").startswith("6.")  # 200 in the last 32 s


def test_the_end_lets_go_of_the_bar_and_a_held_report(qtbot):
    clock = FakeClock()
    card = ScanProgress(clock)
    card.start(first=True)
    card.report(200, 1_000)
    card.report(400, 1_000)  # held
    with qtbot.waitSignal(card.changed, timeout=WAIT):
        card.end()
    assert not card.on and card.property("bar") == "" and card.property("detail") == ""
    assert not card.timer.isActive()
    card.report(600, 1_000)  # a late one changes nothing
    card.tick()
    assert card.shown == (200, 1_000) and not card.on
    card.start(first=False)  # a new scan starts afresh
    assert card.shown == (0, 0) and card.property("bar") == ""


def test_a_tours_step_holds_the_card_as_a_first_scan_and_any_other_lets_go(qtbot):
    card = ScanProgress(FakeClock())
    card.go({"done": 4_800, "of": 12_000, "rate": 120.0})
    assert card.on and card.shown == (4_800, 12_000) and card.property("bar") == "reading"
    assert card.property("detail") == "120 songs a second · about 1 minute left"
    card.report(5_000, 12_000)  # held still
    card.tick()
    assert card.shown == (4_800, 12_000)
    card.go(None)
    assert not card.on and card.property("bar") == ""
    card.start(first=True)
    card.go(None)  # a scan that runs isn't let go by a step
    assert card.on


# ---------- in the Library ----------


@pytest.fixture
def index(tmp_path):
    i = db.Index(str(tmp_path / "musikata.db"))
    yield i
    i.close()


def threads():
    from concurrent.futures import ThreadPoolExecutor

    return ThreadPoolExecutor(2)


def scan(lib, qtbot):
    """Scans the root, recording the card's bar and line as they change, until the scan ends."""
    seen = []
    card = lib.property("progress")

    def note():
        seen.append((card.property("bar"), lib.property("line")))

    card.changed.connect(note)
    lib.lineChanged.connect(note)
    with qtbot.waitSignal(lib.scanningChanged, timeout=WAIT):
        lib.rescan()
    note()
    qtbot.waitUntil(lambda: not lib.property("scanning"), timeout=WAIT)
    card.changed.disconnect(note)
    lib.lineChanged.disconnect(note)
    return seen


def test_a_first_scans_card_counts_then_fills_at_its_pace_as_the_views_fill_each_batch(
    index, tmp_path, qtbot, monkeypatch
):
    root = tmp_path / "Music"
    for n in range(3):
        wav(root / f"{n}.wav", n)
    monkeypatch.setattr(scanner, "BATCH", 1)
    clock = FakeClock()  # never moved: the card's turn never comes again after its first update
    rows = []
    lib = bridges.Library(str(root), index, str(tmp_path), lambda: Paced(rows), clock=clock)
    lib.changed.connect(
        lambda: lib.property("scanning") and rows.append(lib.property("songs").rowCount())
    )
    seen = scan(lib, qtbot)
    assert sorted(set(rows) - {0}) == [1, 2, 3]  # the views, each batch
    assert seen[0] == ("counting", "Scanning…")  # the walk: counting, no bar stuck at 0
    assert ("reading", "Scanning… 1 of 3") in seen
    lines = {line for _, line in seen if line.startswith("Scanning")}
    assert lines == {"Scanning…", "Scanning… 1 of 3"}  # the card: its first report only
    assert seen[-1][0] == "" and lib.property("line").startswith("3 songs")
    assert lib.property("dot") == "ok"


def test_a_rescan_that_reads_nothing_or_a_few_files_shows_no_bar(index, tmp_path, qtbot):
    root = tmp_path / "Music"
    for n in range(3):
        wav(root / f"{n}.wav", n)
    lib = bridges.Library(str(root), index, str(tmp_path), threads, clock=FakeClock())
    scan(lib, qtbot)
    assert {bar for bar, _ in scan(lib, qtbot)} == {""}  # reads nothing
    wav(root / "3.wav", 3)
    assert {bar for bar, _ in scan(lib, qtbot)} == {""}  # reads one
    assert lib.last.added == 1


def test_the_card_tip_slot_gives_the_cards_shape_and_its_root(index, tmp_path):
    lib = bridges.Library(str(tmp_path / "Music"), index, str(tmp_path), threads)
    said = lib.cardTip(True, True, "Scanning… 1 of 3", "")
    assert said == lib.property("root") + "\nScanning… 1 of 3"
