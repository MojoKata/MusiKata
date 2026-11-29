import QtQuick
import QtQuick.Controls.Basic
import "."

// A menu's item that can wait (R1.5.2: the music root read-only): faded, never hidden, its tooltip
// saying why (`later`, a bridge's note, Library.writeNote) when hovered; chosen only when `later`
// is "". Disabled outright it would show no tooltip.
MenuItem {
    id: item
    signal chosen()
    property string later: ""
    opacity: later === "" ? 1 : 0.45
    Accessible.description: later
    ToolTip.visible: hovered && later !== ""
    ToolTip.text: later
    ToolTip.delay: 400
    onTriggered: if (item.later === "") item.chosen()
}
