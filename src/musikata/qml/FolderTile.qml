import QtQuick
import QtQuick.Controls.Basic
import "."

// A folder or a song in Folders' image modes (R2.9.4, L04-folders, L05-folders-large, L26, L27):
// the mode's one size for both (#148). A folder: its cover or mosaic (R5.8), or the dashed No art
// tile, filling the tile; its name in bold and its counts under it. A song (`song`), told apart by
// its style alone: a flat panel, untinted, its embedded cover set in it (else a note), a note badge
// in its lower left corner, its name in the regular weight and its time under it. The one holding
// the song playing, or playing, is outlined, its cover carrying the spectrum's bars and the
// progress line (PlayingCover, R2.6.1); a selected one is outlined in the accent with its checkbox
// ticked. Under the pointer the checkbox and a play button sit on the cover; a right click opens
// its menu (R2.9.6). A dot at a folder's corner covers every song beneath it (R2.9.5, L33): amber
// for a problem, red where a file couldn't be read, its tooltip counting them by kind. A song with
// a problem has its mark there (R2.8.2): the warning glyph, amber, red for a file that couldn't be
// read, its problems in words in its tooltip, a click opening the Problems panel. A file that
// couldn't be read whose problem was ignored is dimmed, saying so under the pointer (L34).
Item {
    id: tile
    signal tapped(int modifiers)
    signal activated()
    signal toggled()
    signal play()
    signal menu()  // a right click: its songs' menu (SongMenu)
    signal problems()  // a song's mark clicked: the Problems panel on it (R2.8.1)
    required property string name
    required property string line
    required property string cover
    required property bool playing
    required property bool selected
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    property bool large: false
    property bool song: false           // a song's tile, not a folder's (#148)
    property string dot: ""             // R2.9.5: "warn", "err", or "" for none
    property string dotTip: ""          // the dot's tooltip: the songs beneath it of each kind
    property string mark: ""            // a song's mark (R2.8.2): "warn", "err", or "" for none
    property string problem: ""         // its tooltip: the song's problems in words
    property bool dimmed: false         // a file that couldn't be read, its problem ignored
    property alias loading: art.loading
    readonly property real radius: large ? 12 : 10
    height: width + (large ? 60 : 56)
    Accessible.role: Accessible.ListItem
    Accessible.name: tile.name + ", " + tile.line
    Accessible.selected: tile.selected
    opacity: tile.dimmed ? 0.5 : 1

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    ToolTip.visible: hover.hovered && tile.dimmed
    ToolTip.text: qsTr("File cannot be read; its problem is ignored")
    ToolTip.delay: 400
    TapHandler { acceptedButtons: Qt.RightButton; onTapped: tile.menu() }
    TapHandler {
        id: tap
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: tile.tapped(tap.point.modifiers)
        onDoubleTapped: tile.activated()
    }

    Rectangle {  // the outline: selected, or holding the song playing
        x: -4
        y: -4
        width: tile.width + 8
        height: tile.width + 8
        radius: tile.radius + 3
        color: "transparent"
        border.color: Theme.accent
        border.width: 2
        visible: tile.playing || tile.selected
    }
    Rectangle {  // a song's flat panel, untinted (#148)
        objectName: "songPanel"
        width: tile.width
        height: tile.width
        radius: tile.radius
        visible: tile.song
        color: Theme.surface
        border.color: Theme.border
        Icon {  // no embedded cover: a note
            anchors.centerIn: parent
            visible: tile.cover === ""
            name: "song"
            size: Math.round(tile.width * 0.3)
            color: Theme.faint
        }
        PlayingCover { coverBars: tile.coverBars; playing: tile.playing && tile.song; source: tile.cover; radius: tile.radius }
    }
    Cover {  // a folder's picture fills the tile; a song's embedded cover is set in its panel
        id: art
        readonly property real inset: tile.song ? Math.round(tile.width * 0.19) : 0
        x: inset
        y: inset
        width: tile.width - 2 * inset
        height: width
        radius: tile.song ? 6 : tile.radius
        matte: tile.song ? Theme.surface : Theme.bg
        visible: !tile.song || tile.cover !== ""
        sourceSide: tile.large ? 512 : 256
        source: tile.cover
        emptyText: qsTr("No art")
        emptyIcon: "folder"
        PlayingCover { coverBars: tile.coverBars; playing: tile.playing && !tile.song; source: tile.cover; radius: art.radius }
    }
    Rectangle {  // a song's badge: a note on a small disc in its lower left corner (#148)
        objectName: "songBadge"
        readonly property real side: tile.large ? 24 : 20
        x: 8
        y: tile.width - 8 - side
        width: side
        height: side
        radius: side / 2
        visible: tile.song
        color: Theme.raised
        border.color: Theme.borderStrong
        Icon { anchors.centerIn: parent; name: "song"; size: Math.round(parent.side * 0.55); color: Theme.muted }
    }
    Rectangle {  // every problem beneath it (R2.9.5, L33): red where a file couldn't be read
        objectName: "stateDot"
        x: tile.width - 12 - width
        y: 12
        width: 14
        height: 14
        radius: 7
        visible: tile.dot !== ""
        color: tile.dot === "err" ? Theme.err : Theme.warn
        border.color: Theme.bg
        border.width: 2
        Accessible.role: Accessible.StaticText
        Accessible.name: tile.dotTip
        HoverHandler { id: dotHover }
        ToolTip.visible: dotHover.hovered && tile.dotTip !== ""
        ToolTip.text: tile.dotTip
        ToolTip.delay: 400
    }
    Rectangle {  // a song's mark (R2.8.2) on a disc of the ground
        x: tile.width - 3 - width
        y: 3
        width: 20
        height: 20
        radius: 10
        visible: tile.mark !== ""
        color: Theme.bg
        ProblemMark {
            objectName: "problemMark"
            anchors.centerIn: parent
            level: tile.mark
            tip: tile.problem
            onClicked: tile.problems()
        }
    }
    Check {
        reachable: false  // the list's keys select its rows (Ctrl+A all), R6.9
        x: 10
        y: 10
        round: true
        overImage: true
        visible: hover.hovered || tile.selected
        mark: tile.selected ? "all" : "none"
        onToggled: tile.toggled()
    }
    Rectangle {
        anchors.right: art.right
        anchors.bottom: art.bottom
        anchors.rightMargin: tile.song ? 12 - art.inset : 12
        anchors.bottomMargin: tile.song ? 12 - art.inset : 12
        width: 42
        height: 42
        radius: 21
        color: "#ffffff"
        visible: hover.hovered
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Play %1").arg(tile.name)
        HoverHandler { id: playHover }
        ToolTip.visible: playHover.hovered
        ToolTip.text: qsTr("Play")
        ToolTip.delay: 400
        Icon { anchors.centerIn: parent; anchors.horizontalCenterOffset: 1; name: "play"; size: 16; color: Theme.bg }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: tile.play() }
    }
    Text {
        y: tile.width + 10
        width: tile.width
        elide: Text.ElideRight
        text: tile.name
        color: tile.song && tile.playing ? Theme.accentHi : Theme.text
        font { family: Theme.sans; pixelSize: tile.large ? 17 : 14; weight: tile.song ? Font.Normal : Font.DemiBold }
    }
    Text {
        y: tile.width + (tile.large ? 35 : 31)
        width: tile.width
        elide: Text.ElideRight
        text: tile.line
        color: Theme.muted
        font { family: Theme.sans; pixelSize: tile.large ? 14 : 12; features: { "tnum": 1 } }
    }
}
