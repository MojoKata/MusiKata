import QtQuick
import QtQuick.Controls.Basic
import "."

// A song's rating, 0 to 5 stars (R10), filled up to it. Where it can be set (`settable`: a list's
// row, the Edit tags panel, the now-playing bar, R10.2) each star is a button that says which was
// clicked; what that does (sets it, or clears it when it is the rating shown) is the bridge's.
// While it can't be set (`later`, the bridge's note: R1.5.2, the music root read-only), the stars
// are faded and say why when hovered, and a click does nothing. Settable, it is reached by Tab
// (unless `reachable` is off: a list's rows, which Ctrl+1 to Ctrl+5 and Ctrl+Backspace rate) and
// ← → (↑ ↓) set the rating a star at a time (R18.2), through the same clicks (Theme.starFor).
Item {
    id: stars
    property int rating
    property real size: 10
    property bool settable: false
    property bool reachable: true
    property string later: ""
    property real spacing: 1.5
    readonly property bool waits: settable && later !== ""
    signal clicked(int star)
    implicitWidth: row.width
    implicitHeight: row.height
    width: implicitWidth
    height: implicitHeight
    opacity: waits ? 0.45 : 1
    Accessible.role: settable ? Accessible.Slider : Accessible.StaticText
    Accessible.name: rating === 1 ? qsTr("Rated 1 star") : qsTr("Rated %1 stars").arg(rating)
    Accessible.description: later
    ToolTip.visible: waits && (hovers.hovered || (activeFocus && Theme.keyboard))
    ToolTip.text: later
    ToolTip.delay: 400
    HoverHandler { id: hovers; enabled: stars.waits }
    Ring { reachable: stars.settable && stars.reachable; presses: false }
    Keys.onPressed: (event) => {
        const star = event.modifiers === Qt.NoModifier && !stars.waits ? Theme.starFor(stars.rating, event.key) : 0
        if (star > 0) {
            stars.clicked(star)
            event.accepted = true
        }
    }
    // the arrows are the stars' while they have the focus, not the window's seek (R6.9)
    Keys.onShortcutOverride: (event) => event.accepted = event.modifiers === Qt.NoModifier
        && [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down].indexOf(event.key) >= 0
    Row {
        id: row
        spacing: stars.spacing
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
                // what a click does: rates it that star, or clears the rating it shows
                // (ratings.new_rating)
                ToolTip.visible: hover.hovered
                ToolTip.text: star.index + 1 === stars.rating ? qsTr("Clear the rating")
                              : star.index === 0 ? qsTr("Rate 1 star") : qsTr("Rate %1 stars").arg(star.index + 1)
                ToolTip.delay: 400
            }
        }
    }
}
