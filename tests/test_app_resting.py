"""Controls that rest (src/musikata/resting.py; R15.4, R11.4.2): the song and controls shown on a
stir, at rest two seconds after, kept while held; their fades, at once with Reduce motion on; the
window's mouse moves and key presses stirring them only while the rest applies and the window is
active, a modifier key alone never; at rest at once as the pointer leaves the window or another
becomes active; the tour's still screens.

Why: the mini player's Cover and Analyzer and Now Playing's 3D analyzer are pictures to look at.
Controls that never rest hide them; controls that rest under the pointer, or while a menu is open,
are gone just as they are about to be used. Controls that stay up once the user has gone elsewhere,
or come up while MusiKata is in the background, are in the way of what they went to (#146)."""

import gc
import threading
import weakref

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
    assert not shown(10.0, 9.0, True, active=False)  # another app or window active: at rest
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


K = Qt.Key


@pytest.mark.parametrize(
    ("active", "key", "stirs"),
    [
        (True, None, True),  # a mouse move, the song's change
        (True, int(K.Key_A), True),
        (True, int(K.Key_Space), True),
        (False, None, False),  # a move over it, a song changing, with another app active
        (False, int(K.Key_A), False),
        (True, int(K.Key_Shift), False),  # a modifier alone
        (True, int(K.Key_Control), False),  # Cmd on macOS, as Cmd+Tab begins
        (True, int(K.Key_Meta), False),  # Ctrl on macOS
        (True, int(K.Key_Alt), False),
        (True, int(K.Key_AltGr), False),
        (True, int(K.Key_Super_L), False),
    ],
)
def test_only_an_active_windows_moves_keys_and_song_changes_show_them_never_a_modifier_alone(
    active, key, stirs
):
    assert resting.stirs(active, key) is stirs


def test_the_pointer_leaving_or_another_window_becoming_active_rests_them_at_once():
    at_once = resting.rests_at_once
    assert at_once(left=True, active=True, menu_open=False)  # the pointer left the window
    assert not at_once(left=True, active=True, menu_open=True)  # into a menu of its own
    assert at_once(left=False, active=False, menu_open=False)  # another app or window active
    assert at_once(left=False, active=False, menu_open=True)
    assert not at_once(left=False, active=True, menu_open=False)  # active again: no stir


def a_move():
    return QMouseEvent(QEvent.Type.MouseMove, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.NoButton,
                       Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)  # fmt: skip


def a_key(name=Qt.Key.Key_A):
    return QKeyEvent(QEvent.Type.KeyPress, name, Qt.KeyboardModifier.NoModifier)


def test_the_windows_mouse_moves_and_key_presses_stir_it_only_while_its_rest_applies(qapp):
    now = [100.0]
    applies = [False]
    rest = resting.Rest(clock=lambda: now[0], listening=lambda: applies[0], active=lambda: True)
    changes = []
    rest.changed.connect(lambda: changes.append(rest.shown))
    window, other = QWindow(), QWindow()
    rest.watch(window)
    move, key = a_move(), a_key()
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


def test_an_inactive_windows_moves_a_modifier_alone_and_a_song_change_while_inactive_stir_nothing(
    qapp,
):
    now, active = [100.0], [False]
    rest = resting.Rest(clock=lambda: now[0], active=lambda: active[0])
    window = QWindow()
    rest.watch(window)
    QCoreApplication.sendEvent(window, a_move())  # the pointer crossing it, another app active
    rest.stir()  # the song changing while it plays in the background
    assert not rest.shown and not rest.resting_in.isActive()
    active[0] = True
    for modifier in (Qt.Key.Key_Control, Qt.Key.Key_Meta, Qt.Key.Key_Alt, Qt.Key.Key_Shift):
        QCoreApplication.sendEvent(window, a_key(modifier))  # Cmd as Cmd+Tab begins, and the rest
    assert not rest.shown
    QCoreApplication.sendEvent(window, a_key(Qt.Key.Key_Space))
    assert rest.shown


def test_the_pointer_leaving_rests_them_at_once_and_lets_every_hold_go_but_not_into_its_menu(qapp):
    now = [100.0]
    rest = resting.Rest(clock=lambda: now[0], active=lambda: True)
    window = QWindow()
    rest.watch(window)
    QCoreApplication.sendEvent(window, a_move())
    rest.hold(True)  # the pointer onto a control
    rest.menu(True)  # and its menu opened, a window of its own
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))  # into the menu
    QCoreApplication.processEvents()  # looked at once what set it off is done
    assert rest.shown and rest.holds == 2
    rest.menu(False)  # the menu closed
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Enter))  # back from it
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Enter))  # out and back in at once
    QCoreApplication.processEvents()
    assert rest.shown
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.Leave))  # out of the window, through it
    QCoreApplication.processEvents()
    assert not rest.shown and rest.holds == 0 and not rest.resting_in.isActive()
    rest.hold(False)  # the control's hover ending after: no two seconds shown from it
    assert not rest.shown and not rest.resting_in.isActive()
    rest.hold(True)  # back over a control: let go still, until
    assert not rest.shown and rest.holds == 0
    QCoreApplication.sendEvent(window, a_move())  # the move that brought it: it holds again
    now[0] += 60
    rest.update()
    assert rest.shown and rest.holds == 1
    rest.hold(False)
    rest.menu(False)  # one too many: held by nothing all the same
    assert rest.holds == 0


def test_another_window_becoming_active_rests_them_at_once_and_coming_back_shows_nothing(qapp):
    now, active = [100.0], [True]
    rest = resting.Rest(clock=lambda: now[0], active=lambda: active[0])
    window = QWindow()
    rest.watch(window)
    QCoreApplication.sendEvent(window, a_move())
    rest.hold(True)  # a control under the pointer
    active[0] = False
    qapp.focusWindowChanged.emit(None)  # another app or window active
    assert not rest.shown and rest.holds == 0 and not rest.resting_in.isActive()
    rest.hold(True)  # a hover seen while inactive: still at rest
    rest.menu(True)
    assert not rest.shown
    rest.menu(False)
    active[0] = True
    qapp.focusWindowChanged.emit(window)  # back: nothing stirred it since
    assert not rest.shown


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


def test_a_rest_let_go_goes_at_once_its_timer_running_never_left_to_another_threads_collection(
    qapp, qtbot
):
    # one that kept its own bound method (the window's being active) was in a cycle of its own,
    # so it went only with a collection, which Python may start on any thread: freed on a worker
    # thread, its running timer couldn't be stopped there and fired into freed memory on this one
    # (tier 1's segfault in #147, A1.3)
    gc.collect(0)  # what earlier tests left of late, collected here, on the GUI thread
    window = QWindow()
    for watched, active in ((False, None), (True, None), (False, lambda: True)):
        rest = resting.Rest(active=active)
        if watched:
            rest.watch(window)
        rest.stir()
        rest.resting_in.start(1)  # its time up at once
        gone = weakref.ref(rest)
        del rest
        collecting = threading.Thread(target=gc.collect, args=(0,))  # one on another thread
        collecting.start()
        collecting.join()
        qtbot.wait(20)  # the timer's time
        assert gone() is None, (watched, active)  # gone as it was let go, here
