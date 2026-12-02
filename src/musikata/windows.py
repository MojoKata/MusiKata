"""MusiKata quit, and a window hidden, closed, shown, or moved and resized, from Python on the GUI
thread without the GIL held while Qt does it (A1.3, docs/process/coding.md's "Threads and
processes").

Qt Quick renders a window on a thread of its own where its threaded render loop runs (macOS,
Windows, a Linux desktop), and calls MusiKata's own Qt Quick items there, in Python
(`waveitem`'s and the rest's `updatePaintNode`), which takes the GIL. Hiding or closing a window
waits for that thread to finish its frame, quitting closes every window, and on macOS quitting
runs Cocoa's own loop, which can have that thread draw a frame and wait for it. PySide keeps the
GIL through `quit`, `close`, `hide`, `setVisible`, `setVisibility` and `setGeometry` (the window
drawn at its new size before it returns): made from a slot, the GUI thread waits on the render
thread while the render thread waits on the GIL, and MusiKata freezes (`--play`'s quit did, on
macOS). `QMetaObject.invokeMethod` lets go of the GIL while Qt runs what
it calls, and the event loop holds none while it runs a queued call (`exec` lets go of it)."""

from PySide6.QtCore import Q_ARG, QCoreApplication, QMetaObject, QRect, Qt
from PySide6.QtGui import QWindow

# each visibility as the slot that shows a window that way (QWindow.setVisibility's own steps)
SHOWN = {
    QWindow.Visibility.Windowed: "showNormal",
    QWindow.Visibility.Maximized: "showMaximized",
    QWindow.Visibility.FullScreen: "showFullScreen",
    QWindow.Visibility.Minimized: "showMinimized",
    QWindow.Visibility.AutomaticVisibility: "show",
    QWindow.Visibility.Hidden: "hide",
}


def quit_later() -> None:
    """MusiKata quits once the event loop comes to it: after the slot asking returns, with no
    Python frame holding the GIL while Qt closes the windows."""
    app = QCoreApplication.instance()
    if app is not None:
        QMetaObject.invokeMethod(app, "quit", Qt.ConnectionType.QueuedConnection)


def close(window: QWindow) -> None:
    """Closes `window` now, the GIL let go while Qt closes it."""
    QMetaObject.invokeMethod(window, "close", Qt.ConnectionType.DirectConnection)


def hide(window: QWindow) -> None:
    """Hides `window` now, the GIL let go while Qt hides it."""
    QMetaObject.invokeMethod(window, "hide", Qt.ConnectionType.DirectConnection)


def show_as(window: QWindow, visibility: QWindow.Visibility) -> None:
    """`window.setVisibility(visibility)`, the GIL let go while Qt does it."""
    QMetaObject.invokeMethod(window, SHOWN[visibility], Qt.ConnectionType.DirectConnection)


def set_geometry(window: QWindow, rect: QRect) -> None:
    """`window.setGeometry(rect)` (its content's place and size, the frame outside it), the GIL
    let go while Qt does it."""
    QMetaObject.invokeMethod(
        window, "setGeometry", Qt.ConnectionType.DirectConnection, Q_ARG(QRect, rect)
    )
