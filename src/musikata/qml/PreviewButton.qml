import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes
import "."

// A preview player (R7.11): ▶ plays the song by itself, the queue's song paused and the queue
// untouched; ⏸ while it plays. Its ring, a thin arc in the accent colour round its circle from the
// top clockwise, shows how far through its song it is (the Disc mini player's, with no track
// under it: none at the start), and isn't clicked. What it shows is the previews' (`states`, by its
// `key`, musikata.previews); a key not there is a button at rest. A song that can't play is faded
// and does nothing, its tooltip saying why (`note`).
Item {
    id: button
    property var previews: null       // the Player's preview players (previewPlayers)
    property string key: ""           // its place's name for it: "attention:…", "review:…", …
    property int song: -1             // the song's id, or -1 and its `path`
    property string path: ""
    property string name: ""          // what a screen reader says it plays
    property bool playable: true
    property string note: ""          // why it can't play, when it can't
    property real iconSize: 14
    readonly property var told: button.previews !== null ? (button.previews.states[button.key] || null) : null
    readonly property bool held: button.told !== null  // playing, or paused partway
    readonly property bool playing: button.held && button.told.playing === true
    readonly property real progress: button.held ? button.told.progress : 0
    width: 32
    height: 32
    opacity: button.playable ? 1 : 0.45
    Accessible.role: Accessible.Button
    Accessible.name: (button.playing ? qsTr("Pause %1") : qsTr("Preview %1")).arg(button.name)
    Accessible.description: button.playable ? "" : button.note

    function toggle() {
        if (button.playable && button.previews !== null)
            button.previews.toggle(button.key, button.song, button.path)
    }

    Rectangle {  // its circle, under the pointer
        id: circle
        anchors.centerIn: parent
        width: Math.min(parent.width, parent.height)
        height: width
        radius: width / 2
        color: hover.hovered && button.playable ? Theme.hover : "transparent"
    }
    Item {  // the ring: drawn into a layer of its own under the software renderer, which doesn't
        // clip a Shape (Icon.qml)
        objectName: "previewRing"
        anchors.fill: circle
        visible: button.progress > 0
        readonly property real pixels: Theme.zoom * Screen.devicePixelRatio
        layer.enabled: GraphicsInfo.api === GraphicsInfo.Software
        layer.textureSize: Qt.size(Math.ceil(width * pixels), Math.ceil(height * pixels))
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: Theme.accentHi
                strokeWidth: 2
                fillColor: "transparent"
                capStyle: ShapePath.FlatCap
                PathAngleArc {
                    centerX: circle.width / 2
                    centerY: circle.height / 2
                    radiusX: circle.width / 2 - 1
                    radiusY: circle.height / 2 - 1
                    startAngle: -90
                    sweepAngle: 360 * button.progress
                }
            }
        }
    }
    Icon {
        anchors.centerIn: parent
        name: button.playing ? "pause" : "play"
        size: button.iconSize
        color: hover.hovered && button.playable ? Theme.accentHi : Theme.accent
    }
    HoverHandler { id: hover; cursorShape: button.playable ? Qt.PointingHandCursor : Qt.ArrowCursor }
    ToolTip.visible: hover.hovered
    ToolTip.text: !button.playable ? button.note : button.held ? button.told.tip : qsTr("Preview this song")
    ToolTip.delay: 400
    TapHandler {
        enabled: button.playable
        gesturePolicy: TapHandler.ReleaseWithinBounds  // the button's, not its row's
        onTapped: button.toggle()
    }
    Ring { reachable: button.playable; onActivated: button.toggle() }
}
