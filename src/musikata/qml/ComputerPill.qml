import QtQuick
import QtQuick.Controls.Basic
import "."

// A computer of the cluster as Sync's listings show it (R20.12, R20.23, L40-attention-sync): its
// name in its color, on a tint of it with its outline. The tint is over the surface, whatever the
// row under it is, so the name reads the same on a row selected (R18.4). A name too long for it is
// cut, whole in its tooltip.
Rectangle {
    id: pill
    property string name
    property int place: 0  // its color's place in the palette
    readonly property color ink: Theme.computerInks[pill.place % Theme.computerInks.length]
    width: Math.min(160, label.implicitWidth + 18)
    height: 22
    radius: height / 2
    color: Qt.tint(Theme.surface, Qt.rgba(pill.ink.r, pill.ink.g, pill.ink.b, Theme.dark ? 0.16 : 0.10))
    border.color: Qt.rgba(pill.ink.r, pill.ink.g, pill.ink.b, 0.5)
    Accessible.role: Accessible.StaticText
    Accessible.name: pill.name
    HoverHandler { id: hover; enabled: label.truncated }
    ToolTip.visible: hover.hovered
    ToolTip.text: pill.name
    ToolTip.delay: 400
    Text {
        id: label
        anchors.centerIn: parent
        width: Math.min(implicitWidth, pill.width - 18)
        elide: Text.ElideRight
        text: pill.name
        color: pill.ink
        font { family: Theme.sans; pixelSize: 12; weight: Font.DemiBold }
    }
}
