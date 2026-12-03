import QtQuick
import QtQuick.Controls.Basic
import "."

// A row of a RaisedMenu (M02's look, #143): its mark (`mark`, an icon: the check, the moon) at the
// left, its text, a muted `detail` after it ("(3 selected)"), and at the right its `note` (a
// number, its keys) or, for a submenu's row, a ›. One that can't act now (`later`: R1.5.2's read-
// only root, a bridge's note) is faded, never hidden, and says why in its tooltip; chosen only
// when `later` is "". Its sizes are its menu's.
MenuItem {
    id: item
    signal chosen()
    property string detail: item.subMenu !== null && item.subMenu.detail !== undefined ? item.subMenu.detail : ""
    property string note: ""
    property string mark: ""
    property bool mono: false
    property color ink: Theme.faint     // the note's colour
    property string later: ""
    readonly property var sizes: item.menu !== null && item.menu.sizes !== undefined ? item.menu.sizes
        : ({ row: 30, side: 14, text: 13, note: 11, tip: 12, mark: 13, markX: 26, rowRadius: 7, inset: 6, pad: 8 })
    readonly property real k: item.sizes.row / 30
    readonly property string end: item.subMenu !== null ? "›" : item.note
    implicitHeight: item.sizes.row
    implicitWidth: item.leftPadding + item.sizes.markX + label.implicitWidth
                   + (item.detail !== "" ? 6 * item.k + detailText.implicitWidth : 0)
                   + (item.end !== "" ? 2 * item.sizes.pad + endText.implicitWidth : item.sizes.pad) + item.rightPadding
    leftPadding: item.sizes.side
    rightPadding: item.sizes.side
    arrow: null
    indicator: null
    Accessible.role: item.subMenu !== null ? Accessible.ButtonMenu : Accessible.MenuItem
    Accessible.name: item.detail !== "" ? item.text + " " + item.detail : item.text
    Accessible.description: item.later
    onTriggered: if (item.later === "") item.chosen()

    contentItem: Item {
        implicitHeight: item.sizes.row
        opacity: item.later === "" ? 1 : 0.45
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            x: 1
            visible: item.mark !== ""
            name: item.mark
            size: item.sizes.mark
            color: Theme.accentHi
            lineWidth: (item.mark === "check" ? 2 : 1.7) * item.k
        }
        Text {
            id: label
            x: item.sizes.markX
            width: Math.min(implicitWidth, parent.width - x - (item.end !== "" ? endText.implicitWidth + item.sizes.pad : 0))
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            text: item.text
            color: Theme.text
            font { family: Theme.sans; pixelSize: item.sizes.text }
        }
        Text {
            id: detailText
            x: label.x + label.width + 6 * item.k
            width: Math.max(0, Math.min(implicitWidth, parent.width - x - (item.end !== "" ? endText.implicitWidth + item.sizes.pad : 0)))
            anchors.verticalCenter: parent.verticalCenter
            visible: item.detail !== ""
            elide: Text.ElideRight
            text: item.detail
            color: Theme.muted
            font { family: Theme.sans; pixelSize: item.sizes.text }
        }
        Text {
            id: endText
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: item.end
            color: item.ink
            font { family: item.mono ? Theme.mono : Theme.sans; pixelSize: item.subMenu !== null ? item.sizes.text : item.sizes.note }
        }
    }
    background: Rectangle {
        x: item.sizes.inset
        width: item.width - 2 * x
        radius: item.sizes.rowRadius
        color: item.highlighted ? Theme.hover : "transparent"
    }
    HoverHandler { id: laterHover; enabled: item.later !== "" }
    ToolTip.visible: laterHover.hovered
    ToolTip.text: item.later
    ToolTip.delay: 400
}
