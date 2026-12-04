import QtQuick
import QtQuick.Controls.Basic
import "."

// A song's mark (R2.8.2, L33): the warning glyph, amber for a problem, red for a file that couldn't
// be read; its tooltip lists the song's problems in words ("2 copies · tags differ from the path").
// A click opens the Problems panel on the song (R2.8.1), its key after the words (Ctrl+I). None (`level` "") draws nothing.
Item {
    id: mark
    signal clicked()
    property string level: ""   // "warn", "err", or "" for none
    property string tip: ""     // the song's problems in words
    property real size: 13
    width: 20
    height: 20
    visible: mark.level !== ""
    Accessible.role: Accessible.Button
    Accessible.name: mark.tip
    HoverHandler { id: markHover; cursorShape: Qt.PointingHandCursor }
    ToolTip.visible: markHover.hovered && mark.tip !== ""
    ToolTip.text: Theme.keyed(mark.tip, "problems")  // its key after it (R6.12): Ctrl+I
    ToolTip.delay: 400
    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: mark.clicked() }
    Icon { anchors.centerIn: parent; name: "attention"; size: mark.size; color: mark.level === "err" ? Theme.err : Theme.warn }
}
