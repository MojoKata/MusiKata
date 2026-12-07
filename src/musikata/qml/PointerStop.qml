import QtQuick
import "."

// Where what the pointer does stops, as an element's click stops in a browser (R6.12.2, #163):
// put first in a surface over other things (a dialog's scrim, Now Playing, Up next), under all of
// its controls, it takes every press, click and double click, any button's, every turn of the
// wheel and the pointer passing over, so nothing behind the surface takes them. That includes a
// press one of the surface's controls lets go on: a TapHandler's does, and Qt hands it to the
// TapHandlers under any MouseArea in its way, a song row's among them. The surface's own controls
// go first, being over it, and a drag of theirs (a DragHandler, a Flickable) takes the press from
// it. `tapped` is a click it took, anywhere on the surface.
Item {
    id: stop
    signal tapped(point scenePosition)
    anchors.fill: parent

    TapHandler {
        // WithinBounds takes the press for this handler alone on the spot, so it goes no further
        gesturePolicy: TapHandler.WithinBounds
        acceptedButtons: Qt.AllButtons
        grabPermissions: PointerHandler.ApprovesTakeOverByAnything
        onTapped: (point) => stop.tapped(point.scenePosition)
    }
    WheelHandler { }                  // the wheel scrolls nothing behind
    HoverHandler { blocking: true }   // nothing behind shows a hover, a tooltip or its cursor
}
