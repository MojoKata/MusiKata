import QtQuick
import "."

// The cover of what's playing in the library's lists (R2.6.1, L20-playing-covers), laid over a
// Cover as its child: the mini player's Cover look (R15.3) sized to it (playingcovers.shape), the
// spectrum's bars along its foot and the green progress line on its bottom edge, within its
// rounded corners. The bars are the window's one spectrum item (CoverBars.qml), lent while this
// cover wants them: playing, shown, 56 pixels or larger, and Reduce motion off (R18.5); a smaller
// cover, or one with Reduce motion on, has only the line. Paused, the bars are stubs and the line
// stays where it stopped. The bars are black or white, as reads on the cover (tints.shade).
Item {
    id: over
    objectName: "playingCover"
    property var coverBars: null   // the window's bars (CoverBars.qml); none: nothing shown
    property bool playing: false   // the song playing is this cover's
    property string source: ""     // the cover's address, whose shade the bars take
    property real radius: 10       // the cover's corners
    readonly property var look: coverBars !== null ? coverBars.look : null
    readonly property var player: coverBars !== null ? coverBars.player : null
    readonly property var shape: look !== null ? look.shape(Math.min(width, height)) : ({ bars: 0, pad: 0, gap: 0, height: 0, foot: 0, least: 0, thick: 2 })
    readonly property bool wantsBars: over.visible && over.shape.bars > 0 && look !== null && !look.still
    anchors.fill: parent
    visible: playing && coverBars !== null

    onWantsBarsChanged: over.wantsBars ? over.coverBars.claim(host) : over.coverBars.release(host)
    Component.onCompleted: if (over.wantsBars) over.coverBars.claim(host)
    Component.onDestruction: if (over.coverBars !== null) over.coverBars.release(host)

    Item {  // where the bars stand while this cover has them
        id: host
        objectName: "playingCoverBars"
        readonly property var shape: over.shape
        readonly property string shade: over.coverBars !== null && over.coverBars.tints !== null
                                        ? (over.coverBars.tints.revision, over.coverBars.tints.shade(over.source)) || "white"
                                        : "white"
        y: over.height - over.shape.foot - height
        width: over.width
        height: over.shape.height
    }
    Item {  // the progress line, within the cover's rounded corners
        objectName: "playingCoverLine"
        readonly property real thick: over.shape.thick
        anchors.fill: parent
        Item {
            y: parent.height - parent.thick
            width: parent.width
            height: parent.thick
            clip: true
            Rectangle { y: -(over.height - parent.height); width: over.width; height: over.height; radius: over.radius; color: Qt.rgba(0, 0, 0, 0.4) }
        }
        Item {
            objectName: "playingCoverDone"
            y: parent.height - parent.thick
            width: over.player !== null ? parent.width * over.player.progress : 0
            height: parent.thick
            clip: true
            Rectangle { y: -(over.height - parent.height); width: over.width; height: over.height; radius: over.radius; color: Theme.progress }
        }
    }
}
