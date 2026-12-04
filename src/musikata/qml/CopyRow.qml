import QtQuick
import "."

// A copy of a song in Needs attention's group (R2.12, L09-needs-attention): its pill (Keep on the
// copy that takes the others' plays and highest rating, Exact or Likely on each other copy against
// it), its checkbox, on when it goes (Trash, or Delete as Review… set it), its format, its path
// under the root, its plays and rating, and on the copy kept, why ("Lossless"). What a click does
// is the bridge's (`toggle`); Review… (ReviewRow) has the rest.
Item {
    id: copyRow
    required property var copy
    signal toggle()
    // narrow (a large text size, R18.3): why it is kept goes under the path, out of the line's end
    readonly property bool narrow: copyRow.width < 820
    readonly property real tail: copyRow.width - (narrow ? 160 : 360)   // where the plays, stars and why begin
    readonly property string why: copyRow.copy.kept ? copyRow.copy.why : ""
    readonly property bool whyUnder: narrow && copyRow.why !== ""
    height: whyUnder ? 60 : 52
    Accessible.role: Accessible.ListItem
    Accessible.name: copyRow.copy.path

    Rectangle {  // between this copy and the one above
        width: parent.width
        height: 1
        color: Theme.border
        visible: copyRow.y > 0
    }
    Chip {
        objectName: "copyPill"
        x: 8
        anchors.verticalCenter: parent.verticalCenter
        visible: copyRow.copy.pill !== ""
        label: copyRow.copy.pill
        tone: copyRow.copy.pillTone
        tip: copyRow.copy.pillTip
    }
    Check {  // goes: to the trash, or deleted as Review… set it
        id: check
        objectName: "trashCopy"
        x: 104
        anchors.verticalCenter: parent.verticalCenter
        mark: copyRow.copy.checked ? "all" : "none"
        Accessible.name: (copyRow.copy.state === "delete" ? qsTr("Delete %1") : qsTr("Trash %1")).arg(copyRow.copy.name)
        onToggled: copyRow.toggle()
    }
    Text {
        x: check.x + check.width + 10
        anchors.verticalCenter: parent.verticalCenter
        text: copyRow.copy.state === "delete" ? qsTr("Delete") : qsTr("Trash")
        color: copyRow.copy.checked ? Theme.err : Theme.muted
        font { family: Theme.sans; pixelSize: 14; weight: copyRow.copy.checked ? Font.DemiBold : Font.Normal }
    }
    Text {
        id: format
        x: 196
        width: 148
        anchors.verticalCenter: parent.verticalCenter
        elide: Text.ElideRight
        text: copyRow.copy.format
        color: Theme.text
        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
    }
    Text {
        id: path
        x: 356
        y: copyRow.whyUnder ? 10 : (copyRow.height - height) / 2
        width: copyRow.tail - 16 - x
        elide: Text.ElideMiddle
        text: copyRow.copy.path
        color: Theme.cell
        font { family: Theme.sans; pixelSize: 14 }
    }
    Text {
        x: copyRow.tail
        width: 64
        anchors.verticalCenter: parent.verticalCenter
        horizontalAlignment: Text.AlignRight
        elide: Text.ElideRight
        text: copyRow.copy.plays
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 13 }
    }
    Stars {
        x: copyRow.tail + 76
        anchors.verticalCenter: parent.verticalCenter
        rating: copyRow.copy.rating
        size: 12
    }
    Text {
        x: copyRow.narrow ? path.x : copyRow.tail + 156
        y: copyRow.narrow ? 33 : (copyRow.height - height) / 2
        width: copyRow.narrow ? path.width : copyRow.width - x - 8
        visible: !copyRow.narrow || copyRow.whyUnder
        elide: Text.ElideRight
        text: copyRow.why
        color: Theme.ok
        font { family: Theme.sans; pixelSize: copyRow.narrow ? 12 : 13; weight: Font.DemiBold }
    }
}
