"""Controls that rest (src/musikata/resting.py; R15.4, R11.4.2): the song and controls shown on a
stir, at rest two seconds after, kept while held; their fades, at once with Reduce motion on; the
window's mouse moves and key presses stirring them only while the rest applies; the tour's still
screens.

Why: the mini player's Cover and Analyzer and Now Playing's 3D analyzer are pictures to look at.
Controls that never rest hide them; controls that rest under the pointer, or while a menu is open,
are gone just as they are about to be used."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWindow

from musikata import resting


def test_the_song_and_controls_show_on_a_stir_and_rest_two_seconds_after_unless_held():
    shown, hold = resting.controls_shown, resting.HOLD
    assert not shown(10.0, None, False)  # nothing yet: at rest
    assert shown(10.0, 9.0, False) and shown(10.0, 10.0 - hold + 0.01, False)
    assert not shown(10.0, 10.0 - hold, False)  # two seconds on: at rest
    assert shown(100.0, 1.0, True)  # over a control, a menu open: kept
    assert not shown(5.0, 9.0, False)  # a clock gone back: none since
    assert resting.fade_ms("off") == resting.fade_ms("system") == (200, 400)
    assert resting.fade_ms("on") == (0, 0)  # Reduce motion: at once


def test_a_stir_shows_them_the_rest_hides_them_and_a_hold_keeps_them(qapp):
    now = [100.0]
    rest = resting.Rest(clock=lambda: now[0])
    assert not rest.shown
    rest.stir()
    assert rest.shown and rest.resting_in.isActive()
    now[0] += resting.HOLD
    rest.resting_in.timeout.emit()
    assert not rest.shown
    rest.hold(True)  # the pointer onto a control
    rest.hold(True)  # and a menu opened from it
    now[0] += 60
    rest.update()
    assert rest.shown
    rest.hold(False)
    assert rest.shown  # the menu still open
    rest.hold(False)  # its rest's two seconds from here
    now[0] += 1
    rest.resting_in.timeout.emit()
    assert rest.shown
    now[0] += resting.HOLD
    rest.resting_in.timeout.emit()
    assert not rest.shown
    rest.hold(False)  # one too many: held by nothing all the same
    assert rest.holds == 0
    rest.hold(True)
    rest.release()  # what held it went
    assert rest.holds == 0
    assert rest.fade == [200, 400]
    rest.set_motion("on")
    assert rest.fade == [0, 0]


def test_the_windows_mouse_moves_and_key_presses_stir_it_only_while_its_rest_applies(qapp):
    now = [100.0]
    applies = [False]
    rest = resting.Rest(clock=lambda: now[0], listening=lambda: applies[0])
    changes = []
    rest.changed.connect(lambda: changes.append(rest.shown))
    window, other = QWindow(), QWindow()
    rest.watch(window)
    move = QMouseEvent(QEvent.Type.MouseMove, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.NoButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)  # fmt: skip
    key = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
    QCoreApplication.sendEvent(window, move)
    assert not rest.shown  # its rest doesn't apply: nothing stirred
    applies[0] = True
    QCoreApplication.sendEvent(window, move)
    assert rest.shown and changes == [True]
    now[0] += resting.HOLD
    rest.update()
    QCoreApplication.sendEvent(window, key)
    assert rest.shown and changes == [True, False, True]
    now[0] += resting.HOLD
    rest.update()
    other.installEventFilter(rest)
    QCoreApplication.sendEvent(other, move)  # another window's: not this one's
    assert not rest.shown
    rest.unwatch()
    QCoreApplication.sendEvent(window, move)
    assert not rest.shown and not rest.resting_in.isActive()


def test_the_tours_screens_are_still_shown_or_at_rest_as_each_says(qapp):
    rest = resting.Rest(clock=lambda: 100.0)
    rest.stir()
    rest.still(False)  # at rest, whatever stirred it
    assert not rest.shown and rest.fade == [0, 0] and not rest.resting_in.isActive()
    rest.still(True)  # shown, as the mockups draw it
    assert rest.shown
    rest.set_motion("on")
    assert rest.fade == [0, 0]


def test_they_rest_even_when_the_timer_fires_a_moment_before_hold_is_up(qapp):
    # a coarse timer fires up to 5% early (seen: 7 times in 10, at 1.990 to 1.999 s); nothing
    # starting it again left them shown until the next stir or hold (#146)
    assert resting.left_s(10.0, None) == 0 and resting.left_s(10.0, 10.0 - resting.HOLD) == 0
    assert resting.left_s(10.0, 9.5) == pytest.approx(resting.HOLD - 0.5)
    assert resting.left_s(5.0, 9.0) == 0  # a clock gone back: none since
    now = [100.0]
    rest = resting.Rest(clock=lambda: now[0])
    rest.stir()
    now[0] += resting.HOLD - 0.25  # a coarse timer's early fire: single-shot, it stops as it fires
    rest.resting_in.stop()
    rest.resting_in.timeout.emit()
    assert rest.shown  # not yet two seconds
    assert rest.resting_in.isActive() and rest.resting_in.interval() == 250  # the moment left
    now[0] += 0.25
    rest.resting_in.timeout.emit()
    assert not rest.shown
