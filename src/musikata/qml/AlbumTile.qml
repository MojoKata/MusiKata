import QtQuick
import QtQuick.Controls.Basic
import "."

// An album in the Albums grid (L01-albums) and on an artist's and a genre's page: its cover, title,
// and artist and year. As Folders' tiles (FolderTile, R6.12.2): a click selects it (`tapped`, with
// the keys held), a double click opens its page (`activated`); under the pointer, and while it is
// selected, a round checkbox sits at the cover's top left (`toggled`), and under the pointer a play
// button at its bottom right plays it from its first song. The album playing, or selected, is
// outlined. An image dropped on its cover sets the album's art (R5.4). The playing album's cover
// carries the spectrum's bars and the progress line (PlayingCover, R2.6.1). A dot at its corner
// covers its songs' problems (R2.8.2), as a folder's does (R2.9.5): amber, red where a file couldn't
// be read, its tooltip counting them.
Item {
    id: tile
    signal tapped(int modifiers)
    signal activated()
    signal toggled()
    signal play()
    signal imageDropped(var urls)
    required property string title
    required property string line
    required property string cover
    required property bool playing
    required property bool selected
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    property string mark: ""     // its songs' problems rolled up (R2.8.2): "warn", "err" or ""
    property string markTip: ""  // the dot's tooltip: its songs of each kind, counted
    property alias loading: art.loading
    height: width + 56
    Accessible.role: Accessible.ListItem
    Accessible.name: tile.title + ", " + tile.line
    Accessible.selected: tile.selected

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler {
        id: tap
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: tile.tapped(tap.point.modifiers)
        onDoubleTapped: tile.activated()
    }

    Rectangle {  // the outline: selected, or the album playing
        x: -4
        y: -4
        width: tile.width + 8
        height: tile.width + 8
        radius: 13
        color: "transparent"
        border.color: Theme.accent
        border.width: 2
        visible: tile.playing || tile.selected
    }
    Cover {
        id: art
        width: tile.width
        height: tile.width
        source: tile.cover
        takesImages: true
        onImageDropped: (urls) => tile.imageDropped(urls)
        PlayingCover { coverBars: tile.coverBars; playing: tile.playing; source: tile.cover; radius: art.radius }
    }
    Rectangle {  // its songs' problems (R2.8.2), as a folder's dot (R2.9.5)
        objectName: "albumDot"
        x: tile.width - 12 - width
        y: 12
        width: 14
        height: 14
        radius: 7
        visible: tile.mark !== ""
        color: tile.mark === "err" ? Theme.err : Theme.warn
        border.color: Theme.bg
        border.width: 2
        Accessible.role: Accessible.StaticText
        Accessible.name: tile.markTip
        HoverHandler { id: dotHover }
        ToolTip.visible: dotHover.hovered && tile.markTip !== ""
        ToolTip.text: tile.markTip
        ToolTip.delay: 400
    }
    Check {
        objectName: "albumCheck"
        reachable: false  // the grid's keys select its tiles (Ctrl+A all), R6.9
        x: 10
        y: 10
        round: true
        overImage: true
        visible: hover.hovered || tile.selected
        mark: tile.selected ? "all" : "none"
        onToggled: tile.toggled()
    }
    Rectangle {  // Play, at the cover's bottom right, as a folder's (FolderTile)
        id: playButton
        objectName: "albumPlay"
        anchors.right: art.right
        anchors.bottom: art.bottom
        anchors.rightMargin: 12
        anchors.bottomMargin: 12
        width: 42
        height: 42
        radius: 21
        color: "#ffffff"
        visible: hover.hovered
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Play %1").arg(tile.title)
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
        text: tile.title
        color: Theme.text
        font { family: Theme.sans; pixelSize: 14; weight: Font.DemiBold }
    }
    Text {
        y: tile.width + 31
        width: tile.width
        elide: Text.ElideRight
        text: tile.line
        color: Theme.muted
        font { family: Theme.sans; pixelSize: 12 }
    }
}
