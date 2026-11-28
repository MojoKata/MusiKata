import QtQuick
import QtQuick.Controls.Basic
import "."

// A song's rating, 0 to 5 stars (R10), filled up to it. Where it can be set (`settable`: a list's
// row, the Edit tags panel, the now-playing bar, R10.2) each star is a button that says which was
// clicked; what that does (sets it, or clears it when it is the rating shown) is the bridge's.
// While it can't be set (`later`, the bridge's note: R1.5.2, the music root read-only), the stars
// are faded and say why when hovered, and a click does nothing.
Row {
    id: stars
    property int rating
    property real size: 10
    property bool settable: false
    property string later: ""
    readonly property bool waits: settable && later !== ""
    signal clicked(int star)
    opacity: waits ? 0.45 : 1
    ToolTip.visible: waits && (hovers.hovered)
    ToolTip.text: later
    ToolTip.delay: 400
    HoverHandler { id: hovers; enabled: stars.waits }
    spacing: 1.5
    Repeater {
        model: 5
        Item {
            id: star
            required property int index
            width: stars.size
            height: stars.size
            Accessible.role: stars.settable ? Accessible.Button : Accessible.Graphic
            Accessible.name: star.index === 0 ? qsTr("1 star") : qsTr("%1 stars").arg(star.index + 1)
            Accessible.description: stars.later
            Icon {
                anchors.centerIn: parent
                name: star.index < stars.rating ? "star" : "starLine"
                color: star.index < stars.rating ? Theme.star
                     : (hover.hovered && stars.settable ? Theme.muted : Theme.borderStrong)
                size: stars.size
                lineWidth: 1.1
            }
            HoverHandler {
                id: hover
                enabled: stars.settable && !stars.waits
                cursorShape: Qt.PointingHandCursor
            }
            TapHandler {
                enabled: stars.settable && !stars.waits
                gesturePolicy: TapHandler.ReleaseWithinBounds
                onTapped: stars.clicked(star.index + 1)
            }
        }
    }
}
