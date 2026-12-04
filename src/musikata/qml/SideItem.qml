import QtQuick
import QtQuick.Controls.Basic
import "."

// A line of the sidebar (R6.3): its icon and label, highlighted while its view is open, and its
// count when it has one (Needs attention's, R2.8, L09-needs-attention), its tooltip saying what it
// counts ("14 problems across 427 songs"); a click opens it. In the sidebar narrowed to its icons,
// the icon alone, the count a small badge on it, and the label and count in its tooltip.
Item {
    id: item
    signal clicked()
    property string label
    property string icon
    property bool active
    property bool collapsed: false      // the sidebar narrowed to its icons
    property string badge: ""          // a count beside the label; "" for none
    property string badgeTip: ""       // what the count counts, in words
    height: 32
    ToolTip.visible: (item.collapsed || item.badgeTip !== "") && hover.hovered
    ToolTip.text: item.badgeTip !== "" ? item.label + " · " + item.badgeTip
                  : item.badge !== "" ? item.label + " · " + item.badge : item.label
    ToolTip.delay: 400
    Accessible.role: Accessible.Button
    Accessible.name: item.label

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: item.clicked() }
    Ring { onActivated: item.clicked() }
    Rectangle {
        x: 10
        width: item.width - 20
        height: item.height
        radius: 8
        color: Theme.hover
        visible: hover.hovered && !item.active
    }

    Rectangle {
        x: 10
        width: item.width - 20
        height: item.height
        radius: 8
        color: Theme.accentSoft
        visible: item.active
        Rectangle { y: 8; width: 3; height: 16; radius: 1.5; color: Theme.accent }
    }
    Icon {
        id: glyph
        x: item.collapsed ? (item.width - size) / 2 : 32 - size / 2
        anchors.verticalCenter: parent.verticalCenter
        name: item.icon
        size: 17
        color: item.active ? Theme.accentHi : Theme.muted
    }
    Rectangle {
        id: badge
        objectName: "sideBadge"
        // beside the label; narrowed, small on the icon's top right corner
        x: item.collapsed ? glyph.x + glyph.width - 6 : item.width - 20 - width
        y: item.collapsed ? 0 : (item.height - height) / 2
        visible: item.badge !== ""
        width: Math.max(height, count.implicitWidth + (item.collapsed ? 8 : 14))
        height: item.collapsed ? 14 : 20
        radius: height / 2
        color: Theme.warnSoft
        Text {
            id: count
            anchors.centerIn: parent
            text: item.badge
            color: Theme.warn
            font { family: Theme.sans; pixelSize: item.collapsed ? 9 : 11; weight: Font.Bold }
        }
    }
    Text {
        x: 50
        visible: !item.collapsed
        width: (badge.visible ? badge.x - 6 : item.width - 20) - x
        height: item.height
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        text: item.label
        color: item.active ? Theme.text : Theme.cell
        font { family: Theme.sans; pixelSize: 13; weight: item.active ? Font.DemiBold : Font.Normal }
    }
}
