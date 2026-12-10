"""MusiKata quit, and a window hidden, closed or shown, without the GIL held while Qt does it
(src/musikata/windows.py, A1.3): what each does, and that none waits on a render thread that waits
on the GIL."""

import pytest
from PySide6.QtCore import QEvent, QObject, QRect
from PySide6.QtGui import QWindow
from PySide6.QtQuick import QQuickWindow
from waits import WAIT

from musikata import windows

V = QWindow.Visibility


class Closes(QObject):
    """Counts the close events its window is sent."""

    seen = 0

    def eventFilter(self, watched, event):  # noqa: N802
        self.seen += event.type() == QEvent.Type.Close
        return False


def test_a_window_is_hidden_closed_and_shown_as_asked(qtbot):
    window = QQuickWindow()
    window.show()
    qtbot.waitExposed(window, timeout=WAIT)
    windows.hide(window)
    assert not window.isVisible()
    for visibility in (V.Maximized, V.Windowed, V.FullScreen, V.Minimized, V.AutomaticVisibility):
        windows.show_as(window, visibility)
        shown = V.Windowed if visibility == V.AutomaticVisibility else visibility
        assert window.isVisible() and window.visibility() == shown, visibility
    windows.show_as(window, V.Hidden)
    assert not window.isVisible()
    windows.show_as(window, V.Windowed)
    windows.set_geometry(window, QRect(40, 50, 320, 240))
    assert window.geometry() == QRect(40, 50, 320, 240)
    closed = Closes()
    window.installEventFilter(closed)
    windows.close(window)
    assert closed.seen == 1 and not window.isVisible()


# Qt Quick's threaded render loop (macOS's, Windows', a Linux desktop's; offscreen, forced here)
# draws on a thread of its own, and calls a Qt Quick item made in Python there, taking the GIL:
# on macOS, in CI, the quit that --play made from the Player's signal, the GIL held, ran Cocoa's
# loop, which had the render thread draw a frame, and waited for it while the waveform's
# updatePaintNode waited for the GIL. Here a node of a Python item holds the render thread inside
# a frame, then wants the GIL; the call is made from a slot as the thread waits, and the window's
# hide or close, quitting's too, waits for the frame. Made directly (app.quit(), window.close(),
# window.hide(), window.setVisibility(Hidden)), each waits forever; through `windows`, each ends.
# Offscreen, a window's setGeometry doesn't wait for its frame at the new size, as a desktop's
# does, so its case shows only that `windows.set_geometry` returns. The script itself ends without
# a wait of its own: quitting from the event loop (`quit_later`; an app.quit() from the slot, the
# window still shown after set_geometry, waited on the render thread now and then under load), a
# frame asked for once `arm` is connected, and no teardown of Python's to delete the window.
RENDER = """
import os, sys
os.environ["QSG_RENDER_LOOP"] = "threaded"
from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QWindow
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PySide6.QtQuick import QQuickItem, QSGNode
from musikata import windows

armed, rendering, asked = threading.Event(), threading.Event(), threading.Event()
drawn = []


class Node(QSGNode):
    def __init__(self):
        super().__init__()
        self.setFlag(QSGNode.Flag.UsePreprocess, True)

    def preprocess(self):  # on the render thread, drawing a frame; the GUI thread is free
        if armed.is_set() and not rendering.is_set():
            drawn.append(threading.current_thread() is not threading.main_thread())
            rendering.set()
            asked.wait(5)  # the GIL let go; then wanted back


class Item(QQuickItem):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFlag(QQuickItem.Flag.ItemHasContents, True)
        self.node = None

    def updatePaintNode(self, old, data):
        if old is None:
            self.node = Node()
            return self.node
        old.markDirty(QSGNode.DirtyStateBit.DirtyMaterial)
        return old


qmlRegisterType(Item, "Held", 1, 0, "Item")
app = QGuiApplication([])
engine = QQmlApplicationEngine()
engine.loadData(b"import QtQuick\\nimport Held\\nWindow { visible: true; width: 100; height: 100;"
                b" Item { objectName: 'item'; anchors.fill: parent } }")
window = engine.rootObjects()[0]
item = window.findChild(QQuickItem, "item")
CALLS = {
    "quit_later": windows.quit_later,
    "close": lambda: windows.close(window),
    "hide": lambda: windows.hide(window),
    "show_as": lambda: windows.show_as(window, QWindow.Visibility.Hidden),
    "set_geometry": lambda: windows.set_geometry(window, QRect(10, 10, 300, 200)),
}


def call():  # a slot, the GIL held, as the Player's signal's was
    if not rendering.is_set():
        QTimer.singleShot(5, call)
        return
    asked.set()
    CALLS[sys.argv[1]]()
    if sys.argv[1] != "quit_later":
        windows.quit_later()  # app.quit() here would wait on the render thread, the GIL held


def arm():  # after the first frame, which the GUI thread waits through as the window shows
    if not armed.is_set():
        armed.set()
        item.update()
        call()


window.frameSwapped.connect(arm, Qt.ConnectionType.QueuedConnection)
item.update()  # a frame after the connection: the first may have been swapped before it
app.exec()
print("ended" if drawn == [True] else f"not drawn on a render thread: {drawn}", flush=True)
os._exit(0)  # not Python's own teardown, which deletes the window with the GIL held: not the claim
"""


@pytest.mark.slow
@pytest.mark.parametrize("call", ["quit_later", "close", "hide", "show_as", "set_geometry"])
def test_quitting_or_closing_from_a_slot_never_waits_on_a_render_thread_wanting_the_gil(call):
    import locks

    done = locks.run(RENDER, call)
    assert done is not None, f"{call} waited on the render thread while it waited on the GIL"
    assert done.returncode == 0 and done.stdout.strip() == "ended", done.stderr
