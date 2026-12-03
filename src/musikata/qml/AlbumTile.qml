import QtQuick
import QtQuick.Controls.Basic
import "."

// An album in the Albums grid (L01-albums) and on an artist's page: its cover, title, and artist
// and year. The album playing is outlined; under the pointer a play button sits on the cover. A
// click opens its page; the play button plays it from its first song. An image dropped on its cover
// sets the album's art (R5.4). The playing album's cover carries the spectrum's bars and the
// progress line (PlayingCover, R2.6.1).
Item {
    id: tile
    signal open()
    signal play()
    signal imageDropped(var urls)
    required property string title
    required property string line
    required property string cover
    required property bool playing
    property var coverBars: null  // the window's bars for the cover of what's playing (R2.6.1)
    property alias loading: art.loading
    height: width + 56
    Accessible.role: Accessible.Button
    Accessible.name: tile.title + ", " + tile.line

    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: tile.open() }

    Rectangle {  // the playing album's outline
        x: -4
        y: -4
        width: tile.width + 8
        height: tile.width + 8
        radius: 13
        color: "transparent"
        border.color: Theme.accent
        border.width: 2
        visible: tile.playing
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
    Rectangle {
        id: playButton
        anchors.centerIn: art
        width: 46
        height: 46
        radius: 23
        color: "#ffffff"
        visible: hover.hovered
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Play %1").arg(tile.title)
        HoverHandler { id: playHover }
        ToolTip.visible: playHover.hovered
        ToolTip.text: qsTr("Play")
        ToolTip.delay: 400
        Icon { anchors.centerIn: parent; anchors.horizontalCenterOffset: 1; name: "play"; size: 18; color: Theme.bg }
        TapHandler { onTapped: tile.play() }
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
